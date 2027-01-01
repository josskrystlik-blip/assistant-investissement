"""Évolution d'un instrument suivi, pour la comparer à celle du portefeuille.

Nombres flottants : ce n'est jamais un montant. Les dividendes ne sont pas comptés : un fonds qui
les distribue paraît moins bon qu'il ne l'a été.
"""

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta

from trading_assistant.market_data.domain.prices import PriceSeries

MAX_GAP = timedelta(days=10)


@dataclass(frozen=True, slots=True)
class Benchmark:
    points: tuple[tuple[date, float], ...]  # à 1 le jour de départ

    @property
    def change(self) -> float:
        return self.points[-1][1] - 1


def compare(series: PriceSeries, start: date, end: date) -> Benchmark | None:
    """`None` si la série ne couvre pas toute la période : un autre intervalle tromperait."""
    days = [bar.day for bar in series.bars]
    first, last = bisect_right(days, start) - 1, bisect_right(days, end) - 1
    if first < 0 or start - days[first] > MAX_GAP or end - days[last] > MAX_GAP:
        return None
    closes = series.adjusted_closes()
    points = [(start, 1.0)]
    points += [(days[i], closes[i] / closes[first]) for i in range(first + 1, last + 1)]
    return Benchmark(tuple(points))
