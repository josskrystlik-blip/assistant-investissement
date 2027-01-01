"""Cas d'usage de l'approbation. Chaque pouvoir passe par une signature neuve et précise.

Un défi naît d'un objet lu en base, et l'objet est relu à la réponse : s'il a changé entre-temps,
la signature ne correspond plus.
"""

import secrets
import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime

from trading_assistant.approval.domain.signing import (
    CHALLENGE_LIFETIME,
    ENROLMENT_LIFETIME,
    Approval,
    Challenge,
    Enrolment,
    HaltEvent,
    Key,
    Purpose,
    Signature,
)
from trading_assistant.approval.ports import ApprovalStore, Authenticator
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.decision.application.service import DecisionService
from trading_assistant.decision.domain.proposal import ProposalRecord
from trading_assistant.risk.application.service import RiskProfileService
from trading_assistant.risk.domain.profile import ProfileStatus
from trading_assistant.shared.canonical import JsonValue, sha256_hex
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import ApprovalError, HaltedError

_MAX_LABEL = 60


def _code_digest(code: str) -> str:
    return sha256_hex({"domain": "trading-assistant/enrolment/v1", "code": code})


class KeyAdministration:
    """Réservé au compte d'administration de la base, hors de la console et des agents."""

    def __init__(self, store: ApprovalStore, audit: AuditLog, clock: Clock, actor: str) -> None:
        self._store = store
        self._audit = audit
        self._clock = clock
        self._actor = actor

    def invite(self) -> str:
        """Rend un code à usage unique. Seule son empreinte est conservée."""
        code = secrets.token_urlsafe(24)
        now = self._clock.now()
        enrolment = Enrolment(str(uuid.uuid4()), _code_digest(code), now, now + ENROLMENT_LIFETIME)
        self._store.add_enrolment(enrolment)
        self._audit.record(self._actor, "PASSKEY_INVITED", {"enrolment": enrolment.id})
        return code

    def revoke(self, key_id: str, reason: str) -> None:
        self._store.lock()
        key = next((key for key in self._store.all_keys() if key.id == key_id), None)
        if key is None or key.revoked_at is not None:
            raise ApprovalError("clé inconnue ou déjà révoquée")
        if not reason.strip():
            raise ApprovalError("une raison est requise")
        self._store.revoke_key(key_id, reason, self._clock.now())
        self._audit.record(self._actor, "PASSKEY_REVOKED", {"key": key_id})


