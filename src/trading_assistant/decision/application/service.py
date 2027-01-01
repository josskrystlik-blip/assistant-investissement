"""Cas d'usage des propositions.

`mark_approved` ne suffit pas à approuver : la base refuse cet état sans approbation signée, que
seul le module `approval` enregistre.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from trading_assistant.audit.application.service import AuditLog
from trading_assistant.decision.domain.proposal import Event, Proposal, ProposalRecord
from trading_assistant.decision.domain.sizing import ORDER_COSTS, Aim, size_order
from trading_assistant.decision.domain.state import OPEN, State, check_transition
from trading_assistant.decision.ports import (
    GathersFacts,
    OrderRequest,
    ProposalStore,
    Subject,
    Target,
    WeightRequest,
)
from trading_assistant.risk.domain.operation import CURRENCY, Operation
from trading_assistant.risk.domain.profile import RiskProfile
from trading_assistant.risk.domain.rules import Verdict, evaluate
from trading_assistant.risk.ports import RiskProfileStore
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import HaltedError, ProposalError, RiskProfileError
from trading_assistant.shared.money import Money, Quantity, plain


@dataclass(frozen=True, slots=True)
class Decision:
    record: ProposalRecord
    verdict: Verdict


@dataclass(frozen=True, slots=True)
class Review:
    """Nouveau contrôle d'une proposition en attente, au moment de la consulter ou d'approuver."""

    record: ProposalRecord
    profile: RiskProfile
    verdict: Verdict


class DecisionService:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        store: ProposalStore,
        profiles: RiskProfileStore,
        facts: GathersFacts,
        audit: AuditLog,
        clock: Clock,
        actor: str,
    ) -> None:
        self._store = store
        self._profiles = profiles
        self._facts = facts
        self._audit = audit
        self._clock = clock
        self._actor = actor

    def propose(self, request: OrderRequest) -> Decision:
        """Contrôle la demande : elle attend une approbation ou elle est refusée."""
        target = self._start(request.portfolio, request.symbol, request.supersedes_id)
        operation = Operation(
            mode=request.mode,
            account=request.account,
            symbol=request.symbol,
            asset_class=target.asset_class,
            side=request.side,
            quantity=Quantity.of(request.quantity),
            limit_price=Quantity.of(request.limit_price).value,
            max_amount=Money.of(request.max_amount, CURRENCY),
            estimated_costs=Money.of(request.estimated_costs, CURRENCY),
            valid_until=self._clock.now() + timedelta(minutes=request.valid_minutes),
        )
        return self._submit(target, operation, request, "proposition créée")

    def propose_weight(self, request: WeightRequest) -> Decision:
        """Calcule la quantité à partir de la part visée, puis suit le même contrôle."""
        target = self._start(request.portfolio, request.symbol, request.supersedes_id)
        now = self._clock.now()
        subject = Subject(target.portfolio_id, request.mode, request.account, request.symbol)
        limit_price = Quantity.of(request.limit_price).value
        aim = Aim(
            request.symbol, target.asset_class, request.side, request.target_weight, limit_price
        )
        size = size_order(aim, self._facts.gather(subject, (), now))
        operation = Operation(
            mode=request.mode,
            account=request.account,
            symbol=request.symbol,
            asset_class=target.asset_class,
            side=request.side,
            quantity=size.quantity,
            limit_price=limit_price,
            max_amount=size.max_amount,
            estimated_costs=ORDER_COSTS,
            valid_until=now + timedelta(minutes=request.valid_minutes),
        )
        share = plain(request.target_weight * 100)
        reason = f"part visée {share} %, quantité et montant calculés par le code"
        return self._submit(target, operation, request, reason)

    def _start(self, portfolio: str, symbol: str, supersedes_id: str | None) -> Target:
        self._store.lock()
        self.require_running()
        self._expire()
        target = self._store.target(portfolio, symbol)
        if supersedes_id is not None:
            self._supersede(supersedes_id, target.portfolio_id)
        return target

    def _submit(
        self,
        target: Target,
        operation: Operation,
        request: OrderRequest | WeightRequest,
        origin: str,
    ) -> Decision:
        profile = self._profile()
        now = self._clock.now()
        proposal = Proposal(
            id=str(uuid.uuid4()),
            portfolio_id=target.portfolio_id,
            operation=operation,
            justification=request.justification,
            created_by=self._actor,
            created_at=now,
            supersedes_id=request.supersedes_id,
        )
        verdict = self._evaluate(proposal, profile)

        self._store.add(proposal)
        draft = Event(State.DRAFT, self._actor, origin, now)
        self._store.add_event(proposal.id, 1, draft)
        self._store.add_verdict(proposal.id, profile, verdict, now)
        self._audit.record(
            self._actor,
            "PROPOSAL_CREATED",
            {
                "proposal": proposal.id,
                "digest": proposal.digest,
                "profile_version": profile.version,
                "failed_rules": [result.rule for result in verdict.failures],
            },
        )
        failed = ", ".join(result.rule for result in verdict.failures)
        reason = f"refus du contrôle de risque : {failed}" if failed else "contrôles réussis"
        target_state = State.REJECTED if failed else State.PENDING_APPROVAL
        record = self._move(ProposalRecord(proposal, (draft,)), target_state, reason)
        return Decision(record, verdict)

    def lock(self) -> None:
        self._store.lock()

    def require_running(self) -> None:
        if self._store.is_halted():
            raise HaltedError("arrêt d'urgence actif")

    def _profile(self) -> RiskProfile:
        profile = self._profiles.current()
        if profile is None:
            raise RiskProfileError("aucun profil de risque enregistré")
        return profile

    def _evaluate(self, proposal: Proposal, profile: RiskProfile) -> Verdict:
        operation = proposal.operation
        # Un ordre déjà passé compte jusqu'à ce que l'export le fasse entrer dans les positions.
        others = [
            record.proposal.operation
            for record in [*self._store.open(), *self._store.unsettled(proposal.portfolio_id)]
            if record.proposal.portfolio_id == proposal.portfolio_id
            and record.proposal.operation.mode is operation.mode
            and record.proposal.id != proposal.id
        ]
        subject = Subject(
            proposal.portfolio_id, operation.mode, operation.account, operation.symbol
        )
        facts = self._facts.gather(subject, others, self._clock.now())
        return evaluate(operation, profile, facts)

    def get(self, proposal_id: str) -> ProposalRecord:
        return self._store.get(proposal_id)

    def review(self, proposal_id: str) -> Review:
        self._store.lock()
        record = self._store.get(proposal_id)
        if record.state is not State.PENDING_APPROVAL:
            raise ProposalError("cette proposition n'attend pas d'approbation")
        profile = self._profile()
        return Review(record, profile, self._evaluate(record.proposal, profile))

    def record_review(self, review: Review) -> None:
        self._store.add_verdict(
            review.record.proposal.id, review.profile, review.verdict, self._clock.now()
        )

    def mark_approved(self, record: ProposalRecord) -> ProposalRecord:
        return self._move(record, State.APPROVED, "approbation signée")

    def mark_executed(self, record: ProposalRecord, reason: str) -> ProposalRecord:
        """La base exige une exécution enregistrée, elle-même liée à une approbation signée."""
        return self._move(record, State.EXECUTED, reason)

    def mark_failed(self, record: ProposalRecord, reason: str) -> ProposalRecord:
        return self._move(record, State.FAILED, reason)

    def cancel_all(self, reason: str) -> Sequence[ProposalRecord]:
        self._store.lock()
        return [self._move(record, State.CANCELLED, reason) for record in self._store.open()]

    def reject(self, proposal_id: str, reason: str) -> ProposalRecord:
        return self._close(proposal_id, State.REJECTED, reason)

    def cancel(self, proposal_id: str, reason: str) -> ProposalRecord:
        return self._close(proposal_id, State.CANCELLED, reason)

    def expire(self) -> Sequence[ProposalRecord]:
        self._store.lock()
        return self._expire()

    def _expire(self) -> Sequence[ProposalRecord]:
        now = self._clock.now()
        return [
            self._move(record, State.EXPIRED, "durée de validité dépassée")
            for record in self._store.open()
            if record.proposal.operation.valid_until <= now
        ]

    def _supersede(self, proposal_id: str, portfolio_id: str) -> None:
        """Une modification annule l'ancienne proposition, même si la nouvelle est refusée."""
        old = self._store.get(proposal_id)
        if old.proposal.portfolio_id != portfolio_id or old.state not in OPEN:
            raise ProposalError("la proposition à remplacer n'est plus ouverte")
        self._move(old, State.CANCELLED, "remplacée par une nouvelle proposition")

    def _close(self, proposal_id: str, target: State, reason: str) -> ProposalRecord:
        if not reason.strip():
            raise ProposalError("une raison est requise")
        self._store.lock()
        return self._move(self._store.get(proposal_id), target, reason)

    def _move(self, record: ProposalRecord, target: State, reason: str) -> ProposalRecord:
        check_transition(record.state, target)
        event = Event(target, self._actor, reason, self._clock.now())
        self._store.add_event(record.proposal.id, len(record.events) + 1, event)
        self._audit.record(
            self._actor,
            "PROPOSAL_STATE_CHANGED",
            {
                "proposal": record.proposal.id,
                "digest": record.proposal.digest,
                "from": record.state.value,
                "to": target.value,
            },
        )
        return ProposalRecord(record.proposal, (*record.events, event))
