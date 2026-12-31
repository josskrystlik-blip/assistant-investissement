"""Ce qu'une clé d'accès signe : un but, un objet exact et un aléa à usage unique."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from trading_assistant.shared.canonical import JsonValue, sha256_hex

CHALLENGE_LIFETIME = timedelta(minutes=2)
ENROLMENT_LIFETIME = timedelta(minutes=10)


class Purpose(StrEnum):
    REGISTER = "REGISTER"  # créer une clé
    ADD_KEY = "ADD_KEY"  # autoriser une clé supplémentaire
    LOGIN = "LOGIN"
    APPROVE = "APPROVE"
    CONFIRM_PROFILE = "CONFIRM_PROFILE"
    RESUME = "RESUME"


@dataclass(frozen=True, slots=True)
class Challenge:
    id: str
    purpose: Purpose
    target: str  # identifiant de l'objet visé ; vide pour une connexion
    subject: Mapping[str, JsonValue]  # contenu exact de l'objet au moment de la demande
    nonce: str
    created_at: datetime
    expires_at: datetime

    @property
    def value(self) -> bytes:
        """Octets signés. Le moindre changement de l'objet en donne d'autres."""
        return bytes.fromhex(
            sha256_hex(
                {
                    "domain": "trading-assistant/signature/v1",
                    "purpose": self.purpose.value,
                    "target": self.target,
                    "subject": self.subject,
                    "nonce": self.nonce,
                }
            )
        )


@dataclass(frozen=True, slots=True)
class Enrolment:
    """Invitation à créer une clé, émise par une commande d'administration."""

    id: str
    code_digest: str
    created_at: datetime
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Key:
    id: str
    credential_id: bytes
    public_key: bytes
    label: str
    sign_count: int  # dernier compteur connu
    created_at: datetime
    revoked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class Signature:
    challenge: Challenge
    key_id: str
    response: str  # réponse complète de l'appareil, en JSON, pour pouvoir la revérifier
    sign_count: int
    signed_at: datetime


@dataclass(frozen=True, slots=True)
class Approval:
    proposal_id: str
    proposal_digest: str
    profile_version: int
    signature_id: str
    approved_at: datetime


@dataclass(frozen=True, slots=True)
class HaltEvent:
    id: int
    halted: bool
    reason: str
    actor: str
    occurred_at: datetime
