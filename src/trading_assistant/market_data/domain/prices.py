"""Cours quotidiens tels que négociés, en euros. Aucune valeur manquante n'est estimée."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from trading_assistant.shared.canonical import JsonValue
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import InvalidValueError

# Seule devise admise : on choisit une cotation en euros plutôt que d'ajouter un risque de change.
CURRENCY = "EUR"

# Réglages techniques de qualité des données, sans rapport avec le profil de risque.
MAX_AGE_SECURITY = timedelta(days=5)  # couvre un week-end prolongé
MAX_AGE_CRYPTO = timedelta(days=2)
_UNUSUAL_MOVE = Decimal("0.5")
_RECENT_BARS = 10


@dataclass(frozen=True, slots=True)
class PriceBar:
    """Séance terminée. `split` vaut 10 pour une division par dix effective ce jour-là.

    `dividend` est versé par titre détenu la veille, avant impôt ; `None` s'il est inconnu.
    """

    day: date
    close: Decimal
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    volume: int | None = None
    split: Decimal = Decimal(1)
    dividend: Decimal | None = None

    def __post_init__(self) -> None:
        numbers = [self.close, self.split, *filter(None, (self.open, self.high, self.low))]
        if any(not number.is_finite() or number <= 0 for number in numbers):
            raise InvalidValueError("cours ou division non positif")
        if self.volume is not None and self.volume < 0:
            raise InvalidValueError("volume négatif")
        if self.dividend is not None and not (self.dividend.is_finite() and self.dividend >= 0):
            raise InvalidValueError("dividende négatif")

    @property
    def is_coherent(self) -> bool:
        """Faux si la clôture sort des bornes du jour."""
        return (self.low is None or self.low <= self.close) and (
            self.high is None or self.close <= self.high
        )

    def as_json(self) -> JsonValue:
        def text(number: Decimal | None) -> str | None:
            return None if number is None else format(number.normalize(), "f")

        return {
            "day": self.day.isoformat(),
            "open": text(self.open),
            "high": text(self.high),
            "low": text(self.low),
            "close": text(self.close),
            "volume": None if self.volume is None else str(self.volume),
            "split": text(self.split),
            "dividend": text(self.dividend),
        }


@dataclass(frozen=True, slots=True)
class Listing:
    """Cotation confirmée par l'utilisateur pour un instrument."""

    symbol: str  # ISIN ou sigle
    is_crypto: bool
    provider: str
    provider_symbol: str


@dataclass(frozen=True, slots=True)
class PriceSeries:
    listing: Listing
    bars: tuple[PriceBar, ...]  # par date croissante, une par jour
    fetched_at: datetime | None

    @property
    def last_day(self) -> date | None:
        return self.bars[-1].day if self.bars else None

    def state(self, today: date) -> DataState:
        if not self.bars:
            return DataState.MISSING
        limit = MAX_AGE_CRYPTO if self.listing.is_crypto else MAX_AGE_SECURITY
        if today - self.bars[-1].day > limit:
            return DataState.STALE
        recent = self.bars[-_RECENT_BARS:]
        jumps = (
            abs(new.close * new.split / old.close - 1) > _UNUSUAL_MOVE
            for old, new in pairwise(recent)
        )
        if any(jumps) or not all(bar.is_coherent for bar in recent):
            return DataState.UNCERTAIN
        return DataState.FRESH

    def adjusted_closes(self) -> list[float]:
        """Clôtures ramenées à la dernière division, pour les indicateurs seulement."""
        factor = Decimal(1)
        closes = []
        for bar in reversed(self.bars):
            closes.append(float(bar.close / factor))
            factor *= bar.split
        return closes[::-1]


def changed_bars(known: Sequence[PriceBar], received: Sequence[PriceBar]) -> tuple[PriceBar, ...]:
    """Séances nouvelles ou corrigées par le fournisseur. Un dividende connu n'est pas oublié."""
    current = {bar.day: bar for bar in known}
    changed = []
    for item in received:
        old, bar = current.get(item.day), item
        if old is not None and item.dividend is None:
            bar = replace(item, dividend=old.dividend)
        if bar != old:
            changed.append(bar)
    return tuple(changed)
