"""Rassemble les faits du portefeuille et du marché pour le moteur de risque."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from decimal import Decimal

from trading_assistant.decision.ports import Subject
from trading_assistant.market_data.domain.indicators import compute
from trading_assistant.market_data.ports import MarketDataStore
from trading_assistant.portfolio.adapters.market_prices import MarketPrices
from trading_assistant.portfolio.domain.control import blockers
from trading_assistant.portfolio.domain.ledger import rebuild
from trading_assistant.portfolio.domain.market import checked_against_trades
from trading_assistant.portfolio.domain.movement import ZERO_QUANTITY
from trading_assistant.portfolio.domain.performance import Performance, Scope, measure
from trading_assistant.portfolio.domain.valuation import value_portfolio
from trading_assistant.portfolio.ports import ReadsPortfolio
from trading_assistant.risk.domain.operation import ZERO, Mode, Operation
from trading_assistant.risk.domain.rules import Facts, Holding
from trading_assistant.shared.data_state import DataState

_VOLATILITY_STEP = Decimal("0.000001")


class PortfolioFacts:
    def __init__(
        self, real: ReadsPortfolio, paper: ReadsPortfolio, market: MarketDataStore
    ) -> None:
        self._sources = {Mode.REAL: real, Mode.PAPER: paper}
        self._market = market

    def gather(self, subject: Subject, pending: Sequence[Operation], now: datetime) -> Facts:
        portfolio_id = subject.portfolio_id
        portfolios = self._sources[subject.mode]
        movements = portfolios.movements(portfolio_id)
        answers = portfolios.qualifications(portfolio_id)
        symbols = {m.instrument.symbol for m in movements if m.instrument} | {subject.symbol}
        today = now.date()
        histories = {
            symbol: checked_against_trades(symbol, history, movements)
            for symbol, history in MarketPrices(self._market)
            .histories(sorted(symbols), today)
            .items()
        }
        snapshot = rebuild(movements, answers)
        valuation = value_portfolio(snapshot, histories)
        yesterday = today - timedelta(days=1)
        performance = measure(movements, answers, histories, Scope.TOTAL, end=yesterday)

        holdings: dict[str, Holding] = {}
        for item in valuation.positions:
            instrument = item.position.instrument
            known = holdings.get(instrument.symbol)
            value = (known.value if known else ZERO) + (item.value or ZERO)
            holdings[instrument.symbol] = Holding(instrument.asset_class.value, value)
        held = (
            p.quantity
            for p in snapshot.positions
            if (p.account, p.instrument.symbol) == (subject.account, subject.symbol)
        )
        cash = (
            c.balance
            for c in snapshot.cash
            if c.account == subject.account and c.balance.currency == ZERO.currency
        )
        history = histories.get(subject.symbol)
        imports = (batch.imported_at for batch in portfolios.batches(portfolio_id))
        return Facts(
            now=now,
            has_listing=history is not None,
            price=history.closes[-1] if history and history.closes else None,
            price_state=history.state if history else DataState.MISSING,
            volatility=self._volatility(subject.symbol),
            drawdown=-performance.drawdown if isinstance(performance, Performance) else None,
            held=sum(held, ZERO_QUANTITY),
            account_cash=sum(cash, ZERO),
            total_cash=valuation.cash,
            holdings=holdings,
            total=valuation.total,
            unpriced=valuation.unpriced,
            doubtful=tuple(
                sorted(
                    {
                        item.position.instrument.symbol
                        for item in valuation.positions
                        if item.state is not DataState.FRESH
                    }
                )
            ),
            blockers=tuple(
                code.value
                for code in blockers(movements, answers, portfolios.controls(portfolio_id))
            ),
            last_import_at=max(imports, default=None),
            pending=tuple(pending),
        )

    def _volatility(self, symbol: str) -> Decimal | None:
        series = self._market.series([symbol]).get(symbol)
        value = compute(series).annual_volatility if series else None
        return None if value is None else Decimal(str(value)).quantize(_VOLATILITY_STEP)
