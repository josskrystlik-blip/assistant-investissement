"""`trading-read-mcp` : lecture seule, en pourcentages, avec le compte `ta_read`."""

from datetime import date, timedelta
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field
from sqlalchemy import Connection, Engine

from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.mcp.server import (
    NOTICE,
    Answer,
    Database,
    StrictServer,
    percent,
    serve,
)
from trading_assistant.market_data.adapters.postgres import PostgresMarketDataStore
from trading_assistant.market_data.domain.indicators import Indicators, compute
from trading_assistant.market_data.domain.prices import PriceSeries
from trading_assistant.portfolio.application.reporting import PortfolioReporting
from trading_assistant.portfolio.domain.movement import Category, Movement
from trading_assistant.portfolio.domain.performance import Performance
from trading_assistant.portfolio.domain.valuation import Valuation
from trading_assistant.risk.adapters.postgres import PostgresRiskProfileStore
from trading_assistant.risk.domain.rules import LARGEST_LINES
from trading_assistant.shared.clock import Clock, iso_utc
from trading_assistant.shared.config import Settings
from trading_assistant.shared.errors import MarketDataError, PortfolioError
from trading_assistant.shared.money import Money, plain

_READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
_PAST = "Résultats passés : ils ne garantissent rien pour l'avenir."
_NO_STRATEGY = (
    "Constats sur le passé, pas des recommandations. Aucune stratégie n'est encore configurée."
)
# Un virement ou un achat par carte ne regarde pas les agents.
_VISIBLE_CASH = frozenset({"DIVIDEND", "DISTRIBUTION", "DIVIDEND_EQUIVALENT_PAYMENT", "EARNINGS"})

Portfolio = Annotated[
    str | None, Field(description="Nom du portefeuille. Inutile s'il n'y en a qu'un.")
]
Simulated = Annotated[
    bool, Field(description="Vrai pour le portefeuille simulé : le réel plus les ordres simulés.")
]
Symbol = Annotated[str, Field(description="ISIN, ou sigle pour une cryptomonnaie", max_length=15)]


class Basis(Answer):
    portfolio: str
    simulated: bool
    as_of: str
    is_complete: bool
    without_price: list[str]
    last_import_at: str | None
    open_points: list[str]


class PortfolioSummary(Basis):
    cash_percent: str | None
    allocation_percent: dict[str, str | None]
    position_count: int


class PositionLine(Answer):
    symbol: str
    name: str
    asset_class: str
    account: str
    weight_percent: str | None
    unrealised_gain_percent: str | None
    last_close_eur: str | None
    price_day: str | None
    price_state: str
    price_source: str | None


class Positions(Basis):
    positions: list[PositionLine]


class CashBalances(Basis):
    total_percent: str | None
    by_account_percent: dict[str, str | None]


class TransactionLine(Answer):
    occurred_at: str
    account: str
    type: str
    symbol: str | None
    name: str | None
    price: str | None
    percent_of_current_total: str | None


class Transactions(Basis):
    transactions: list[TransactionLine]
    note: str


class LimitLine(Answer):
    name: str
    subject: str
    current_percent: str | None
    limit_percent: str | None
    is_respected: bool | None


class PortfolioAnalysis(Basis):
    limits: list[LimitLine]
    limits_not_set: list[str]
    risk_profile_status: str | None


class PerformanceLine(Answer):
    scope: str
    start: str | None = None
    end: str | None = None
    time_weighted_percent: str | None = None
    annualised_percent: str | None = None
    money_weighted_percent: str | None = None
    max_drawdown_percent: str | None = None
    current_drawdown_percent: str | None = None
    unavailable: tuple[str, ...] = ()


class PerformanceReport(Answer):
    portfolio: str
    simulated: bool
    results: list[PerformanceLine]
    note: str = _PAST


class Provenance(Answer):
    symbol: str
    source: str
    fetched_at: str | None
    last_day: str | None
    state: str


class Close(Answer):
    day: str
    close_eur: str
    volume: str | None


class MarketData(Provenance):
    bars: list[Close]


class InstrumentAnalysis(Provenance):
    bar_count: int
    close: float | None
    sma_20: float | None
    sma_50: float | None
    sma_200: float | None
    rsi_14: float | None
    macd_line: float | None
    macd_signal: float | None
    annual_volatility_percent: str | None
    support_60_days: float | None
    resistance_60_days: float | None
    average_volume_20_days: float | None
    note: str = _PAST


class Signal(Provenance):
    above_sma_20: bool | None
    above_sma_50: bool | None
    above_sma_200: bool | None
    macd_above_signal: bool | None
    rsi_14: float | None


