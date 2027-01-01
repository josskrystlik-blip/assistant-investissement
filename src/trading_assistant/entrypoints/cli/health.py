"""Contrôle de santé : base, journal, signatures, arrêt, import et cours. Ne modifie rien."""

import argparse
from collections.abc import Iterator

from sqlalchemy import Connection, text
from sqlalchemy.exc import ProgrammingError

from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import market
from trading_assistant.shared.clock import SystemClock
from trading_assistant.shared.config import Settings
from trading_assistant.shared.data_state import DataState

SCHEMA_VERSION = "0009"
_CLOCK = SystemClock()
_ACTOR = "utilisateur-cli"


def _schema(connection: Connection) -> str | None:
    """Version de la base, ou rien si elle date d'avant ce contrôle."""
    try:
        with connection.begin_nested():
            return str(connection.scalar(text("SELECT version_num FROM alembic_version")))
    except ProgrammingError:
        return None


def _portfolio(connection: Connection, name: str) -> Iterator[str]:
    """Ce que l'utilisateur doit faire pour ce portefeuille. Aucun montant."""
    reporting = wiring.reporting(connection, _CLOCK)
    status = reporting.status(name)
    if status.last_import_at is None:
        yield "aucun import"
    else:
        days = (_CLOCK.now() - status.last_import_at).days
        market.write(f"Portefeuille {name} : dernier import il y a {days} jour(s)")
    yield from status.blockers
    for item in reporting.valuation(name).positions:
        if item.state is not DataState.FRESH:
            yield f"cours {item.position.instrument.symbol} : {item.state}"


def _health(connection: Connection, _arguments: argparse.Namespace) -> int:
    found = _schema(connection)
    if found != SCHEMA_VERSION:
        market.write(
            "Base : version différente du programme. Lancez : docker compose run --rm migrate"
        )
        return 1
    market.write(f"Base : version {found}")
    head = wiring.audit_log(connection, _CLOCK).verify()
    market.write(f"Journal d'audit : {head.sequence} entrées, chaîne intacte")
    port = Settings().console_port
    count = wiring.approvals(connection, _CLOCK, _ACTOR, port).verify_all()
    market.write(f"Signatures : {count}, toutes valables")
    todo = []
    if PostgresProposalStore(connection).is_halted():
        todo.append("arrêt d'urgence actif")
    for portfolio in wiring.executions(connection, _CLOCK, _ACTOR, port).portfolios():
        todo += [f"{portfolio.name} : {item}" for item in _portfolio(connection, portfolio.name)]
    if todo:
        market.write("À regarder :", *(f"  {line}" for line in todo))
        return 3
    market.write("Rien à signaler.")
    return 0


def add_commands(commands: market.Commands) -> None:
    health = commands.add_parser("health", help="contrôler la base, le journal et les données")
    health.set_defaults(run=_health)
