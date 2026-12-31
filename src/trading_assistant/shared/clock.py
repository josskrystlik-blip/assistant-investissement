"""Horloge injectable. Le domaine ne lit jamais l'heure du système directement."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from trading_assistant.shared.errors import InvalidValueError


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


@dataclass(slots=True)
class FixedClock:
    """Horloge de test ou de rejeu."""

    instant: datetime

    def now(self) -> datetime:
        return as_utc(self.instant)


def as_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        raise InvalidValueError("horodatage sans fuseau")
    return value.astimezone(UTC)


def iso_utc(value: datetime) -> str:
    """Écriture unique d'un instant, à la microseconde."""
    return as_utc(value).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