class Signals(Answer):
    signals: list[Signal]
    note: str = _NO_STRATEGY


def _ratio(part: Money, total: Money) -> str | None:
    return percent(part.amount / total.amount) if total.amount > 0 else None


class _Portfolio:
    """Portefeuille demandé, réel ou simulé."""

    def __init__(
        self, connection: Connection, clock: Clock, name: str | None, *, simulated: bool
    ) -> None:
        names = [p.name for p in wiring.executions_store(connection).portfolios()]
        if name is None and len(names) == 1:
            name = names[0]
        if name not in names:
            raise PortfolioError("préciser le portefeuille parmi : " + ", ".join(names))
        self.name = name
        self.simulated = simulated
        self.reporting: PortfolioReporting = wiring.reporting(connection, clock, paper=simulated)
        self._now = clock.now()

    def valuation(self) -> Valuation:
        return self.reporting.valuation(self.name)

    def basis(self, valuation: Valuation) -> Basis:
        status = self.reporting.status(self.name)
        return Basis(
            portfolio=self.name,
            simulated=self.simulated,
            as_of=iso_utc(self._now),
            is_complete=valuation.is_complete,
            without_price=list(valuation.unpriced),
            last_import_at=iso_utc(status.last_import_at) if status.last_import_at else None,
            open_points=[blocker.value for blocker in status.blockers],
        )


def _positions(valuation: Valuation) -> list[PositionLine]:
    lines = []
    for item in valuation.positions:
        cost = item.position.cost
        gain = None
        if item.gain is not None and cost is not None:
            gain = _ratio(item.gain, cost)
        lines.append(
            PositionLine(
                symbol=item.position.instrument.symbol,
                name=item.position.instrument.name,
                asset_class=item.position.instrument.asset_class.value,
                account=item.position.account,
                weight_percent=percent(item.weight),
                unrealised_gain_percent=gain,
                last_close_eur=None if item.price is None else plain(item.price),
                price_day=None if item.price_day is None else item.price_day.isoformat(),
                price_state=item.state.value,
                price_source=item.source,
            )
        )
    return lines


def _transaction(movement: Movement, valuation: Valuation) -> TransactionLine:
    amount = movement.cash_effect
    in_euros = amount.currency == valuation.total.currency
    size = Money(abs(amount.amount), amount.currency)
    return TransactionLine(
        occurred_at=iso_utc(movement.occurred_at),
        account=movement.account,
        type=movement.type,
        symbol=movement.instrument.symbol if movement.instrument else None,
        name=movement.instrument.name if movement.instrument else None,
        price=None if movement.price is None else plain(movement.price),
        percent_of_current_total=_ratio(size, valuation.total) if in_euros else None,
    )


def _limits(
    connection: Connection, valuation: Valuation, reporting: PortfolioReporting, name: str
) -> tuple[list[LimitLine], list[str], str | None]:
    """Situation actuelle face aux limites. Le verdict d'une proposition vient du moteur."""
    profile = PostgresRiskProfileStore(connection).current()
    if profile is None:
        return [], [], None
    limits = profile.limits
    total = valuation.total
    values: dict[str, Money] = {}
    for item in valuation.positions:
        if item.value is not None:
            symbol = item.position.instrument.symbol
            values[symbol] = values.get(symbol, Money.of(0, total.currency)) + item.value
    known = valuation.is_complete and total.amount > 0
    lines = []

    def add(rule: str, subject: str, current: float | None, limit: float | None) -> None:
        respected = None if current is None or limit is None else current <= limit
        lines.append(
            LimitLine(
                name=rule,
                subject=subject,
                current_percent=percent(current),
                limit_percent=percent(limit),
                is_respected=respected,
            )
        )

    def share(amount: Money) -> float | None:
        return float(amount.amount / total.amount) if known else None

    def bound(limit: object) -> float | None:
        return None if limit is None else float(str(limit))

    for symbol, value in sorted(values.items()):
        add("max_instrument_weight", symbol, share(value), bound(limits.max_instrument_weight))
    for asset_class, weight in valuation.allocation.items():
        if asset_class in limits.max_class_weights:
            limit = bound(limits.max_class_weights[asset_class])
            add("max_class_weights", asset_class, float(weight) if known else None, limit)
    largest = sum(sorted(values.values(), reverse=True)[:LARGEST_LINES], Money.of(0, "EUR"))
    add(
        "max_concentration",
        f"{LARGEST_LINES} plus grandes lignes",
        share(largest),
        bound(limits.max_concentration),
    )
    performance = reporting.performance(name)[0]
    fall = -float(performance.drawdown) if isinstance(performance, Performance) else None
    add("max_drawdown", "baisse actuelle depuis le plus haut", fall, bound(limits.max_drawdown))
    # Seul le respect de ce minimum est dit : sa valeur est un montant.
    enough = None
    if limits.min_cash is not None and known:
        enough = limits.min_cash <= valuation.cash
    lines.append(
        LimitLine(
            name="min_cash",
            subject="espèces, minimum masqué",
            current_percent=_ratio(valuation.cash, total),
            limit_percent=None,
            is_respected=enough,
        )
    )
    return lines, list(limits.missing), profile.status.value


