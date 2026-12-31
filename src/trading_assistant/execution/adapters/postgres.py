"""Exécutions et rapprochements dans PostgreSQL, en ajout seul."""

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Row, text

from trading_assistant.decision.ports import ProposalStore
from trading_assistant.execution.domain.execution import (
    Evidence,
    Execution,
    simulated_movement,
)
from trading_assistant.execution.domain.reconciliation import Expected
from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.ports import PortfolioRecord
from trading_assistant.risk.domain.operation import CURRENCY
from trading_assistant.shared.money import Money, Quantity


def _to_execution(row: Row[Any]) -> Execution:
    return Execution(
        str(row.proposal_id),
        Evidence(row.evidence),
        Quantity(row.quantity),
        row.price,
        Money(row.costs, CURRENCY),
        row.executed_at,
        row.recorded_at,
        row.actor,
    )


class PostgresExecutionStore:
    def __init__(self, connection: Connection, proposals: ProposalStore) -> None:
        self._connection = connection
        self._proposals = proposals

    def add_execution(self, execution: Execution) -> None:
        self._connection.execute(
            text("""
                INSERT INTO execution
                VALUES (:id, :evidence, :quantity, :price, :costs, :executed, :recorded, :actor)
            """),
            {
                "id": uuid.UUID(execution.proposal_id),
                "evidence": execution.evidence.value,
                "quantity": execution.quantity.value,
                "price": execution.price,
                "costs": execution.costs.amount,
                "executed": execution.executed_at,
                "recorded": execution.recorded_at,
                "actor": execution.actor,
            },
        )

    def execution(self, proposal_id: str) -> Execution | None:
        row = self._connection.execute(
            text("SELECT * FROM execution WHERE proposal_id = :id"), {"id": uuid.UUID(proposal_id)}
        ).one_or_none()
        return None if row is None else _to_execution(row)

    def expected(self, portfolio_id: str) -> Sequence[Expected]:
        parameters = {"portfolio": uuid.UUID(portfolio_id)}
        references: dict[str, list[str]] = defaultdict(list)
        for row in self._connection.execute(
            text("""
                SELECT proposal_id, reference FROM reconciliation
                 WHERE portfolio_id = :portfolio ORDER BY recorded_at, reference
            """),
            parameters,
        ):
            references[str(row.proposal_id)].append(row.reference)
        rows = self._connection.execute(
            text("""
                SELECT a.proposal_id, a.approved_at, c.proposal_id IS NOT NULL AS is_closed
                  FROM approval a JOIN proposal p ON p.id = a.proposal_id
                  LEFT JOIN execution_closure c ON c.proposal_id = a.proposal_id
                 WHERE p.portfolio_id = :portfolio AND p.mode = 'REAL'
                 ORDER BY a.approved_at DESC, a.proposal_id
            """),
            parameters,
        ).all()
        found = []
        for row in rows:
            identifier = str(row.proposal_id)
            record = self._proposals.get(identifier)
            found.append(
                Expected(
                    record.proposal,
                    record.state,
                    row.approved_at,
                    self.execution(identifier),
                    tuple(references[identifier]),
                    row.is_closed,
                )
            )
        return found

    def add_match(
        self, portfolio_id: str, proposal_id: str, reference: str, actor: str, at: datetime
    ) -> None:
        self._connection.execute(
            text("INSERT INTO reconciliation VALUES (:portfolio, :reference, :id, :actor, :at)"),
            {
                "portfolio": uuid.UUID(portfolio_id),
                "reference": reference,
                "id": uuid.UUID(proposal_id),
                "actor": actor,
                "at": at,
            },
        )

    def add_closure(self, proposal_id: str, reason: str, actor: str, at: datetime) -> None:
        self._connection.execute(
            text("INSERT INTO execution_closure VALUES (:id, :reason, :actor, :at)"),
            {"id": uuid.UUID(proposal_id), "reason": reason, "actor": actor, "at": at},
        )

    def simulated(self, portfolio_id: str) -> Sequence[Movement]:
        rows = self._connection.execute(
            text("""
                SELECT e.*, i.name FROM execution e
                  JOIN proposal p ON p.id = e.proposal_id
                  JOIN instrument i ON i.id = p.instrument_id
                 WHERE p.portfolio_id = :portfolio AND e.evidence = 'SIMULATED'
                   AND NOT EXISTS (
                       SELECT 1 FROM simulation_reset r
                        WHERE r.portfolio_id = p.portfolio_id AND r.occurred_at >= e.recorded_at)
                 ORDER BY e.executed_at, e.proposal_id
            """),
            {"portfolio": uuid.UUID(portfolio_id)},
        ).all()
        found = []
        for row in rows:
            order = self._proposals.get(str(row.proposal_id)).proposal.operation
            instrument = Instrument(AssetClass(order.asset_class), order.symbol, row.name)
            found.append(simulated_movement(_to_execution(row), order, instrument))
        return found

    def add_reset(self, portfolio_id: str, reason: str, actor: str, at: datetime) -> None:
        self._connection.execute(
            text("""
                INSERT INTO simulation_reset (portfolio_id, reason, actor, occurred_at)
                VALUES (:portfolio, :reason, :actor, :at)
            """),
            {"portfolio": uuid.UUID(portfolio_id), "reason": reason, "actor": actor, "at": at},
        )

    def portfolios(self) -> Sequence[PortfolioRecord]:
        rows = self._connection.execute(
            text("SELECT id, name, source FROM portfolio WHERE kind = 'REAL' ORDER BY name")
        )
        return [PortfolioRecord(str(row.id), row.name, row.source) for row in rows]
