"""Commandes locales d'administration : journal d'audit, portefeuille et prix. Voir `ta --help`."""

import argparse
import re
import sys
from collections.abc import Callable, Sequence
from datetime import datetime

import structlog
from sqlalchemy import Connection, create_engine
from sqlalchemy.exc import DBAPIError

from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.audit.domain.chain import ChainHead
from trading_assistant.entrypoints.cli import (
    approval,
    decision,
    execution,
    health,
    market,
    news,
    review,
    strategy,
)
from trading_assistant.portfolio.adapters.manual_csv import CsvImportAdapter
from trading_assistant.portfolio.adapters.postgres import PostgresPortfolioStore
from trading_assistant.portfolio.adapters.trade_republic import TradeRepublicReadAdapter
from trading_assistant.portfolio.application.service import PortfolioService, PortfolioView
from trading_assistant.portfolio.domain.control import ControlBalance
from trading_assistant.portfolio.ports import ReadsTransactions
from trading_assistant.shared.clock import SystemClock, as_utc, iso_utc
from trading_assistant.shared.config import Settings
from trading_assistant.shared.errors import AppError
from trading_assistant.shared.logging import configure_logging, correlated
from trading_assistant.shared.money import Money, Quantity

_ADAPTERS: dict[str, Callable[[], ReadsTransactions]] = {
    "trade-republic": TradeRepublicReadAdapter,
    "manual": CsvImportAdapter,
}
_CLOCK = SystemClock()


def parse_anchor(text: str) -> ChainHead:
    match = re.fullmatch(r"([0-9]+):([0-9a-f]{64})", text, re.ASCII)
    if match is None:
        raise argparse.ArgumentTypeError("format attendu : SEQUENCE:EMPREINTE")
    return ChainHead(int(match[1]), match[2])


def parse_position(text: str) -> tuple[str, Quantity]:
    symbol, separator, quantity = text.partition("=")
    try:
        parsed = Quantity.of(quantity)
    except AppError as error:
        raise argparse.ArgumentTypeError("format attendu : ISIN=QUANTITÉ") from error
    if not symbol or not separator or parsed.value < 0:
        raise argparse.ArgumentTypeError("format attendu : ISIN=QUANTITÉ")
    return symbol, parsed


def parse_euros(text: str) -> Money:
    try:
        return Money.of(text, "EUR")
    except AppError as error:
        raise argparse.ArgumentTypeError("format attendu : 1234.56") from error


def parse_instant(text: str) -> datetime:
    try:
        return as_utc(datetime.fromisoformat(text))
    except (AppError, ValueError) as error:
        raise argparse.ArgumentTypeError("format attendu : 2026-12-31T18:00:00+01:00") from error


def _write(*lines: str) -> None:
    sys.stdout.write("".join(f"{line}\n" for line in lines))


def _audit(connection: Connection) -> AuditLog:
    return AuditLog(PostgresAuditStore(connection), _CLOCK)


def _service(connection: Connection) -> PortfolioService:
    return PortfolioService(
        PostgresPortfolioStore(connection), _audit(connection), _CLOCK, "utilisateur-cli"
    )


def _audit_verify(connection: Connection, arguments: argparse.Namespace) -> int:
    head = _audit(connection).verify(arguments.anchor)
    _write(f"{head.sequence}:{head.entry_hash}")
    return 0


def _import(connection: Connection, arguments: argparse.Namespace) -> int:
    content = market.read_input(arguments.file)
    adapter = _ADAPTERS[arguments.format]()
    service = _service(connection)
    if arguments.create or (
        arguments.create_if_missing and not service.exists(arguments.portfolio)
    ):
        service.create(arguments.portfolio, adapter.format_version)
    result = service.import_file(arguments.portfolio, adapter, content)
    if result.already_imported:
        _write("Fichier déjà importé : rien n'a changé.")
        return 0
    _write(f"{result.row_count} transactions lues, {result.new_count} nouvelles.")
    if result.missing_references:
        _write("Attention, transactions connues mais absentes de ce fichier :")
        _write(*(f"  {reference}" for reference in result.missing_references))
    _write("Le fichier contient des données personnelles : supprimez-le s'il ne sert plus.")
    return 0


def _show(connection: Connection, arguments: argparse.Namespace) -> int:
    _write(*_describe(_service(connection).view(arguments.portfolio)))
    return 0


