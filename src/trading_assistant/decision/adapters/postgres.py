"""Propositions dans PostgreSQL. Le contenu et l'historique des états sont en ajout seul."""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Row, text

from trading_assistant.decision.adapters.request_json import read_justification
from trading_assistant.decision.domain.proposal import (
    ORDER_TYPE,
    Event,
    Proposal,
    ProposalRecord,
)
from trading_assistant.decision.domain.state import OPEN, State
from trading_assistant.decision.ports import StoredVerdict, Target
from trading_assistant.risk.domain.operation import CURRENCY, Mode, Operation, Side
from trading_assistant.risk.domain.profile import RiskProfile
from trading_assistant.risk.domain.rules import Outcome, RuleResult, Verdict
from trading_assistant.shared.canonical import canonical_json
from trading_assistant.shared.errors import ProposalError
from trading_assistant.shared.money import Money, Quantity

_LOCK_KEY = 7_201_004  # verrou consultatif réservé aux propositions


def _identifier(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as error:
        raise ProposalError("identifiant de proposition invalide") from error


def _to_proposal(row: Row[Any]) -> Proposal:
    proposal = Proposal(
        id=str(row.id),
        portfolio_id=str(row.portfolio_id),
        operation=Operation(
            mode=Mode(row.mode),
            account=row.account,
            symbol=row.symbol,
            asset_class=row.asset_class,
            side=Side(row.side),
            quantity=Quantity(row.quantity),
            limit_price=row.limit_price,
            max_amount=Money(row.max_amount, row.currency),
            estimated_costs=Money(row.estimated_costs, row.currency),
            valid_until=row.valid_until,
        ),
        justification=read_justification(row.justification_text),
        created_by=row.created_by,
        created_at=row.created_at,
        supersedes_id=None if row.supersedes_id is None else str(row.supersedes_id),
    )
    if proposal.digest != row.digest:
        raise ProposalError("contenu altéré : l'empreinte ne correspond plus")
    return proposal


class PostgresProposalStore:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def lock(self) -> None:
        self._connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})

    def is_halted(self) -> bool:
        return bool(
            self._connection.scalar(text("SELECT halted FROM halt_event ORDER BY id DESC LIMIT 1"))
        )

    def target(self, portfolio: str, symbol: str) -> Target:
        found = self._connection.scalar(
            text("SELECT id FROM portfolio WHERE name = :name AND kind = 'REAL'"),
            {"name": portfolio},
        )
        if found is None:
            raise ProposalError("portefeuille inconnu")
        asset_class = self._connection.scalar(
            text("SELECT asset_class FROM instrument WHERE symbol = :symbol"), {"symbol": symbol}
        )
        if asset_class is None:
            raise ProposalError("instrument inconnu : l'ajouter avec instrument-add")
        return Target(str(found), asset_class)

    def instrument_names(self) -> dict[str, str]:
        rows = self._connection.execute(text("SELECT symbol, name FROM instrument"))
        return {row.symbol: row.name for row in rows}

    def add(self, proposal: Proposal) -> None:
        order = proposal.operation
        self._connection.execute(
            text("""
                INSERT INTO proposal (id, portfolio_id, instrument_id, account, mode, side,
                    quantity, order_type, limit_price, max_amount, estimated_costs, currency,
                    valid_until, justification, created_by, created_at, supersedes_id, digest)
                SELECT :id, :portfolio, i.id, :account, :mode, :side, :quantity, :order_type,
                    :limit_price, :max_amount, :costs, :currency, :valid_until,
                    CAST(:justification AS jsonb), :created_by, :created_at, :supersedes, :digest
                  FROM instrument i WHERE i.symbol = :symbol
            """),
            {
                "id": uuid.UUID(proposal.id),
                "portfolio": uuid.UUID(proposal.portfolio_id),
                "symbol": order.symbol,
                "account": order.account,
                "mode": order.mode.value,
                "side": order.side.value,
                "quantity": order.quantity.value,
                "order_type": ORDER_TYPE,
                "limit_price": order.limit_price,
                "max_amount": order.max_amount.amount,
                "costs": order.estimated_costs.amount,
                "currency": CURRENCY,
                "valid_until": order.valid_until,
                "justification": canonical_json(proposal.justification.as_json()),
                "created_by": proposal.created_by,
                "created_at": proposal.created_at,
                "supersedes": uuid.UUID(proposal.supersedes_id) if proposal.supersedes_id else None,
                "digest": proposal.digest,
            },
        )

    def add_event(self, proposal_id: str, sequence: int, event: Event) -> None:
        self._connection.execute(
            text(
                "INSERT INTO proposal_event VALUES (:id, :sequence, :state, :actor, :reason, :at)"
            ),
            {
                "id": uuid.UUID(proposal_id),
                "sequence": sequence,
                "state": event.state.value,
                "actor": event.actor,
                "reason": event.reason,
                "at": event.occurred_at,
            },
        )

    def add_verdict(
        self, proposal_id: str, profile: RiskProfile, verdict: Verdict, at: datetime
    ) -> None:
        self._connection.execute(
            text("""
                INSERT INTO risk_verdict
                VALUES (:id, :proposal, :profile, :accepted, CAST(:results AS jsonb), :at)
            """),
            {
                "id": uuid.uuid4(),
                "proposal": uuid.UUID(proposal_id),
                "profile": profile.version,
                "accepted": verdict.accepted,
                "results": canonical_json([result.as_json() for result in verdict.results]),
                "at": at,
            },
        )

    def get(self, proposal_id: str) -> ProposalRecord:
        found = self._records([_identifier(proposal_id)])
        if not found:
            raise ProposalError("proposition inconnue")
        return found[0]

    def open(self) -> Sequence[ProposalRecord]:
        rows = self._connection.scalars(
            text("""
                SELECT e.proposal_id FROM (
                    SELECT DISTINCT ON (proposal_id) proposal_id, state
                      FROM proposal_event ORDER BY proposal_id, sequence DESC) e
                 WHERE e.state = ANY(:states)
            """),
            {"states": [state.value for state in OPEN]},
        )
        return self._records(rows.all())

    def unsettled(self, portfolio_id: str) -> Sequence[ProposalRecord]:
        rows = self._connection.scalars(
            text("""
                SELECT x.proposal_id FROM execution x JOIN proposal p ON p.id = x.proposal_id
                 WHERE p.portfolio_id = :portfolio AND x.evidence = 'DECLARED'
                   AND NOT EXISTS (
                       SELECT 1 FROM reconciliation r WHERE r.proposal_id = x.proposal_id)
                   AND NOT EXISTS (
                       SELECT 1 FROM execution_closure c WHERE c.proposal_id = x.proposal_id)
            """),
            {"portfolio": uuid.UUID(portfolio_id)},
        )
        return self._records(rows.all())

    def recent(self, limit: int) -> Sequence[ProposalRecord]:
        rows = self._connection.scalars(
            text("SELECT id FROM proposal ORDER BY created_at DESC, id LIMIT :limit"),
            {"limit": limit},
        )
        return self._records(rows.all())[::-1]

    def verdicts(self, proposal_id: str) -> Sequence[StoredVerdict]:
        rows = self._connection.execute(
            text("SELECT * FROM risk_verdict WHERE proposal_id = :id ORDER BY evaluated_at"),
            {"id": _identifier(proposal_id)},
        )
        return [
            StoredVerdict(
                row.profile_version,
                row.evaluated_at,
                row.accepted,
                tuple(_result(item) for item in row.results),
            )
            for row in rows
        ]

    def _records(self, identifiers: Sequence[uuid.UUID]) -> list[ProposalRecord]:
        parameters = {"ids": list(identifiers)}
        events: dict[uuid.UUID, list[Event]] = defaultdict(list)
        for row in self._connection.execute(
            text("SELECT * FROM proposal_event WHERE proposal_id = ANY(:ids) ORDER BY sequence"),
            parameters,
        ):
            events[row.proposal_id].append(
                Event(State(row.state), row.actor, row.reason, row.occurred_at)
            )
        rows = self._connection.execute(
            text("""
                SELECT p.*, p.justification::text AS justification_text, i.symbol, i.asset_class
                  FROM proposal p JOIN instrument i ON i.id = p.instrument_id
                 WHERE p.id = ANY(:ids) ORDER BY p.created_at, p.id
            """),
            parameters,
        )
        return [ProposalRecord(_to_proposal(row), tuple(events[row.id])) for row in rows]


def _result(item: Mapping[str, Any]) -> RuleResult:
    return RuleResult(
        item["rule"], Outcome(item["outcome"]), item["detail"], item["measured"], item["limit"]
    )
