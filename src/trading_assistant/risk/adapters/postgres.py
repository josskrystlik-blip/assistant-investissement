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
                "SELECT version, status, limits::text, signature_id FROM risk_profile"
                " ORDER BY version DESC LIMIT 1"
            )
        ).one_or_none()
        if row is None:
            return None
        status = ProfileStatus(row.status)
        if row.signature_id is None:  # confirmation antérieure à la console : non signée
            status = ProfileStatus.PLACEHOLDER
        return RiskProfile(row.version, status, read_limits(row.limits))

    def add(
        self, status: ProfileStatus, limits: RiskLimits, at: datetime, signature_id: str | None
    ) -> RiskProfile:
        version = self._connection.execute(
            text("""
                INSERT INTO risk_profile (status, limits, recorded_at, signature_id)
                VALUES (:status, CAST(:limits AS jsonb), :at, CAST(:signature AS uuid))
                RETURNING version
            """),
            {
                "status": status.value,
                "limits": canonical_json(limits.as_json()),
                "at": at,
                "signature": signature_id,
            },
        ).scalar_one()
        return RiskProfile(version, status, limits)
