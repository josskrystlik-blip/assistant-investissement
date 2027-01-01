"""Cours alignés sur un même calendrier. Un jour sans cotation garde l'information de la veille."""

from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from trading_assistant.market_data.domain.indicators import (
    TRADING_DAYS_CRYPTO,
    TRADING_DAYS_SECURITY,
)
from trading_assistant.market_data.domain.prices import PriceBar, PriceSeries
from trading_assistant.shared.errors import StrategyError


@dataclass(frozen=True, slots=True)
class Market:
    days: tuple[date, ...]
    series: Mapping[str, PriceSeries]
    sessions_per_year: int

    @classmethod
    def of(cls, series: Mapping[str, PriceSeries], symbols: Sequence[str]) -> "Market":
        empty = [symbol for symbol in symbols if symbol not in series or not series[symbol].bars]
        if empty:
            raise StrategyError("aucun cours pour : " + ", ".join(sorted(empty)))
        kept = {symbol: series[symbol] for symbol in symbols}
        days = {bar.day for item in kept.values() for bar in item.bars}
        # Une cryptomonnaie cote aussi le week-end : le calendrier compte alors 365 jours par an.
        has_crypto = any(item.listing.is_crypto for item in kept.values())
        per_year = TRADING_DAYS_CRYPTO if has_crypto else TRADING_DAYS_SECURITY
        return cls(tuple(sorted(days)), kept, per_year)

    def only(self, symbols: Iterable[str]) -> "Market":
        """Moins d'instruments, même calendrier : mesures et dates restent comparables."""
        return Market(self.days, {s: self.series[s] for s in symbols}, self.sessions_per_year)

    def closes(self, symbol: str) -> list[float]:
        """Clôtures corrigées des divisions déjà survenues, jamais de celles à venir."""
        factor, found = 1.0, []
        for bar in self.series[symbol].bars:
            factor *= float(bar.split)
            found.append(float(bar.close) * factor)
        return found

    def known_bars(self, symbol: str) -> list[int]:
        """Pour chaque jour du calendrier, nombre de séances de l'instrument déjà terminées."""
        days = [bar.day for bar in self.series[symbol].bars]
        return [bisect_right(days, day) for day in self.days]

    def bars_by_day(self) -> dict[str, dict[date, PriceBar]]:
        return {symbol: {bar.day: bar for bar in s.bars} for symbol, s in self.series.items()}

    def months_since(self, start: int, index: int) -> int:
        first, day = self.days[start], self.days[index]
        return (day.year - first.year) * 12 + day.month - first.month

    def schedule(self, start: int, every_months: int) -> list[int]:
        """Le premier jour, puis la première séance d'un mois sur `every_months`."""
        found = [start]
        for index in range(start + 1, len(self.days)):
            months = self.months_since(start, index)
            if months != self.months_since(start, index - 1) and months % every_months == 0:
                found.append(index)
        return found
