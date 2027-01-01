"""Les huit mesures d'un essai. Une mesure sans assez de données vaut `None`, jamais zéro.

Flottants : ce sont des rapports, pas des montants.
"""

import math
from dataclasses import dataclass
from itertools import pairwise

from trading_assistant.strategy.domain.engine import Replay

MIN_RETURNS = 30
_YEAR = 365


@dataclass(frozen=True, slots=True)
class Metrics:
    total_return: float
    annualised_return: float | None  # à partir d'un an
    max_drawdown: float
    volatility: float | None
    sharpe: float | None
    sortino: float | None
    win_rate: float | None  # part des ventes gagnantes
    profit_factor: float | None  # gains divisés par pertes


def _drawdown(values: list[float]) -> float:
    highest, worst = values[0], 0.0
    for value in values:
        highest = max(highest, value)
        worst = min(worst, value / highest - 1)
    return worst


def measure(replay: Replay, *, per_year: int, risk_free_rate: float) -> Metrics:
    values = [float(value.amount) for value in replay.values]
    total = values[-1] / values[0]
    days = (replay.days[-1] - replay.days[0]).days
    returns = [new / old - 1 for old, new in pairwise(values)]
    volatility = sharpe = sortino = None
    if len(returns) >= MIN_RETURNS:
        daily_rate = (1 + risk_free_rate) ** (1 / per_year) - 1
        mean = math.fsum(returns) / len(returns)
        spread = math.sqrt(math.fsum((r - mean) ** 2 for r in returns) / (len(returns) - 1))
        fall = math.sqrt(math.fsum(min(r - daily_rate, 0) ** 2 for r in returns) / len(returns))
        year = math.sqrt(per_year)
        volatility = spread * year
        sharpe = (mean - daily_rate) / spread * year if spread > 0 else None
        sortino = (mean - daily_rate) / fall * year if fall > 0 else None
    gains = [float(gain.amount) for gain in replay.gains]
    won, lost = math.fsum(g for g in gains if g > 0), -math.fsum(g for g in gains if g < 0)
    return Metrics(
        total_return=total - 1,
        annualised_return=total ** (_YEAR / days) - 1 if days >= _YEAR and total > 0 else None,
        max_drawdown=_drawdown(values),
        volatility=volatility,
        sharpe=sharpe,
        sortino=sortino,
        win_rate=sum(gain > 0 for gain in gains) / len(gains) if gains else None,
        profit_factor=won / lost if lost > 0 else None,
    )
