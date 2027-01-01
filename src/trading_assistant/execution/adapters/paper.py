"""Simulation d'ordres et portefeuille simulé. Aucune écriture dans le portefeuille réel."""

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal

from trading_assistant.execution.domain.execution import (
    Execution,
    can_fill,
    simulated_execution,
)
from trading_assistant.execution.ports import ExecutionStore
from trading_assistant.portfolio.domain.control import ControlBalance
from trading_assistant.portfolio.domain.instrument import AssetClass
from trading_assistant.portfolio.domain.ledger import Qualification, rebuild
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.ports import (
    Capability,
    CapabilityDetail,
    ImportBatch,
    Origin,
    PortfolioRecord,
    ReadsPortfolio,
    ReadsPrices,
)
from trading_assistant.risk.domain.operation import Operation
from trading_assistant.risk.domain.profile import ASSET_CLASSES
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import ExecutionError, LedgerError


class PaperTradingAdapter:
    @property
    def format_version(self) -> str:
        return "paper/1"

    def capabilities(self) -> Mapping[Capability, CapabilityDetail]:
        classes = frozenset(AssetClass(name) for name in ASSET_CLASSES)
        return {
            Capability.SIMULATE_EXECUTION: CapabilityDetail(
                Origin.SIMULATED, "dernière clôture connue", classes
            )
        }

    def simulate(
        self, proposal_id: str, order: Operation, last_close: Decimal, now: datetime, actor: str
    ) -> Execution | None:
        if not can_fill(order, last_close):
            return None
        return simulated_execution(proposal_id, order, now, actor)


class PaperPortfolio:
    """Portefeuille réel auquel s'ajoutent les exécutions simulées, en lecture seule."""

    def __init__(self, real: ReadsPortfolio, store: ExecutionStore) -> None:
        self._real = real
        self._store = store

    def find(self, name: str) -> PortfolioRecord | None:
        return self._real.find(name)

    def movements(self, portfolio_id: str) -> Sequence[Movement]:
        movements = self._real.movements(portfolio_id)
        simulated = self._store.simulated(portfolio_id)
        if not simulated:
            return movements
        combined = [*movements, *simulated]
        try:
            rebuild(combined)
        except LedgerError:
            raise ExecutionError(
                "la simulation vend des titres que vous n'avez plus : la recommencer avec"
                " paper-reset"
            ) from None
        return combined

    def qualifications(self, portfolio_id: str) -> Sequence[Qualification]:
        return self._real.qualifications(portfolio_id)

    def controls(self, portfolio_id: str) -> Sequence[ControlBalance]:
        return self._real.controls(portfolio_id)

    def batches(self, portfolio_id: str) -> Sequence[ImportBatch]:
        return self._real.batches(portfolio_id)


class LastPrice:
    def __init__(self, prices: ReadsPrices) -> None:
        self._prices = prices

    def last_close(self, symbol: str, today: date) -> Decimal:
        history = self._prices.histories([symbol], today).get(symbol)
        if history is None or history.state is not DataState.FRESH:
            raise ExecutionError("cours absent, ancien ou incertain : simulation impossible")
        return history.closes[-1]
