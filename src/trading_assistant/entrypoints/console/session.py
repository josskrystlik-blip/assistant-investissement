"""Sessions de la console, en mémoire : un redémarrage les ferme toutes."""

import hashlib
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta

from trading_assistant.shared.clock import Clock

IDLE = timedelta(minutes=15)
ABSOLUTE = timedelta(hours=1)


@dataclass(slots=True)
class _Session:
    key_id: str
    opened_at: datetime
    seen_at: datetime


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


class Sessions:
    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._open: dict[bytes, _Session] = {}

    def open(self, key_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = self._clock.now()
        with self._lock:
            self._open = {k: s for k, s in self._open.items() if self._is_alive(s, now)}
            self._open[_digest(token)] = _Session(key_id, now, now)
        return token

    def key_id(self, token: str) -> str | None:
        """Clé qui a ouvert la session, ou rien si elle est inconnue ou périmée."""
        now = self._clock.now()
        with self._lock:
            session = self._open.get(_digest(token))
            if session is None or not self._is_alive(session, now):
                self._open.pop(_digest(token), None)
                return None
            session.seen_at = now
            return session.key_id

    def close(self, token: str) -> None:
        with self._lock:
            self._open.pop(_digest(token), None)

    @staticmethod
    def _is_alive(session: _Session, now: datetime) -> bool:
        return now - session.seen_at < IDLE and now - session.opened_at < ABSOLUTE
