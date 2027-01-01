"""Plans et essais dans PostgreSQL, en ajout seul."""

import uuid
from datetime import datetime

from sqlalchemy import Connection, text

from trading_assistant.shared.canonical import canonical_json
from trading_assistant.strategy.adapters.plan_json import read_plan
from trading_assistant.strategy.domain.plan import Plan
from trading_assistant.strategy.ports import Run, StoredPlan


class PostgresStrategyStore:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def current_plan(self) -> StoredPlan | None:
        row = self._connection.execute(
            text(
                "SELECT id, document::text AS document, created_at FROM strategy_plan"
                " ORDER BY created_at DESC LIMIT 1"
            )
        ).one_or_none()
        return StoredPlan(str(row.id), row.created_at, read_plan(row.document)) if row else None

    def add_plan(self, plan: Plan, digest: str, at: datetime) -> StoredPlan:
        identifier = uuid.uuid4()
        self._connection.execute(
            text("INSERT INTO strategy_plan VALUES (:id, CAST(:document AS jsonb), :digest, :at)"),
            {
                "id": identifier,
                "document": canonical_json(plan.document),
                "digest": digest,
                "at": at,
            },
        )
        return StoredPlan(str(identifier), at, plan)

    def last_run(self) -> Run | None:
        row = self._connection.execute(
            text("""
                SELECT * FROM strategy_run
                 WHERE plan_id = (SELECT id FROM strategy_plan ORDER BY created_at DESC LIMIT 1)
                 ORDER BY created_at DESC LIMIT 1
            """)
        ).one_or_none()
        if row is None:
            return None
        return Run(
            str(row.id),
            str(row.plan_id),
            row.engine,
            row.data_digest,
            row.report,
            row.created_at,
        )

    def run_count(self) -> int:
        return int(self._connection.execute(text("SELECT count(*) FROM strategy_run")).scalar_one())

    def add_run(self, run: Run) -> None:
        self._connection.execute(
            text("""
                INSERT INTO strategy_run
                VALUES (:id, :plan, :engine, :data, CAST(:report AS jsonb), :at)
            """),
            {
                "id": run.id,
                "plan": run.plan_id,
                "engine": run.engine,
                "data": run.data_digest,
                "report": canonical_json(run.report),
                "at": run.created_at,
            },
        )
