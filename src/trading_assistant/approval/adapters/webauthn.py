"""Vérification WebAuthn. L'utilisateur doit toujours être vérifié par son appareil."""

import json
from collections.abc import Sequence

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from trading_assistant.approval.domain.signing import Key
from trading_assistant.approval.ports import NewKey
from trading_assistant.shared.errors import ApprovalError

_NAME = "Assistant d'investissement"
_MAX_RESPONSE = 32_768


def _descriptors(keys: Sequence[Key]) -> list[PublicKeyCredentialDescriptor]:
    return [PublicKeyCredentialDescriptor(id=key.credential_id) for key in keys]


def _client_data(response: str) -> dict[str, object]:
    """Contrôle la forme avant tout : la bibliothèque n'a pas à traiter n'importe quoi."""
    if len(response) > _MAX_RESPONSE:
        raise ApprovalError("réponse de la clé trop longue")
    try:
        encoded = json.loads(response)["response"]["clientDataJSON"]
        found = json.loads(base64url_to_bytes(encoded))
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ApprovalError("réponse de la clé illisible") from None
    if not isinstance(found, dict) or found.get("crossOrigin"):
        raise ApprovalError("réponse de la clé refusée")
    return found


class WebAuthnAuthenticator:
    def __init__(self, origin: str, rp_id: str) -> None:
        self._origin = origin
        self._rp_id = rp_id

    def creation_options(self, challenge: bytes, known: Sequence[Key]) -> str:
        return options_to_json(
            generate_registration_options(
                rp_id=self._rp_id,
                rp_name=_NAME,
                user_name="utilisateur",
                user_id=b"utilisateur-unique",
                challenge=challenge,
                exclude_credentials=_descriptors(known),
                authenticator_selection=AuthenticatorSelectionCriteria(
                    resident_key=ResidentKeyRequirement.PREFERRED,
                    user_verification=UserVerificationRequirement.REQUIRED,
                ),
            )
        )

    def request_options(self, challenge: bytes, known: Sequence[Key]) -> str:
        return options_to_json(
            generate_authentication_options(
                rp_id=self._rp_id,
                challenge=challenge,
                allow_credentials=_descriptors(known),
                user_verification=UserVerificationRequirement.REQUIRED,
            )
        )

    def verify_creation(self, response: str, challenge: bytes) -> NewKey:
        _client_data(response)
        try:
            found = verify_registration_response(
                credential=response,
                expected_challenge=challenge,
                expected_rp_id=self._rp_id,
                expected_origin=self._origin,
                require_user_verification=True,
            )
        except (WebAuthnException, ValueError, KeyError, TypeError):
            raise ApprovalError("création de clé refusée") from None
        return NewKey(found.credential_id, found.credential_public_key, found.sign_count)

    def credential_id(self, response: str) -> bytes:
        _client_data(response)
        try:
            return base64url_to_bytes(json.loads(response)["id"])
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ApprovalError("réponse de la clé illisible") from None

    def verify_signature(
        self, response: str, challenge: bytes, public_key: bytes, sign_count: int
    ) -> int:
        _client_data(response)
        try:
            found = verify_authentication_response(
                credential=response,
                expected_challenge=challenge,
                expected_rp_id=self._rp_id,
                expected_origin=self._origin,
                credential_public_key=public_key,
                credential_current_sign_count=sign_count,
                require_user_verification=True,
            )
        except (WebAuthnException, ValueError, KeyError, TypeError):
            raise ApprovalError("signature refusée") from None
        return found.new_sign_count