class ApprovalService:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        store: ApprovalStore,
        authenticator: Authenticator,
        decisions: DecisionService,
        profiles: RiskProfileService,
        audit: AuditLog,
        clock: Clock,
        actor: str,
    ) -> None:
        self._store = store
        self._authenticator = authenticator
        self._decisions = decisions
        self._profiles = profiles
        self._audit = audit
        self._clock = clock
        self._actor = actor

    # Clés

    def active_keys(self) -> Sequence[Key]:
        return [key for key in self._store.all_keys() if key.revoked_at is None]

    def _open_enrolment(self, code: str) -> Enrolment:
        found = self._store.enrolment(_code_digest(code))
        if found is None or found.expires_at <= self._clock.now():
            raise ApprovalError("code d'invitation inconnu, utilisé ou périmé")
        return found

    def start_registration(self, code: str) -> tuple[str, str]:
        """Rend l'identifiant du défi et les options à donner au navigateur."""
        enrolment = self._open_enrolment(code)
        keys = self.active_keys()
        if keys and self._store.signature_for(Purpose.ADD_KEY, enrolment.id) is None:
            raise ApprovalError("une clé existante doit d'abord autoriser cet ajout")
        challenge = self._new_challenge(Purpose.REGISTER, enrolment.id)
        return challenge.id, self._authenticator.creation_options(challenge.value, keys)

    def finish_registration(self, code: str, challenge_id: str, label: str, response: str) -> Key:
        self._store.lock()
        enrolment = self._open_enrolment(code)
        challenge = self._open_challenge(challenge_id, Purpose.REGISTER, enrolment.id)
        if not label.strip() or len(label) > _MAX_LABEL or not label.isprintable():
            raise ApprovalError("nom de clé invalide")
        authorised_by = None
        if self.active_keys():
            authorised_by = self._store.signature_for(Purpose.ADD_KEY, enrolment.id)
            if authorised_by is None:
                raise ApprovalError("une clé existante doit d'abord autoriser cet ajout")
        found = self._authenticator.verify_creation(response, challenge.value)
        if any(key.credential_id == found.credential_id for key in self._store.all_keys()):
            raise ApprovalError("clé déjà enregistrée")
        now = self._clock.now()
        key = Key(
            str(uuid.uuid4()), found.credential_id, found.public_key, label, found.sign_count, now
        )
        self._store.add_key(key, enrolment.id, challenge.id, authorised_by)
        self._audit.record(self._actor, "PASSKEY_ENROLLED", {"key": key.id, "label": label})
        return key

    # Signatures

    def fingerprint(self, purpose: Purpose, target: str) -> str:
        """Résume ce que la page affiche. Le navigateur le renvoie avant toute signature."""
        return sha256_hex(self._subject(purpose, target))

    def start_signature(self, purpose: Purpose, target: str, seen: str = "") -> tuple[str, str]:
        """Rend l'identifiant du défi et les options de signature.

        `seen` est l'empreinte affichée : on ne signe pas une version que l'on n'a pas lue.
        """
        keys = self.active_keys()
        if not keys:
            raise ApprovalError("aucune clé enregistrée")
        if purpose is Purpose.ADD_KEY:
            target = self._open_enrolment(target).id
        elif purpose is not Purpose.LOGIN and seen != self.fingerprint(purpose, target):
            raise ApprovalError("le contenu a changé depuis son affichage")
        if purpose is Purpose.APPROVE:
            self._require_running()
            verdict = self._decisions.review(target).verdict
            if not verdict.accepted:
                rules = ", ".join(result.rule for result in verdict.failures)
                raise ApprovalError(f"les règles de risque refusent maintenant : {rules}")
        challenge = self._new_challenge(purpose, target)
        return challenge.id, self._authenticator.request_options(challenge.value, keys)

    def login(self, challenge_id: str, response: str) -> str:
        """Rend l'identifiant de la clé, pour fermer la session si elle est révoquée."""
        key = self._sign(challenge_id, Purpose.LOGIN, response)[1]
        self._audit.record(self._actor, "CONSOLE_LOGIN", {"key": key.id})
        return key.id

    def authorise_key(self, challenge_id: str, response: str) -> None:
        self._sign(challenge_id, Purpose.ADD_KEY, response)

    def approve(self, challenge_id: str, response: str) -> ProposalRecord:
        """Vérifie la signature, puis revérifie délai et risque avant d'approuver."""
        challenge = self._sign(challenge_id, Purpose.APPROVE, response)[0]
        self._require_running()
        review = self._decisions.review(challenge.target)
        if not review.verdict.accepted:
            rules = ", ".join(result.rule for result in review.verdict.failures)
            raise ApprovalError(f"les règles de risque refusent maintenant : {rules}")
        self._decisions.record_review(review)
        proposal = review.record.proposal
        self._store.add_approval(
            Approval(
                proposal.id,
                proposal.digest,
                review.profile.version,
                challenge_id,
                self._clock.now(),
            )
        )
        self._audit.record(
            self._actor,
            "PROPOSAL_APPROVED",
            {"proposal": proposal.id, "digest": proposal.digest, "signature": challenge_id},
        )
        return self._decisions.mark_approved(review.record)

    def confirm_profile(self, challenge_id: str, response: str) -> int:
        self._sign(challenge_id, Purpose.CONFIRM_PROFILE, response)
        limits = self._profiles.current().limits
        return self._profiles.confirm(limits, challenge_id).version

    # Arrêt d'urgence

    def halt_state(self) -> HaltEvent | None:
        found = self._store.halt_state()
        return found if found is not None and found.halted else None

    def _require_running(self) -> None:
        if self.halt_state() is not None:
            raise HaltedError("arrêt d'urgence actif")

    def halt(self, reason: str) -> int:
        """Bloque tout et annule les propositions ouvertes. Aucune signature : arrêter est sûr."""
        if not reason.strip():
            raise ApprovalError("une raison est requise")
        self._store.lock()
        cancelled = self._decisions.cancel_all("arrêt d'urgence")
        if self.halt_state() is None:
            self._store.add_halt(
                halted=True,
                reason=reason,
                actor=self._actor,
                at=self._clock.now(),
                signature_id=None,
            )
            self._audit.record(self._actor, "TRADING_HALTED", {"cancelled": len(cancelled)})
        return len(cancelled)

    def resume(self, challenge_id: str, response: str) -> None:
        self._sign(challenge_id, Purpose.RESUME, response)
        self._store.add_halt(
            halted=False,
            reason="reprise signée",
            actor=self._actor,
            at=self._clock.now(),
            signature_id=challenge_id,
        )
        self._audit.record(self._actor, "TRADING_RESUMED", {"signature": challenge_id})

    # Revérification

    def verify_all(self) -> int:
        """Revérifie chaque signature conservée et l'objet de chaque approbation."""
        signatures = {item.challenge.id: item for item in self._store.signatures()}
        for signature in signatures.values():
            self._check_signature(signature)
        for approval in self._store.approvals():
            self._check_subject(approval, signatures[approval.signature_id])
        return len(signatures)

    def verify(self, proposal_id: str) -> None:
        """Revérifie l'approbation d'une proposition, juste avant de s'en servir."""
        approval = next(
            (item for item in self._store.approvals() if item.proposal_id == proposal_id), None
        )
        if approval is None:
            raise ApprovalError("proposition sans approbation signée")
        signature = next(
            item for item in self._store.signatures() if item.challenge.id == approval.signature_id
        )
        self._check_signature(signature)
        self._check_subject(approval, signature)

    def _check_signature(self, signature: Signature) -> None:
        key = next(key for key in self._store.all_keys() if key.id == signature.key_id)
        self._authenticator.verify_signature(
            signature.response, signature.challenge.value, key.public_key, 0
        )

    def _check_subject(self, approval: Approval, signature: Signature) -> None:
        record = self._decisions.get(approval.proposal_id)
        expected = _approval_subject(record, approval.profile_version)
        signed = signature.challenge
        if (signed.purpose, signed.target, dict(signed.subject)) != (
            Purpose.APPROVE,
            approval.proposal_id,
            expected,
        ):
            raise ApprovalError(f"approbation {approval.proposal_id} sans signature valable")

    # Défis

    def _subject(self, purpose: Purpose, target: str) -> Mapping[str, JsonValue]:
        """Relit l'objet visé. Son contenu exact entre dans les octets signés."""
        match purpose:
            case Purpose.APPROVE:
                record = self._decisions.get(target)
                return _approval_subject(record, self._profiles.current().version)
            case Purpose.CONFIRM_PROFILE:
                profile = self._profiles.current()
                if str(profile.version) != target:
                    raise ApprovalError("le profil de risque a changé")
                if profile.status is ProfileStatus.CONFIRMED:
                    raise ApprovalError("profil déjà confirmé")
                if profile.limits.missing:
                    raise ApprovalError("à régler avant : " + ", ".join(profile.limits.missing))
                return {"version": profile.version, "limits": profile.limits.as_json()}
            case Purpose.RESUME:
                halt = self.halt_state()
                if halt is None or str(halt.id) != target:
                    raise ApprovalError("aucun arrêt d'urgence à lever")
                return {"halt": halt.id}
            case _:  # connexion ou clé : le but et la cible, déjà signés, disent tout
                return {}

    def _new_challenge(self, purpose: Purpose, target: str) -> Challenge:
        now: datetime = self._clock.now()
        challenge = Challenge(
            id=str(uuid.uuid4()),
            purpose=purpose,
            target=target,
            subject=self._subject(purpose, target),
            nonce=secrets.token_hex(32),
            created_at=now,
            expires_at=now + CHALLENGE_LIFETIME,
        )
        self._store.add_challenge(challenge)
        return challenge

    def _open_challenge(
        self, challenge_id: str, purpose: Purpose, target: str | None = None
    ) -> Challenge:
        found = self._store.challenge(challenge_id)
        if found is None or found.purpose is not purpose or target not in {None, found.target}:
            raise ApprovalError("défi inconnu ou déjà utilisé")
        if found.expires_at <= self._clock.now():
            raise ApprovalError("défi périmé : recommencer")
        return found

    def _sign(self, challenge_id: str, purpose: Purpose, response: str) -> tuple[Challenge, Key]:
        self._store.lock()
        challenge = self._open_challenge(challenge_id, purpose)
        if self.fingerprint(purpose, challenge.target) != sha256_hex(challenge.subject):
            raise ApprovalError("le contenu a changé depuis son affichage")
        wanted = self._authenticator.credential_id(response)
        key = next((key for key in self.active_keys() if key.credential_id == wanted), None)
        if key is None:
            raise ApprovalError("clé inconnue ou révoquée")
        count = self._authenticator.verify_signature(
            response, challenge.value, key.public_key, key.sign_count
        )
        self._store.add_signature(Signature(challenge, key.id, response, count, self._clock.now()))
        return challenge, key


def _approval_subject(record: ProposalRecord, profile_version: int) -> dict[str, JsonValue]:
    return {"proposal": record.proposal.digest, "profile_version": profile_version}