def _describe(view: PortfolioView) -> list[str]:
    def when(instant: datetime | None) -> str:
        return iso_utc(instant) if instant else "jamais"

    lines = [
        f"Portefeuille {view.portfolio.name} ({view.portfolio.source})",
        f"Dernier import : {when(view.last_import_at)}",
        f"Dernier mouvement : {when(view.last_movement_at)}",
        "Positions :",
    ]
    lines += [
        f"  {p.account} | {p.instrument.asset_class} | {p.instrument.symbol} | {p.instrument.name}"
        f" | {p.quantity} | coût {p.cost if p.cost is not None else 'inconnu'}"
        for p in view.snapshot.positions
    ]
    lines.append("Espèces :")
    lines += [f"  {c.account} | {c.balance}" for c in view.snapshot.cash]
    lines.append(f"À qualifier : {len(view.snapshot.issues)}")
    for issue in view.snapshot.issues:
        m = issue.movement
        symbol = m.instrument.symbol if m.instrument else "-"
        lines.append(
            f"  {m.reference} | {issue.code} | {iso_utc(m.occurred_at)} | {m.category}/{m.type}"
            f" | {symbol} | quantité {m.quantity} | espèces {m.cash_effect}"
        )
    lines.append("État : " + (", ".join(view.blockers) or "contrôlé"))
    return lines


def _qualify(connection: Connection, arguments: argparse.Namespace) -> int:
    _service(connection).qualify(
        arguments.portfolio, arguments.reference, arguments.cost, arguments.note
    )
    _write("Réponse enregistrée.")
    return 0


def _control(connection: Connection, arguments: argparse.Namespace) -> int:
    quantities = dict(arguments.position)
    if len(quantities) != len(arguments.position):
        _write("Une position est donnée deux fois : rien n'est enregistré.")
        return 2
    control = ControlBalance(
        arguments.account, arguments.as_of or _CLOCK.now(), arguments.cash, quantities
    )
    found = _service(connection).record_control(arguments.portfolio, control)
    if not found:
        _write("Aucun écart.")
        return 0
    review.write_discrepancies(found)
    return 3


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ta")
    commands = parser.add_subparsers(dest="command", required=True)

    verify = commands.add_parser("audit-verify", help="vérifier le journal d'audit")
    verify.add_argument("--anchor", type=parse_anchor, help="repère conservé hors du serveur")
    verify.set_defaults(run=_audit_verify)

    load = commands.add_parser("import", help="importer un fichier de transactions")
    load.add_argument("file", help="chemin du fichier, ou - pour l'entrée standard")
    load.add_argument("--format", choices=sorted(_ADAPTERS), default="trade-republic")
    load.add_argument("--create", action="store_true", help="créer le portefeuille")
    load.add_argument(
        "--create-if-missing", action="store_true", help="créer le portefeuille s'il n'existe pas"
    )
    load.set_defaults(run=_import)

    show = commands.add_parser("show", help="afficher positions, espèces et points ouverts")
    show.set_defaults(run=_show)

    qualify = commands.add_parser("qualify", help="répondre à un point à qualifier")
    qualify.add_argument("reference")
    qualify.add_argument("--cost", type=parse_euros, help="coût total en euros, 0 compris")
    qualify.add_argument("--note", required=True, help="raison, pour mémoire")
    qualify.set_defaults(run=_qualify)

    control = commands.add_parser("control", help="comparer aux valeurs lues dans l'application")
    control.add_argument("--account", default="DEFAULT", help="DEFAULT, PEA...")
    control.add_argument("--as-of", type=parse_instant, help="maintenant par défaut")
    control.add_argument("--cash", type=parse_euros, required=True)
    control.add_argument(
        "--position", type=parse_position, action="append", default=[], metavar="ISIN=QUANTITÉ"
    )
    control.set_defaults(run=_control)

    for command in (load, show, qualify, control):
        command.add_argument("--portfolio", required=True, help="nom du portefeuille")
    market.add_commands(commands)
    decision.add_commands(commands)
    approval.add_commands(commands)
    execution.add_commands(commands)
    news.add_commands(commands)
    strategy.add_commands(commands)
    health.add_commands(commands)
    review.add_commands(commands)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    with correlated():
        return _run(arguments)


def _run(arguments: argparse.Namespace) -> int:
    run: Callable[[Connection, argparse.Namespace], int] = arguments.run
    configure_logging()
    # hide_parameters : une erreur SQL ne doit pas recopier de montant dans le journal.
    engine = create_engine(Settings().database_url(), hide_parameters=True)
    try:
        with engine.begin() as connection:
            return run(connection, arguments)
    except AppError as error:
        structlog.get_logger().error("échec", code=error.code, detail=str(error))
        return 1
    except OSError as error:
        structlog.get_logger().error("échec", code="FILE_UNREADABLE", detail=error.strerror)
        return 1
    except DBAPIError as error:
        kind = type(error.orig).__name__
        structlog.get_logger().error("échec", code="DATABASE", detail=kind)
        return 1
    finally:
        engine.dispose()
