"""Interfaces du module d'approbation."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from trading_assistant.approval.domain.signing import (
    Approval,
    Challenge,
    Enrolment,
    HaltEvent,
    Key,
    Signature,
)


@dataclass(frozen=True, slots=True)
class NewKey:
    credential_id: bytes
    public_key: bytes
    sign_count: int


class Authenticator(Protocol):
    """Vérifie les réponses d'une clé d'accès. Toute anomalie lève `ApprovalError`."""

    def creation_options(self, challenge: bytes, known: Sequence[Key]) -> str: ...
    def request_options(self, challenge: bytes, known: Sequence[Key]) -> str: ...
    def verify_creation(self, response: str, challenge: bytes) -> NewKey: ...
    def credential_id(self, response: str) -> bytes: ...
    def verify_signature(
        self, response: str, challenge: bytes, public_key: bytes, sign_count: int
    ) -> int:
        """Rend le nouveau compteur de la clé."""
        ...


class ApprovalStore(Protocol):
    """Stockage dans la transaction de l'appelant, en ajout seul."""

    def lock(self) -> None: ...
    def add_enrolment(self, enrolment: Enrolment) -> None: ...
    def enrolment(self, code_digest: str) -> Enrolment | None:
        """Invitation encore inutilisée."""
        ...

    def add_challenge(self, challenge: Challenge) -> None: ...
    def challenge(self, challenge_id: str) -> Challenge | None:
        """Défi encore inutilisé."""
        ...

    def add_key(
        self, key: Key, enrolment_id: str, challenge_id: str, authorised_by: str | None
    ) -> None: ...
    def all_keys(self) -> Sequence[Key]: ...
    def revoke_key(self, key_id: str, reason: str, at: datetime) -> None: ...
    def add_signature(self, signature: Signature) -> None: ...
    def signature_for(self, purpose: str, target: str) -> str | None:
        """Identifiant de la dernière signature donnée pour cet objet."""
        ...

    def signatures(self) -> Sequence[Signature]: ...
    def add_approval(self, approval: Approval) -> None: ...
    def approvals(self) -> Sequence[Approval]: ...
    def halt_state(self) -> HaltEvent | None:
        """Dernier arrêt ou dernière reprise."""
        ...

    def add_halt(
        self, *, halted: bool, reason: str, actor: str, at: datetime, signature_id: str | None
    ) -> None: ...
