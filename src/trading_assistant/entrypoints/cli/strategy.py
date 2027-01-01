"""Commandes de stratégies : enregistrer un plan et l'essayer sur le passé."""

import argparse

from sqlalchemy import Connection

from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import market
from trading_assistant.entrypoints.mcp.readings import BacktestPeriod, Backtests, Readings
from trading_assistant.shared.canonical import canonical_json
from trading_assistant.shared.clock import SystemClock, iso_utc
from trading_assistant.strategy.adapters.plan_json import read_plan
from trading_assistant.strategy.application.service import StrategyService

_CLOCK = SystemClock()
_PERIODS = {"TRAIN": "entraînement", "VALIDATION": "validation", "TEST": "essai final"}


def _service(connection: Connection) -> StrategyService:
    return wiring.strategies(connection, _CLOCK, "utilisateur-cli")


def _set(connection: Connection, arguments: argparse.Namespace) -> int:
    stored = _service(connection).record(read_plan(market.read_input(arguments.file)))
    count = len(stored.plan.strategies)
    market.write(f"Stratégies enregistrées : {count}. Étape suivante : backtest.")
    return 0


def _show(connection: Connection, _arguments: argparse.Namespace) -> int:
    stored = _service(connection).current()
    market.write(f"Plan du {iso_utc(stored.created_at)}", canonical_json(stored.plan.document))
    return 0


def _percent(value: str | None) -> str:
    return "non calculé" if value is None else f"{value} %"


def _period(found: BacktestPeriod) -> str:
    return (
        f"  {_PERIODS[found.name]}, du {found.start} au {found.end} :"
        f" rendement {_percent(found.total_return_percent)}"
        f" (par an : {_percent(found.annualised_return_percent)})"
        f" | pire baisse {_percent(found.max_drawdown_percent)}"
        f" | volatilité {_percent(found.volatility_percent)}"
        f" | Sharpe {found.sharpe or 'non calculé'} | Sortino {found.sortino or 'non calculé'}"
        f" | ventes gagnantes {_percent(found.win_rate_percent)}"
        f" | facteur de profit {found.profit_factor or 'non calculé'}"
        f" | {found.order_count} ordres, coûts {_percent(found.costs_percent)}"
    )


def _describe(found: Backtests) -> list[str]:
    lines = []
    for item in found.strategies:
        settings = ", ".join(f"{k}={v}" for k, v in item.parameters.items()) or "sans réglage"
        tried = f", choisi parmi {item.variant_count}" if item.variant_count > 1 else ""
        lines += [f"{item.name} ({item.family}) | {settings}{tried}", *map(_period, item.periods)]
        if item.is_fragile:
            lines.append("  ATTENTION : gagne à l'entraînement, perd ensuite.")
    return [*lines, *found.warnings]


def _backtest(connection: Connection, _arguments: argparse.Namespace) -> int:
    _service(connection).backtest()
    market.write(*_describe(Readings(connection, _CLOCK).get_backtests()))
    return 0


def add_commands(commands: market.Commands) -> None:
    record = commands.add_parser("strategy-set", help="enregistrer ses stratégies à essayer")
    record.add_argument("file", help="chemin du fichier JSON, ou - pour l'entrée standard")
    record.set_defaults(run=_set)
    commands.add_parser("strategy-show", help="afficher ses stratégies").set_defaults(run=_show)
    backtest = commands.add_parser("backtest", help="essayer ses stratégies sur les cours reçus")
    backtest.set_defaults(run=_backtest)
