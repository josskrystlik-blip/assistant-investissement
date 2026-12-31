"""Interface du module de risque avec son stockage."""

from datetime import datetime
from typing import Protocol

from trading_assistant.risk.domain.profile import ProfileStatus, RiskLimits, RiskProfile


class RiskProfileStore(Protocol):
    """Stockage dans la transaction de l'appelant."""

    def current(self) -> RiskProfile | None:
        """Dernière version enregistrée."""
        ...

    def add(
        self, status: ProfileStatus, limits: RiskLimits, at: datetime, signature_id: str | None
    ) -> RiskProfile: ...
