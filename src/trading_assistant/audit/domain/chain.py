"""Journal chaîné : chaque entrée contient l'empreinte de la précédente."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from trading_assistant.shared.canonical import JsonValue, sha256_hex
from trading_assistant.shared.clock import iso_utc
from trading_assistant.shared.errors import AuditIntegrityError, InvalidValueError

GENESIS_HASH = "0" * 64


@dataclass(frozen=True, slots=True)
class ChainHead:
    """Dernière position connue. À conserver aussi hors du serveur."""

    sequence: int
    entry_hash: str


GENESIS = ChainHead(0, GENESIS_HASH)


@dataclass(frozen=True, slots=True)
class AuditEntry:
    sequence: int
    occurred_at: datetime
    actor: str
    action: str
    payload: JsonValue
    previous_hash: str
    entry_hash: str

    @property
    def head(self) -> ChainHead:
        return ChainHead(self.sequence, self.entry_hash)


def _digest(  # noqa: PLR0913, PLR0917
    sequence: int,
    occurred_at: datetime,
    actor: str,
    action: str,
    payload: JsonValue,
    previous_hash: str,
) -> str:
    return sha256_hex(
        {
            "domain": "trading-assistant/audit/v1",
            "sequence": sequence,
            "occurred_at": iso_utc(occurred_at),
            "actor": actor,
            "action": action,
            "payload": payload,
            "previous_hash": previous_hash,
        }
    )


def next_entry(
    head: ChainHead, occurred_at: datetime, actor: str, action: str, payload: JsonValue
) -> AuditEntry:
    if not actor or not action:
        raise InvalidValueError("acteur et action obligatoires")
    sequence = head.sequence + 1
    digest = _digest(sequence, occurred_at, actor, action, payload, head.entry_hash)
    return AuditEntry(sequence, occurred_at, actor, action, payload, head.entry_hash, digest)


def verify_chain(entries: Iterable[AuditEntry], anchor: ChainHead | None = None) -> ChainHead:
    """Relit toute la chaîne et rend sa tête.

    Sans repère externe (`anchor`), une chaîne entièrement réécrite ou tronquée à la fin reste
    cohérente : seul le repère permet de le détecter.
    """
    head = GENESIS
    anchor_seen = anchor is None or anchor == GENESIS
    for entry in entries:
        if entry.sequence != head.sequence + 1 or entry.previous_hash != head.entry_hash:
            raise AuditIntegrityError(f"rupture de chaîne à la position {head.sequence + 1}")
        expected = _digest(
            entry.sequence,
            entry.occurred_at,
            entry.actor,
            entry.action,
            entry.payload,
            entry.previous_hash,
        )
        if entry.entry_hash != expected:
            raise AuditIntegrityError(f"entrée {entry.sequence} altérée")
        head = entry.head
        anchor_seen = anchor_seen or head == anchor
    if not anchor_seen:
        raise AuditIntegrityError("le repère externe ne figure pas dans la chaîne")
    return head
