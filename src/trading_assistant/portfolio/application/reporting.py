"""Lecture seule : valorisation et performance d'un portefeuille."""

from collections.abc import Mapping, Sequence
from datetime import date, timedelta

from trading_assistant.portfolio.domain.ledger import rebuild
from trading_assistant.portfolio.domain.market import PriceHistory, checked_against_trades
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.domain.performance import (
    Performance,
    Scope,
    Unavailable,
    measure,
)
from trading_assistant.portfolio.domain.valuation import Valuation, value_portfolio
from trading_assistant.portfolio.ports import PortfolioRecord, ReadsPortfolio, ReadsPrices
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import PortfolioError


class PortfolioReporting:
    def __init__(self, store: ReadsPortfolio, prices: ReadsPrices, clock: Clock) -> None:
        self._store = store
        self._prices = prices
        self._clock = clock

    def _load(self, name: str) -> tuple[PortfolioRecord, Sequence[Movement]]:
        portfolio = self._store.find(name)
        if portfolio is None:
            raise PortfolioError("portefeuille inconnu")
        return portfolio, self._store.movements(portfolio.id)

    def _histories(self, movements: Sequence[Movement]) -> Mapping[str, PriceHistory]:
        symbols = sorted({m.instrument.symbol for m in movements if m.instrument is not None})
        found = self._prices.histories(symbols, self._clock.now().date())
        return {
            symbol: checked_against_trades(symbol, history, movements)
            for symbol, history in found.items()
        }

    def valuation(self, name: str) -> Valuation:
        portfolio, movements = self._load(name)
        snapshot = rebuild(movements, self._store.qualifications(portfolio.id))
        return value_portfolio(snapshot, self._histories(movements))

    def performance(
        self, name: str, start: date | None = None, end: date | None = None
    ) -> Sequence[Performance | Unavailable]:
        """Jusqu'à la veille par défaut : les séances du jour ne sont pas terminées."""
        portfolio, movements = self._load(name)
        answers = self._store.qualifications(portfolio.id)
        histories = self._histories(movements)
        yesterday = self._clock.now().date() - timedelta(days=1)
        last = min(end or yesterday, yesterday)
        return [
            measure(movements, answers, histories, scope, end=last, start=start) for scope in Scope
        ]
