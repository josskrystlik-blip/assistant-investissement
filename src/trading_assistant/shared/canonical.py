"""JSON canonique (RFC 8785) pour les empreintes.

Les flottants sont refusés : un montant se transmet en texte décimal. Les entiers sont limités à
2^53 - 1, comme le demande la RFC.
"""

import hashlib
import json
from collections.abc import Mapping, Sequence

from trading_assistant.shared.errors import InvalidValueError

type JsonValue = bool | int | str | Sequence[JsonValue] | Mapping[str, JsonValue] | None

_MAX_INT = 2**53 - 1


def _text(value: str) -> str:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise InvalidValueError("texte Unicode invalide") from error
    if "\x00" in value:
        raise InvalidValueError("caractère nul interdit")
    return json.dumps(value, ensure_ascii=False)


def canonical_json(value: JsonValue) -> str:
    match value:
        case None:
            return "null"
        case bool():
            return "true" if value else "false"
        case int():
            if abs(value) > _MAX_INT:
                raise InvalidValueError("entier trop grand : utiliser du texte")
            return str(value)
        case str():
            return _text(value)
        case Mapping():
            if any(not isinstance(key, str) for key in value):
                raise InvalidValueError("les clés doivent être du texte")
            encoded = {key: _text(key) for key in value}
            keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
            return "{" + ",".join(f"{encoded[k]}:{canonical_json(value[k])}" for k in keys) + "}"
        case list() | tuple():
            return "[" + ",".join(canonical_json(item) for item in value) + "]"
        case _:
            raise InvalidValueError(f"type non admis : {type(value).__name__}")


def sha256_hex(value: JsonValue) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_bytes(content: bytes) -> str:
    """Empreinte d'un fichier reçu tel quel."""
    return hashlib.sha256(content).hexdigest()
