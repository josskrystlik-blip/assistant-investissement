"""Simulation et rapprochement avec l'export. Aucune commande ne passe un ordre réel."""

import argparse

from sqlalchemy import Connection

from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import market
from trading_assistant.execution.application.service import ExecutionService
from trading_assistant.execution.domain.reconciliation import FollowUp
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.shared.clock import SystemClock, iso_utc
from trading_assistant.shared.config import Settings

_CLOCK = SystemClock()
_ACTOR = "utilisateur-cli"


def _service(connection: Connection) -> ExecutionService:
    return wiring.executions(connection, _CLOCK, _ACTOR, Settings().console_port)


def _simulate(connection: Connection, arguments: argparse.Namespace) -> int:
    found = _service(connection).simulate(arguments.id)
    if found is None:
        market.write("ÉCHEC : le dernier cours ne respecte pas le prix limite.")
        return 3
    market.write(f"Simulé : {found.quantity} à {found.price.normalize():f} EUR. Rien de réel.")
    return 0


def _reconcile(connection: Connection, arguments: argparse.Namespace) -> int:
    count = _service(connection).reconcile(arguments.portfolio)
    market.write(f"{count} ordres rapprochés de l'export.")
    return 0


def _movement(movement: Movement) -> str:
    symbol = movement.instrument.symbol if movement.instrument else "-"
    return (
        f"{movement.reference} | {iso_utc(movement.occurred_at)} | {movement.account}"
        f" | {movement.type} {movement.quantity} {symbol} | {movement.cash_effect}"
    )


def _item(item: FollowUp) -> str:
    order = item.expected.proposal.operation
    line = (
        f"{item.expected.proposal.id} | {item.status} | {order.side} {order.quantity}"
        f" {order.symbol}"
    )
    return line + (f" | écarts : {', '.join(item.deviations)}" if item.deviations else "")


def _follow_up(connection: Connection, arguments: argparse.Namespace) -> int:
    report = _service(connection).follow_up(arguments.portfolio)
    for item in report.items:
        market.write(_item(item), *(f"  possible : {_movement(m)}" for m in item.candidates))
    market.write("Hors proposition :", *(f"  {_movement(m)}" for m in report.outside))
    return 0


def _paper_show(connection: Connection, arguments: argparse.Namespace) -> int:
    valuation = wiring.reporting(connection, _CLOCK, paper=True).valuation(arguments.portfolio)
    market.write("PORTEFEUILLE SIMULÉ : le portefeuille réel plus les ordres simulés.")
    for item in valuation.positions:
        value = "inconnue" if item.value is None else item.value
        instrument = item.position.instrument
        market.write(
            f"{item.position.account} | {instrument.symbol} | {instrument.name}"
            f" | {item.position.quantity} | valeur {value}"
        )
    market.write(f"Espèces : {valuation.cash}", f"Total : {valuation.total}")
    if not valuation.is_complete:
        market.write(f"TOTAL INCOMPLET, sans prix pour : {', '.join(valuation.unpriced)}")
    return 0


def _paper_reset(connection: Connection, arguments: argparse.Namespace) -> int:
    _service(connection).reset_simulation(arguments.portfolio, arguments.reason)
    market.write("Simulation recommencée depuis le portefeuille réel.")
    return 0


def add_commands(commands: market.Commands) -> None:
    simulate = commands.add_parser("simulate", help="exécuter fictivement un ordre approuvé")
    simulate.add_argument("id")
    simulate.set_defaults(run=_simulate)
    reconcile = commands.add_parser("reconcile", help="rapprocher les ordres de l'export")
    reconcile.set_defaults(run=_reconcile)
    follow_up = commands.add_parser("follow-up", help="suivi des ordres réels approuvés")
    follow_up.set_defaults(run=_follow_up)
    show = commands.add_parser("paper-show", help="afficher le portefeuille simulé")
    show.set_defaults(run=_paper_show)
    reset = commands.add_parser("paper-reset", help="recommencer la simulation")
    reset.add_argument("--reason", required=True)
    reset.set_defaults(run=_paper_reset)
    for command in (reconcile, follow_up, show, reset):
        command.add_argument("--portfolio", required=True, help="nom du portefeuille")
