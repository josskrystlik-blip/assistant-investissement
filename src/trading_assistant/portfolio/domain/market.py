"""Ce que le portefeuille sait des cours. La source reste citée avec chaque série."""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from trading_assistant.portfolio.domain.movement import Category, Movement
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.money import MONEY_SCALE, Money, Quantity

# Réglages techniques de qualité des données, sans rapport avec le profil de risque.
MAX_GAP = timedelta(days=10)
MAX_TRADE_DEVIATION = Decimal("0.25")


@dataclass(frozen=True, slots=True)
class PriceHistory:
    """Clôtures en euros, telles que négociées, par date croissante."""

    source: str
    state: DataState
    days: tuple[date, ...]
    closes: tuple[Decimal, ...]

    def close_on(self, day: date) -> Decimal | None:
        """Dernière clôture connue ce jour-là, si elle n'est pas trop ancienne."""
        position = bisect_right(self.days, day) - 1
        if position < 0 or day - self.days[position] > MAX_GAP:
            return None
        return self.closes[position]


def checked_against_trades(
    symbol: str, history: PriceHistory, movements: Iterable[Movement]
) -> PriceHistory:
    """Compare aux prix payés par l'utilisateur : une mauvaise cotation se voit tout de suite."""
    trades = [
        movement
        for movement in movements
        if movement.category is Category.TRADING
        and movement.instrument is not None
        and movement.instrument.symbol == symbol
        and movement.price
    ]
    for trade in sorted(trades, key=lambda movement: movement.occurred_at, reverse=True):
        close = history.close_on(trade.occurred_at.date())
        if close is None or trade.price is None:
            continue
        if abs(trade.price / close - 1) > MAX_TRADE_DEVIATION:
            return replace(history, state=DataState.UNCERTAIN)
        break
    return history


def market_value(quantity: Quantity, close: Decimal) -> Money:
    return Money.rounded(quantity.value * close, "EUR", MONEY_SCALE)
