"""Enregistrement du profil de risque. Une version ne se modifie pas : on en ajoute une."""

from trading_assistant.audit.application.service import AuditLog
from trading_assistant.risk.domain.profile import ProfileStatus, RiskLimits, RiskProfile
from trading_assistant.risk.ports import RiskProfileStore
from trading_assistant.shared.canonical import sha256_hex
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import RiskProfileError


class RiskProfileService:
    def __init__(self, store: RiskProfileStore, audit: AuditLog, clock: Clock, actor: str) -> None:
        self._store = store
        self._audit = audit
        self._clock = clock
        self._actor = actor

    def current(self) -> RiskProfile:
        profile = self._store.current()
        if profile is None:
            raise RiskProfileError("aucun profil de risque enregistré")
        return profile

    def record(self, limits: RiskLimits, *, confirmed: bool) -> RiskProfile:
        if confirmed and limits.missing:
            raise RiskProfileError("à régler avant de confirmer : " + ", ".join(limits.missing))
        status = ProfileStatus.CONFIRMED if confirmed else ProfileStatus.PLACEHOLDER
        profile = self._store.add(status, limits, self._clock.now())
        self._audit.record(
            self._actor,
            "RISK_PROFILE_RECORDED",
            {
                "version": profile.version,
                "status": status.value,
                "digest": sha256_hex(limits.as_json()),
            },
        )
        return profile
