"""Clés, défis, signatures et approbations dans PostgreSQL, en ajout seul."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Row, text

from trading_assistant.approval.domain.signing import (
    Approval,
    Challenge,
    Enrolment,
    HaltEvent,
    Key,
    Purpose,
    Signature,
)
from trading_assistant.shared.canonical import canonical_json
from trading_assistant.shared.errors import ApprovalError

_LOCK_KEY = 7_201_005  # verrou consultatif réservé aux signatures


def _identifier(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError:
        raise ApprovalError("identifiant invalide") from None


def _to_challenge(row: Row[Any]) -> Challenge:
    return Challenge(
        id=str(row.id),
        purpose=Purpose(row.purpose),
        target=row.target,
        subject=row.subject,
        nonce=row.nonce,
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


class PostgresApprovalStore:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def lock(self) -> None:
        self._connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})

    def add_enrolment(self, enrolment: Enrolment) -> None:
        self._connection.execute(
            text("INSERT INTO enrolment VALUES (:id, :digest, :created, :expires)"),
            {
                "id": _identifier(enrolment.id),
                "digest": enrolment.code_digest,
                "created": enrolment.created_at,
                "expires": enrolment.expires_at,
            },
        )

    def enrolment(self, code_digest: str) -> Enrolment | None:
        row = self._connection.execute(
            text("""
                SELECT e.* FROM enrolment e WHERE e.code_digest = :digest
                   AND NOT EXISTS (SELECT 1 FROM credential k WHERE k.enrolment_id = e.id)
            """),
            {"digest": code_digest},
        ).one_or_none()
        if row is None:
            return None
        return Enrolment(str(row.id), row.code_digest, row.created_at, row.expires_at)

    def add_challenge(self, challenge: Challenge) -> None:
        self._connection.execute(
            text("""
                INSERT INTO challenge
                VALUES (:id, :purpose, :target, CAST(:subject AS jsonb), :nonce, :created, :expires)
            """),
            {
                "id": _identifier(challenge.id),
                "purpose": challenge.purpose.value,
                "target": challenge.target,
                "subject": canonical_json(challenge.subject),
                "nonce": challenge.nonce,
                "created": challenge.created_at,
                "expires": challenge.expires_at,
            },
        )

    def challenge(self, challenge_id: str) -> Challenge | None:
        row = self._connection.execute(
            text("""
                SELECT c.* FROM challenge c WHERE c.id = :id
                   AND NOT EXISTS (SELECT 1 FROM signature s WHERE s.challenge_id = c.id)
                   AND NOT EXISTS (SELECT 1 FROM credential k WHERE k.challenge_id = c.id)
            """),
            {"id": _identifier(challenge_id)},
        ).one_or_none()
        return None if row is None else _to_challenge(row)

    def add_key(
        self, key: Key, enrolment_id: str, challenge_id: str, authorised_by: str | None
    ) -> None:
        self._connection.execute(
            text("""
                INSERT INTO credential VALUES (:id, :credential, :public_key, :label, :count,
                    :created, :enrolment, :challenge, CAST(:authorised_by AS uuid))
            """),
            {
                "id": _identifier(key.id),
                "credential": key.credential_id,
                "public_key": key.public_key,
                "label": key.label,
                "count": key.sign_count,
                "created": key.created_at,
                "enrolment": _identifier(enrolment_id),
                "challenge": _identifier(challenge_id),
                "authorised_by": authorised_by,
            },
        )

    def all_keys(self) -> Sequence[Key]:
        rows = self._connection.execute(
            text("""
                SELECT k.id, k.credential_id, k.public_key, k.label, k.created_at, r.revoked_at,
                       greatest(k.sign_count, (SELECT max(s.sign_count) FROM signature s
                                                WHERE s.key_id = k.id)) AS last_count
                  FROM credential k LEFT JOIN credential_revocation r ON r.key_id = k.id
                 ORDER BY k.created_at, k.id
            """)
        )
        return [
            Key(
                id=str(row.id),
                credential_id=bytes(row.credential_id),
                public_key=bytes(row.public_key),
                label=row.label,
                sign_count=row.last_count,
                created_at=row.created_at,
                revoked_at=row.revoked_at,
            )
            for row in rows
        ]

    def revoke_key(self, key_id: str, reason: str, at: datetime) -> None:
        self._connection.execute(
            text("INSERT INTO credential_revocation VALUES (:id, :reason, :at)"),
            {"id": _identifier(key_id), "reason": reason, "at": at},
        )

    def add_signature(self, signature: Signature) -> None:
        self._connection.execute(
            text("INSERT INTO signature VALUES (:challenge, :key, :response, :count, :at)"),
            {
                "challenge": _identifier(signature.challenge.id),
                "key": _identifier(signature.key_id),
                "response": signature.response,
                "count": signature.sign_count,
                "at": signature.signed_at,
            },
        )

    def signature_for(self, purpose: str, target: str) -> str | None:
        found = self._connection.scalar(
            text("""
                SELECT s.challenge_id FROM signature s JOIN challenge c ON c.id = s.challenge_id
                 WHERE c.purpose = :purpose AND c.target = :target
                 ORDER BY s.signed_at DESC LIMIT 1
            """),
            {"purpose": purpose, "target": target},
        )
        return None if found is None else str(found)

    def signatures(self) -> Sequence[Signature]:
        rows = self._connection.execute(
            text("""
                SELECT c.*, s.key_id, s.response, s.sign_count, s.signed_at
                  FROM signature s JOIN challenge c ON c.id = s.challenge_id
                 ORDER BY s.signed_at, c.id
            """)
        )
        return [
            Signature(
                _to_challenge(row), str(row.key_id), row.response, row.sign_count, row.signed_at
            )
            for row in rows
        ]

    def add_approval(self, approval: Approval) -> None:
        self._connection.execute(
            text("INSERT INTO approval VALUES (:proposal, :digest, :profile, :signature, :at)"),
            {
                "proposal": _identifier(approval.proposal_id),
                "digest": approval.proposal_digest,
                "profile": approval.profile_version,
                "signature": _identifier(approval.signature_id),
                "at": approval.approved_at,
            },
        )

    def approvals(self) -> Sequence[Approval]:
        rows = self._connection.execute(text("SELECT * FROM approval ORDER BY approved_at"))
        return [
            Approval(
                str(row.proposal_id),
                row.proposal_digest,
                row.profile_version,
                str(row.signature_id),
                row.approved_at,
            )
            for row in rows
        ]

    def halt_state(self) -> HaltEvent | None:
        row = self._connection.execute(
            text("SELECT * FROM halt_event ORDER BY id DESC LIMIT 1")
        ).one_or_none()
        if row is None:
            return None
        return HaltEvent(row.id, row.halted, row.reason, row.actor, row.occurred_at)

    def add_halt(
        self, *, halted: bool, reason: str, actor: str, at: datetime, signature_id: str | None
    ) -> None:
        self._connection.execute(
            text("""
                INSERT INTO halt_event (halted, reason, actor, occurred_at, signature_id)
                VALUES (:halted, :reason, :actor, :at, CAST(:signature AS uuid))
            """),
            {
                "halted": halted,
                "reason": reason,
                "actor": actor,
                "at": at,
                "signature": signature_id,
            },
        )