def _series(connection: Connection, symbol: str) -> PriceSeries:
    series = PostgresMarketDataStore(connection).series([symbol]).get(symbol)
    if series is None:
        raise MarketDataError("cotation non confirmée par l'utilisateur pour cet instrument")
    return series


def _provenance(series: PriceSeries, today: date) -> Provenance:
    listing = series.listing
    return Provenance(
        symbol=listing.symbol,
        source=f"{listing.provider}:{listing.provider_symbol}",
        fetched_at=iso_utc(series.fetched_at) if series.fetched_at else None,
        last_day=series.last_day.isoformat() if series.last_day else None,
        state=series.state(today).value,
    )


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 4)


def _above(found: Indicators, average: float | None) -> bool | None:
    return None if found.close is None or average is None else found.close > average


def build(engine: Engine, clock: Clock, _settings: Settings) -> MCPServer:  # noqa: PLR0915
    server = StrictServer(
        "trading-read-mcp",
        instructions="Lecture seule du portefeuille et des cours. " + NOTICE,
        log_level=None,
    )
    database = Database(engine, "ta_read", read_only=True)

    @server.tool(annotations=_READ)
    def get_portfolio(
        portfolio: Portfolio = None, simulated: Simulated = False
    ) -> PortfolioSummary:
        """Vue générale : répartition, part des espèces, fraîcheur et points ouverts."""
        with database.session() as connection:
            found = _Portfolio(connection, clock, portfolio, simulated=simulated)
            valuation = found.valuation()
            return PortfolioSummary(
                **found.basis(valuation).model_dump(),
                cash_percent=_ratio(valuation.cash, valuation.total),
                allocation_percent={k: percent(v) for k, v in valuation.allocation.items()},
                position_count=len(valuation.positions),
            )

    @server.tool(annotations=_READ)
    def get_positions(portfolio: Portfolio = None, simulated: Simulated = False) -> Positions:
        """Chaque ligne : part du total, plus-value latente en pourcentage, dernier cours."""
        with database.session() as connection:
            found = _Portfolio(connection, clock, portfolio, simulated=simulated)
            valuation = found.valuation()
            return Positions(**found.basis(valuation).model_dump(), positions=_positions(valuation))

    @server.tool(annotations=_READ)
    def get_cash_balance(portfolio: Portfolio = None, simulated: Simulated = False) -> CashBalances:
        """Espèces en part du total, par compte. Une autre devise que l'euro est sans valeur."""
        with database.session() as connection:
            found = _Portfolio(connection, clock, portfolio, simulated=simulated)
            valuation = found.valuation()
            euros = valuation.total.currency
            return CashBalances(
                **found.basis(valuation).model_dump(),
                total_percent=_ratio(valuation.cash, valuation.total),
                by_account_percent={
                    f"{c.account}/{c.balance.currency}": _ratio(c.balance, valuation.total)
                    if c.balance.currency == euros
                    else None
                    for c in found.reporting.status(found.name).cash
                },
            )

    @server.tool(annotations=_READ)
    def get_transactions(
        portfolio: Portfolio = None,
        simulated: Simulated = False,
        days: Annotated[int, Field(ge=1, le=3660, description="Période, en jours")] = 90,
        limit: Annotated[int, Field(ge=1, le=200, description="Nombre maximum de lignes")] = 50,
    ) -> Transactions:
        """Achats, ventes, opérations sur titres et dividendes, du plus récent au plus ancien."""
        with database.session() as connection:
            found = _Portfolio(connection, clock, portfolio, simulated=simulated)
            valuation = found.valuation()
            start = clock.now() - timedelta(days=days)
            kept = [
                m
                for m in found.reporting.movements(found.name)
                if m.occurred_at >= start
                and (m.category is not Category.CASH or m.type in _VISIBLE_CASH)
            ]
            kept.sort(key=lambda m: m.occurred_at, reverse=True)
            return Transactions(
                **found.basis(valuation).model_dump(),
                transactions=[_transaction(m, valuation) for m in kept[:limit]],
                note=f"{len(kept)} lignes sur la période. Virements et paiements par carte exclus.",
            )

    @server.tool(annotations=_READ)
    def analyze_portfolio(
        portfolio: Portfolio = None, simulated: Simulated = False
    ) -> PortfolioAnalysis:
        """Parts, concentration, baisse et espèces face aux limites choisies par l'utilisateur."""
        with database.session() as connection:
            found = _Portfolio(connection, clock, portfolio, simulated=simulated)
            valuation = found.valuation()
            lines, missing, status = _limits(connection, valuation, found.reporting, found.name)
            return PortfolioAnalysis(
                **found.basis(valuation).model_dump(),
                limits=lines,
                limits_not_set=missing,
                risk_profile_status=status,
            )

    @server.tool(annotations=_READ)
    def get_performance(
        portfolio: Portfolio = None, simulated: Simulated = False
    ) -> PerformanceReport:
        """Performance passée. TOTAL compte les espèces, INVESTED les titres seuls."""
        with database.session() as connection:
            found = _Portfolio(connection, clock, portfolio, simulated=simulated)
            return PerformanceReport(
                portfolio=found.name,
                simulated=simulated,
                results=[
                    PerformanceLine(
                        scope=item.scope.value,
                        start=item.start.isoformat(),
                        end=item.end.isoformat(),
                        time_weighted_percent=percent(item.time_weighted),
                        annualised_percent=percent(item.annualised),
                        money_weighted_percent=percent(item.money_weighted),
                        max_drawdown_percent=percent(item.max_drawdown),
                        current_drawdown_percent=percent(item.drawdown),
                    )
                    if isinstance(item, Performance)
                    else PerformanceLine(scope=item.scope.value, unavailable=item.reasons)
                    for item in found.reporting.performance(found.name)
                ],
            )

    @server.tool(annotations=_READ)
    def get_market_data(
        symbol: Symbol,
        days: Annotated[int, Field(ge=1, le=400, description="Nombre de séances")] = 60,
    ) -> MarketData:
        """Clôtures quotidiennes en euros, avec leur source, leur date et leur état."""
        with database.session() as connection:
            series = _series(connection, symbol)
            return MarketData(
                **_provenance(series, clock.now().date()).model_dump(),
                bars=[
                    Close(
                        day=bar.day.isoformat(),
                        close_eur=plain(bar.close),
                        volume=None if bar.volume is None else str(bar.volume),
                    )
                    for bar in series.bars[-days:]
                ],
            )

    @server.tool(annotations=_READ)
    def analyze_instrument(symbol: Symbol) -> InstrumentAnalysis:
        """Indicateurs calculés par le code. Ne dit rien du portefeuille."""
        with database.session() as connection:
            series = _series(connection, symbol)
            found = compute(series)
            return InstrumentAnalysis(
                **_provenance(series, clock.now().date()).model_dump(),
                bar_count=found.bar_count,
                close=_rounded(found.close),
                sma_20=_rounded(found.sma_20),
                sma_50=_rounded(found.sma_50),
                sma_200=_rounded(found.sma_200),
                rsi_14=_rounded(found.rsi_14),
                macd_line=_rounded(found.macd.line) if found.macd else None,
                macd_signal=_rounded(found.macd.signal) if found.macd else None,
                annual_volatility_percent=percent(found.annual_volatility),
                support_60_days=_rounded(found.support),
                resistance_60_days=_rounded(found.resistance),
                average_volume_20_days=_rounded(found.average_volume),
            )

    @server.tool(annotations=_READ)
    def get_signals() -> Signals:
        """Constats techniques pour chaque instrument suivi. Ce ne sont pas des conseils."""
        with database.session() as connection:
            store = PostgresMarketDataStore(connection)
            series = store.series([listing.symbol for listing in store.listings()])
            signals = []
            for _symbol, item in sorted(series.items()):
                found = compute(item)
                macd = found.macd
                signals.append(
                    Signal(
                        **_provenance(item, clock.now().date()).model_dump(),
                        above_sma_20=_above(found, found.sma_20),
                        above_sma_50=_above(found, found.sma_50),
                        above_sma_200=_above(found, found.sma_200),
                        macd_above_signal=None if macd is None else macd.line > macd.signal,
                        rsi_14=_rounded(found.rsi_14),
                    )
                )
            return Signals(signals=signals)

    return server


def main() -> None:
    serve(build)
