"""Suites d'une approbation : simulation, fiche d'ordre, déclaration et rapprochement."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from trading_assistant.audit.application.service import AuditLog
from trading_assistant.decision.application.service import DecisionService
from trading_assistant.decision.domain.proposal import ProposalRecord
from trading_assistant.decision.domain.state import State
from trading_assistant.execution.domain.execution import (
    Evidence,
    Execution,
    outcome_of_movements,
)
from trading_assistant.execution.domain.reconciliation import (
    Expected,
    Report,
    automatic_matches,
    fits,
    report,
    trades,
)
from trading_assistant.execution.ports import (
    ExecutionStore,
    ReadsLastPrice,
    SimulatesExecution,
    VerifiesApprovals,
)
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.ports import PortfolioRecord, ReadsPortfolio
from trading_assistant.risk.domain.operation import ZERO, Mode
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import ExecutionError
from trading_assistant.shared.money import QUANTITY_SCALE, Money, Quantity


@dataclass(frozen=True, slots=True)
class Declaration:
    """Ce que l'utilisateur lit dans Trade Republic après avoir passé l'ordre."""

    quantity: Quantity
    price: Decimal
    costs: Money
    executed_at: datetime


class ExecutionService:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        store: ExecutionStore,
        portfolios: ReadsPortfolio,
        simulator: SimulatesExecution,
        prices: ReadsLastPrice,
        decisions: DecisionService,
        approvals: VerifiesApprovals,
        audit: AuditLog,
        clock: Clock,
        actor: str,
    ) -> None:
        self._store = store
        self._portfolios = portfolios
        self._simulator = simulator
        self._prices = prices
        self._decisions = decisions
        self._approvals = approvals
        self._audit = audit
        self._clock = clock
        self._actor = actor

    def _usable(self, proposal_id: str, mode: Mode) -> ProposalRecord:
        """Proposition approuvée, encore valable, dont la signature vient d'être revérifiée."""
        self._decisions.require_running()
        record = self._decisions.get(proposal_id)
        order = record.proposal.operation
        if order.mode is not mode:
            raise ExecutionError("cette proposition n'est pas de ce mode")
        if record.state is not State.APPROVED or order.valid_until <= self._clock.now():
            raise ExecutionError("cette proposition n'est pas approuvée ou n'est plus valable")
        self._approvals.verify(proposal_id)
        return record

    def simulate(self, proposal_id: str) -> Execution | None:
        """Rend l'exécution fictive, ou rien si l'ordre n'aurait pas pu passer."""
        self._decisions.lock()
        record = self._usable(proposal_id, Mode.PAPER)
        order = record.proposal.operation
        now = self._clock.now()
        close = self._prices.last_close(order.symbol, now.date())
        found = self._simulator.simulate(proposal_id, order, close, now, self._actor)
        if found is None:
            self._decisions.mark_failed(record, "le dernier cours ne respecte pas le prix limite")
            return None
        self._record(found)
        self._decisions.mark_executed(record, "exécution simulée au prix limite")
        return found

    def order_sheet(self, proposal_id: str) -> ProposalRecord:
        """Autorise l'affichage de la fiche à recopier. Rien n'est envoyé."""
        return self._usable(proposal_id, Mode.REAL)

    def execution(self, proposal_id: str) -> Execution | None:
        return self._store.execution(proposal_id)

    def _expected(self, record: ProposalRecord) -> Expected:
        """Ordre réel déjà approuvé, même périmé ou annulé depuis."""
        for item in self._store.expected(record.proposal.portfolio_id):
            if item.proposal.id == record.proposal.id:
                return item
        raise ExecutionError("cette proposition réelle n'a jamais été approuvée")

    def declare(self, proposal_id: str, found: Declaration) -> Execution:
        """Enregistre ce que l'utilisateur a passé lui-même, écarts compris."""
        self._decisions.lock()
        record = self._decisions.get(proposal_id)
        expected = self._expected(record)
        if expected.execution is not None:
            raise ExecutionError("cet ordre est déjà enregistré")
        now = self._clock.now()
        if not expected.approved_at.replace(second=0, microsecond=0) <= found.executed_at <= now:
            raise ExecutionError("l'heure doit être comprise entre l'approbation et maintenant")
        execution = Execution(
            proposal_id,
            Evidence.DECLARED,
            found.quantity,
            found.price,
            found.costs,
            found.executed_at,
            now,
            self._actor,
        )
        self._record(execution)
        if record.state is State.APPROVED:
            self._decisions.mark_executed(record, "ordre passé, déclaré par l'utilisateur")
        return execution

    def _record(self, execution: Execution) -> None:
        self._store.add_execution(execution)
        self._audit.record(
            self._actor,
            "EXECUTION_RECORDED",
            {
                "proposal": execution.proposal_id,
                "evidence": execution.evidence.value,
                "quantity": str(execution.quantity),
            },
        )

    # Rapprochement

    def _portfolio(self, name: str) -> PortfolioRecord:
        found = self._portfolios.find(name)
        if found is None:
            raise ExecutionError("portefeuille inconnu")
        return found

    def portfolios(self) -> Sequence[PortfolioRecord]:
        return self._store.portfolios()

    def reconcile(self, portfolio: str) -> int:
        """Rapproche les cas certains et rend leur nombre. Relancer ne change rien."""
        self._decisions.lock()
        identifier = self._portfolio(portfolio).id
        pairs = automatic_matches(
            self._store.expected(identifier), self._portfolios.movements(identifier)
        )
        for expected, movement in pairs:
            self._match(expected, [movement])
        return len(pairs)

    def link(self, proposal_id: str, references: Sequence[str]) -> None:
        """Rapproche à la main, par exemple un ordre exécuté en plusieurs fois."""
        self._decisions.lock()
        expected = self._expected(self._decisions.get(proposal_id))
        portfolio_id = expected.proposal.portfolio_id
        known = {m.reference: m for m in trades(self._portfolios.movements(portfolio_id))}
        used = {r for item in self._store.expected(portfolio_id) for r in item.references}
        chosen = [known.get(reference) for reference in dict.fromkeys(references)]
        movements = [m for m in chosen if m and m.reference not in used and fits(expected, m)]
        if not movements or len(movements) != len(chosen):
            raise ExecutionError("transaction inconnue, déjà rapprochée ou sans rapport")
        if expected.is_closed:
            raise ExecutionError("cet ordre a été clos")
        self._match(expected, movements)

    def _match(self, expected: Expected, movements: Sequence[Movement]) -> None:
        proposal = expected.proposal
        now = self._clock.now()
        if expected.execution is None:
            outcome = outcome_of_movements(movements)
            price = outcome.worst_price.quantize(Decimal(1).scaleb(-QUANTITY_SCALE))
            self._record(
                Execution(
                    proposal.id,
                    Evidence.RECONCILED,
                    outcome.quantity,
                    price,
                    # Un impôt remboursé peut dépasser les frais : ce n'est pas un coût négatif.
                    max(outcome.costs, ZERO),
                    outcome.first_at,
                    max(now, outcome.first_at),
                    self._actor,
                )
            )
            record = self._decisions.get(proposal.id)
            if record.state is State.APPROVED:
                self._decisions.mark_executed(record, "ordre retrouvé dans l'export")
        for movement in movements:
            self._store.add_match(
                proposal.portfolio_id, proposal.id, movement.reference, self._actor, now
            )
        self._audit.record(
            self._actor,
            "EXECUTION_RECONCILED",
            {"proposal": proposal.id, "movements": [m.reference for m in movements]},
        )

    def close(self, proposal_id: str, reason: str) -> None:
        """Clôt une déclaration erronée, introuvable dans l'export."""
        if not reason.strip():
            raise ExecutionError("une raison est requise")
        self._decisions.lock()
        expected = self._expected(self._decisions.get(proposal_id))
        if expected.execution is None or expected.references or expected.is_closed:
            raise ExecutionError("aucune déclaration à clore")
        self._store.add_closure(proposal_id, reason, self._actor, self._clock.now())
        self._audit.record(self._actor, "EXECUTION_CLOSED", {"proposal": proposal_id})

    def follow_up(self, portfolio: str) -> Report:
        identifier = self._portfolio(portfolio).id
        imports = [batch.imported_at for batch in self._portfolios.batches(identifier)]
        return report(
            self._store.expected(identifier),
            self._portfolios.movements(identifier),
            max(imports, default=None),
        )

    def reset_simulation(self, portfolio: str, reason: str) -> None:
        """Repart du portefeuille réel. Les simulations passées restent consultables."""
        if not reason.strip():
            raise ExecutionError("une raison est requise")
        self._decisions.lock()
        identifier = self._portfolio(portfolio).id
        self._store.add_reset(identifier, reason, self._actor, self._clock.now())
        self._audit.record(self._actor, "SIMULATION_RESET", {"portfolio": identifier})
