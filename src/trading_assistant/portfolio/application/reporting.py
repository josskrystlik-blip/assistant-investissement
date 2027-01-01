"""Lecture seule : valorisation et performance d'un portefeuille."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from trading_assistant.portfolio.domain.control import Blocker, blockers
from trading_assistant.portfolio.domain.ledger import CashBalance, rebuild
from trading_assistant.portfolio.domain.market import PriceHistory, checked_against_trades
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.domain.performance import (
    DayValue,
    Performance,
    Scope,
    Unavailable,
    daily_values,
    measure,
)
from trading_assistant.portfolio.domain.results import Results, YearCosts, costs_by_year, results
from trading_assistant.portfolio.domain.valuation import Valuation, value_portfolio
from trading_assistant.portfolio.ports import PortfolioRecord, ReadsPortfolio, ReadsPrices
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import PortfolioError


@dataclass(frozen=True, slots=True)
class Status:
    cash: tuple[CashBalance, ...]
    blockers: tuple[Blocker, ...]
    last_import_at: datetime | None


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

    def movements(self, name: str) -> Sequence[Movement]:
        return self._load(name)[1]

    def status(self, name: str) -> Status:
        """Espèces par compte et ce qui empêche encore de s'y fier."""
        portfolio, movements = self._load(name)
        answers = self._store.qualifications(portfolio.id)
        batches = self._store.batches(portfolio.id)
        return Status(
            cash=rebuild(movements, answers).cash,
            blockers=blockers(movements, answers, self._store.controls(portfolio.id)),
            last_import_at=max((batch.imported_at for batch in batches), default=None),
        )

    def valuation(self, name: str) -> Valuation:
        portfolio, movements = self._load(name)
        snapshot = rebuild(movements, self._store.qualifications(portfolio.id))
        return value_portfolio(snapshot, self._histories(movements))

    def results(self, name: str) -> Results:
        """Ce que chaque instrument a rapporté ou coûté depuis le début."""
        portfolio, movements = self._load(name)
        snapshot = rebuild(movements, self._store.qualifications(portfolio.id))
        return results(movements, snapshot, value_portfolio(snapshot, self._histories(movements)))

    def costs(self, name: str) -> Sequence[YearCosts]:
        return costs_by_year(self._load(name)[1])

    def history(self, name: str) -> tuple[DayValue, ...] | Unavailable:
        portfolio, movements = self._load(name)
        answers = self._store.qualifications(portfolio.id)
        yesterday = self._clock.now().date() - timedelta(days=1)
        return daily_values(movements, answers, self._histories(movements), end=yesterday)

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
