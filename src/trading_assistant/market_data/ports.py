"""Interfaces des données de marché avec l'extérieur."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from trading_assistant.market_data.domain.prices import Listing, PriceBar, PriceSeries

MANUAL = "manual"


@dataclass(frozen=True, slots=True)
class Candidate:
    """Cotation proposée par un fournisseur, à confirmer par l'utilisateur."""

    provider_symbol: str
    name: str
    currency: str


@dataclass(frozen=True, slots=True)
class FetchedBars:
    bars: tuple[PriceBar, ...]
    is_limited: bool  # le fournisseur a raccourci l'historique demandé


@dataclass(frozen=True, slots=True)
class KnownInstrument:
    symbol: str
    is_crypto: bool


class MarketDataProvider(Protocol):
    @property
    def name(self) -> str: ...

    def search(self, instrument: KnownInstrument) -> Sequence[Candidate]: ...

    def daily_bars(self, provider_symbol: str, start: date, end: date) -> FetchedBars:
        """Séances de `start` à `end` inclus, ou lève `MarketDataError`."""
        ...


class MarketDataStore(Protocol):
    """Stockage dans la transaction de l'appelant."""

    def lock(self) -> None: ...
    def instrument(self, symbol: str) -> KnownInstrument | None: ...
    def first_trade_days(self) -> Mapping[str, date]: ...
    def listings(self) -> Sequence[Listing]: ...
    def candidates(self, symbol: str, provider: str) -> Sequence[Candidate]: ...
    def series(self, symbols: Sequence[str]) -> Mapping[str, PriceSeries]:
        """Séries des seuls instruments dont la cotation est confirmée."""
        ...

    def add_candidates(
        self, symbol: str, provider: str, found: Sequence[Candidate], digest: str, at: datetime
    ) -> None: ...
    def add_listing(self, listing: Listing, at: datetime) -> None: ...
    def add_bars(
        self, listing: Listing, bars: Sequence[PriceBar], digest: str, at: datetime
    ) -> None: ...
