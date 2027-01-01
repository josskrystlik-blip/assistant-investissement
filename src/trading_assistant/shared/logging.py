"""Journaux JSON avec masquage des données sensibles, y compris imbriquées."""

import re
import sys
import uuid
from collections.abc import Mapping, MutableMapping
from contextlib import AbstractContextManager
from typing import TextIO

import structlog

MASK = "[MASQUÉ]"
_SENSITIVE_KEY = re.compile(
    r"(^|_)(pin|iban|password|passwd|pwd|secret|token|cookie|authorization|phone|api_?key)(_|$)",
    re.IGNORECASE,
)
_IBAN = re.compile(r"\b[A-Z]{2}[0-9]{2}(?: ?[A-Z0-9]){11,30}\b")
_URL_TOKEN = re.compile(r"((?:api_)?(?:token|key)=)[^&\s'\"]+", re.IGNORECASE)
_URL_PASSWORD = re.compile(r"(://[^:/@\s]*:)[^@\s]+(@)")


def _redact(value: object) -> object:
    match value:
        case str():
            masked = _URL_PASSWORD.sub(rf"\1{MASK}\2", _IBAN.sub(MASK, value))
            return _URL_TOKEN.sub(rf"\1{MASK}", masked)
        case Mapping():
            return {
                key: MASK if _SENSITIVE_KEY.search(str(key)) else _redact(item)
                for key, item in value.items()
            }
        case list() | tuple() | set() | frozenset():
            return [_redact(item) for item in value]
        case None | bool() | int() | float():
            return value
        case _:
            return _redact(str(value))


def redact(
    _logger: object, _method: str, event: MutableMapping[str, object]
) -> MutableMapping[str, object]:
    for key, value in list(event.items()):
        event[key] = MASK if _SENSITIVE_KEY.search(key) else _redact(value)
    return event


def correlated() -> AbstractContextManager[None]:
    """Relie par un même identifiant toutes les lignes d'une commande ou d'une demande."""
    return structlog.contextvars.bound_contextvars(correlation_id=uuid.uuid4().hex)


def configure_logging(stream: TextIO | None = None) -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            redact,  # après la mise en texte des exceptions, pour les masquer aussi
            structlog.processors.JSONRenderer(ensure_ascii=False),
        ],
        logger_factory=structlog.PrintLoggerFactory(stream or sys.stderr),
        cache_logger_on_first_use=False,
    )
