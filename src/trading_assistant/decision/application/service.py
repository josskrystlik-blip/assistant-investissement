"""Cas d'usage des propositions.

Il n'existe ici aucune méthode d'approbation : elle arrivera avec la console et sa signature.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

from trading_assistant.audit.application.service import AuditLog
from trading_assistant.decision.domain.proposal import Event, Proposal, ProposalRecord
from trading_assistant.decision.domain.state import OPEN, State, check_transition
from trading_assistant.decision.ports import GathersFacts, OrderRequest, ProposalStore
from trading_assistant.risk.domain.operation import CURRENCY, Operation
from trading_assistant.risk.domain.rules import Verdict, evaluate
from trading_assistant.risk.ports import RiskProfileStore
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import ProposalError, RiskProfileError
from trading_assistant.shared.money import Money, Quantity


@dataclass(frozen=True, slots=True)
class Decision:
    record: ProposalRecord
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
        self._store.lock()
        self._expire()
        profile = self._profiles.current()
        if profile is None:
            raise RiskProfileError("aucun profil de risque enregistré")
        target = self._store.target(request.portfolio, request.symbol)
        now = self._clock.now()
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
            valid_until=now + timedelta(minutes=request.valid_minutes),
        )
        if request.supersedes_id is not None:
            self._supersede(request.supersedes_id, target.portfolio_id)
        proposal = Proposal(
            id=str(uuid.uuid4()),
            portfolio_id=target.portfolio_id,
            operation=operation,
            justification=request.justification,
            created_by=self._actor,
            created_at=now,
            supersedes_id=request.supersedes_id,
        )
        pending = [
            record.proposal.operation
            for record in self._store.open()
            if record.proposal.portfolio_id == target.portfolio_id
            and record.proposal.operation.mode is request.mode
        ]
        facts = self._facts.gather(request.portfolio, operation, pending, now)
        verdict = evaluate(operation, profile, facts)

        self._store.add(proposal)
        draft = Event(State.DRAFT, self._actor, "proposition créée", now)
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
