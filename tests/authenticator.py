"""Clé d'accès logicielle, pour les tests seulement. Elle peut aussi tricher, sur demande."""

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime

import cbor2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import Connection

from tests.conftest import become
from trading_assistant.approval.adapters.postgres import PostgresApprovalStore
from trading_assistant.approval.application.service import ApprovalService
from trading_assistant.approval.domain.signing import Key, Purpose
from trading_assistant.entrypoints import wiring
from trading_assistant.risk.adapters.postgres import PostgresRiskProfileStore
from trading_assistant.shared.clock import FixedClock

PORT = 8765
ORIGIN = f"http://localhost:{PORT}"
NOW = datetime.fromisoformat("2026-04-01T12:00:00+00:00")
PRESENT, VERIFIED, ATTESTED = 0x01, 0x04, 0x40


def b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


@dataclass
class SoftKey:
    count: int = 0
    id: bytes = field(default_factory=lambda: secrets.token_bytes(32))
    private: ec.EllipticCurvePrivateKey = field(
        default_factory=lambda: ec.generate_private_key(ec.SECP256R1())
    )

    def _client(self, kind: str, options: str, origin: str, *, cross: bool = False) -> bytes:
        challenge = json.loads(options)["challenge"]
        return json.dumps(
            {"type": kind, "challenge": challenge, "origin": origin, "crossOrigin": cross}
        ).encode()

    def _data(self, rp_id: str, flags: int) -> bytes:
        return (
            hashlib.sha256(rp_id.encode()).digest() + bytes([flags]) + self.count.to_bytes(4, "big")
        )

    def create(self, options: str, *, origin: str = ORIGIN, flags: int = PRESENT | VERIFIED) -> str:
        numbers = self.private.public_key().public_numbers()
        x, y = (n.to_bytes(32, "big") for n in (numbers.x, numbers.y))
        public = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: x, -3: y})
        data = self._data("localhost", flags | ATTESTED)
        data += bytes(16) + len(self.id).to_bytes(2, "big") + self.id + public
        attestation = cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data})
        client = self._client("webauthn.create", options, origin)
        return self._answer(client, attestationObject=attestation)

    def sign(
        self,
        options: str,
        *,
        origin: str = ORIGIN,
        rp_id: str = "localhost",
        flags: int = PRESENT | VERIFIED,
        cross: bool = False,
    ) -> str:
        self.count += 1
        client = self._client("webauthn.get", options, origin, cross=cross)
        data = self._data(rp_id, flags)
        signature = self.private.sign(
            data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256())
        )
        return self._answer(client, authenticatorData=data, signature=signature)

    def _answer(self, client: bytes, **parts: bytes) -> str:
        response = {"clientDataJSON": b64(client)} | {k: b64(v) for k, v in parts.items()}
        return json.dumps(
            {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "response": response}
        )


class SignedUser:
    """L'utilisateur devant sa console, avec les droits exacts de celle-ci."""

    def __init__(
        self, connection: Connection, key: SoftKey | None = None, now: datetime = NOW
    ) -> None:
        self.connection = connection
        self.clock = FixedClock(now)
        self.key = key or SoftKey()
        self.approvals: ApprovalService = wiring.approvals(connection, self.clock, "test", PORT)
        become(connection, "ta_approve")
        if key is None:
            self.enrol()

    def invite(self) -> str:
        become(self.connection, "ta_admin")
        code = wiring.key_administration(self.connection, self.clock, "test").invite()
        become(self.connection, "ta_approve")
        return code

    def enrol(self) -> Key:
        code = self.invite()
        challenge, options = self.approvals.start_registration(code)
        return self.approvals.finish_registration(code, challenge, "clé", self.key.create(options))

    def start(self, purpose: Purpose, target: str = "") -> tuple[str, str]:
        seen = "" if purpose is Purpose.LOGIN else self.approvals.fingerprint(purpose, target)
        return self.approvals.start_signature(purpose, target, seen)

    def approve(self, proposal_id: str) -> None:
        challenge, options = self.start(Purpose.APPROVE, proposal_id)
        self.approvals.approve(challenge, self.key.sign(options))

    def confirm_profile(self) -> None:
        profile = PostgresRiskProfileStore(self.connection).current()
        assert profile is not None
        challenge, options = self.start(Purpose.CONFIRM_PROFILE, str(profile.version))
        self.approvals.confirm_profile(challenge, self.key.sign(options))

    def resume(self) -> None:
        state = PostgresApprovalStore(self.connection).halt_state()
        assert state is not None
        challenge, options = self.start(Purpose.RESUME, str(state.id))
        self.approvals.resume(challenge, self.key.sign(options))
