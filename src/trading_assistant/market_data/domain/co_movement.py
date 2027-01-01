"""Corrélations et pertes passées, sur les séances communes à tous les instruments."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from itertools import combinations, pairwise

from trading_assistant.market_data.domain.prices import PriceSeries

MIN_DAYS = 61
MAX_DAYS = 251
LOSS_SESSIONS = (1, 20)


@dataclass(frozen=True, slots=True)
class CoMovement:
    first_day: date
    last_day: date
    day_count: int
    correlations: Mapping[tuple[str, str], float | None]
    worst_losses: Mapping[int, float]  # par nombre de séances ; 0 si aucune baisse


def _returns(closes: Sequence[float]) -> list[float]:
    return [new / old - 1 for old, new in pairwise(closes)]


def correlation(a: Sequence[float], b: Sequence[float]) -> float | None:
    mean_a, mean_b = math.fsum(a) / len(a), math.fsum(b) / len(b)
    covariance = math.fsum((x - mean_a) * (y - mean_b) for x, y in zip(a, b, strict=True))
    spread = math.fsum((x - mean_a) ** 2 for x in a) * math.fsum((y - mean_b) ** 2 for y in b)
    return covariance / math.sqrt(spread) if spread > 0 else None


def measure(series: Mapping[str, PriceSeries], weights: Mapping[str, float]) -> CoMovement | None:
    """Pertes qu'aurait subies la répartition actuelle. `None` si l'historique commun est court."""
    closes = {
        symbol: dict(
            zip((b.day for b in series[symbol].bars), series[symbol].adjusted_closes(), strict=True)
        )
        for symbol in weights
        if symbol in series
    }
    if not weights or len(closes) != len(weights):
        return None
    days = sorted(set.intersection(*(set(found) for found in closes.values())))[-MAX_DAYS:]
    if len(days) < MIN_DAYS:
        return None
    aligned = {symbol: [found[day] for day in days] for symbol, found in closes.items()}
    returns = {symbol: _returns(values) for symbol, values in aligned.items()}
    losses = {
        window: min(
            0.0,
            *(
                math.fsum(
                    weight * (aligned[symbol][index] / aligned[symbol][index - window] - 1)
                    for symbol, weight in weights.items()
                )
                for index in range(window, len(days))
            ),
        )
        for window in LOSS_SESSIONS
    }
    return CoMovement(
        first_day=days[0],
        last_day=days[-1],
        day_count=len(days),
        correlations={
            pair: correlation(returns[pair[0]], returns[pair[1]])
            for pair in combinations(sorted(weights), 2)
        },
        worst_losses=losses,
    )
