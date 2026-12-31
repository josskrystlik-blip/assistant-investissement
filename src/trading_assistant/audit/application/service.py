"""Cas d'usage du journal d'audit."""

from collections.abc import Generator
from contextlib import closing
from typing import Protocol

from trading_assistant.audit.domain.chain import AuditEntry, ChainHead, next_entry, verify_chain
from trading_assistant.shared.canonical import JsonValue
from trading_assistant.shared.clock import Clock


class AuditStore(Protocol):
    def lock_head(self) -> ChainHead:
        """Rend la tête et empêche tout autre ajout jusqu'à la fin de la transaction."""
        ...

    def insert(self, entry: AuditEntry) -> None: ...

    def entries(self) -> Generator[AuditEntry]: ...


class AuditLog:
    def __init__(self, store: AuditStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    def record(self, actor: str, action: str, payload: JsonValue) -> ChainHead:
        """Ajoute une entrée dans la transaction de l'appelant."""
        entry = next_entry(self._store.lock_head(), self._clock.now(), actor, action, payload)
        self._store.insert(entry)
        return entry.head

    def verify(self, anchor: ChainHead | None = None) -> ChainHead:
        with closing(self._store.entries()) as entries:
            return verify_chain(entries, anchor)
