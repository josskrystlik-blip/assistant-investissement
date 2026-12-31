"""Interfaces du module d'exécution. Aucune ne permet de passer un ordre réel."""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from trading_assistant.execution.domain.execution import Execution
from trading_assistant.execution.domain.reconciliation import Expected
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.ports import BrokerAdapter, PortfolioRecord
from trading_assistant.risk.domain.operation import Operation


class VerifiesApprovals(Protocol):
    def verify(self, proposal_id: str) -> None:
        """Revérifie la signature conservée, ou lève `ApprovalError`."""
        ...


class ReadsLastPrice(Protocol):
    def last_close(self, symbol: str, today: date) -> Decimal:
        """Dernière clôture, si elle est récente et vraisemblable. Sinon lève `ExecutionError`."""
        ...


class SimulatesExecution(BrokerAdapter, Protocol):
    def simulate(
        self, proposal_id: str, order: Operation, last_close: Decimal, now: datetime, actor: str
    ) -> Execution | None:
        """Exécution fictive, ou rien si le cours ne respecte pas la limite."""
        ...


class ExecutionStore(Protocol):
    """Stockage dans la transaction de l'appelant, en ajout seul."""

    def add_execution(self, execution: Execution) -> None: ...
    def execution(self, proposal_id: str) -> Execution | None: ...
    def expected(self, portfolio_id: str) -> Sequence[Expected]:
        """Ordres réels approuvés, du plus récent au plus ancien."""
        ...

    def add_match(
        self, portfolio_id: str, proposal_id: str, reference: str, actor: str, at: datetime
    ) -> None: ...
    def add_closure(self, proposal_id: str, reason: str, actor: str, at: datetime) -> None: ...
    def simulated(self, portfolio_id: str) -> Sequence[Movement]:
        """Mouvements fictifs depuis la dernière remise à zéro."""
        ...

    def add_reset(self, portfolio_id: str, reason: str, actor: str, at: datetime) -> None: ...
    def portfolios(self) -> Sequence[PortfolioRecord]: ...
