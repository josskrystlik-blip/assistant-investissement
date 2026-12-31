"""Profils de risque dans PostgreSQL, en ajout seul."""

from datetime import datetime

from sqlalchemy import Connection, text

from trading_assistant.risk.adapters.profile_json import read_limits
from trading_assistant.risk.domain.profile import ProfileStatus, RiskLimits, RiskProfile
from trading_assistant.shared.canonical import canonical_json


class PostgresRiskProfileStore:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def current(self) -> RiskProfile | None:
        row = self._connection.execute(
            text(
                "SELECT version, status, limits::text FROM risk_profile"
                " ORDER BY version DESC LIMIT 1"
            )
        ).one_or_none()
        if row is None:
            return None
        return RiskProfile(row.version, ProfileStatus(row.status), read_limits(row.limits))

    def add(self, status: ProfileStatus, limits: RiskLimits, at: datetime) -> RiskProfile:
        version = self._connection.execute(
            text("""
                INSERT INTO risk_profile (status, limits, recorded_at)
                VALUES (:status, CAST(:limits AS jsonb), :at) RETURNING version
            """),
            {"status": status.value, "limits": canonical_json(limits.as_json()), "at": at},
        ).scalar_one()
        return RiskProfile(version, status, limits)
