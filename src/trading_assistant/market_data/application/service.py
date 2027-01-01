"""Cas d'usage des données de marché."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from trading_assistant.audit.application.service import AuditLog
from trading_assistant.market_data.domain.prices import (
    CURRENCY,
    Listing,
    PriceBar,
    changed_bars,
)
from trading_assistant.market_data.ports import (
    MANUAL,
    Candidate,
    KnownInstrument,
    MarketDataProvider,
    MarketDataStore,
)
from trading_assistant.shared.canonical import sha256_hex
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import MarketDataError, QuotaExceededError

_ONE_DAY = timedelta(days=1)
_OVERLAP = timedelta(days=7)  # relit les dernières séances, que le fournisseur corrige parfois
_MIN_HISTORY = timedelta(days=400)  # de quoi calculer une moyenne sur 200 séances
_COMPLETE = timedelta(days=300)  # période où un dividende inconnu fait tout relire


@dataclass(frozen=True, slots=True)
class UpdateResult:
    symbol: str
    new_bars: int
    last_day: date | None
    is_limited: bool = False
    error: str | None = None


class MarketDataService:
    def __init__(self, store: MarketDataStore, audit: AuditLog, clock: Clock, actor: str) -> None:
        self._store = store
        self._audit = audit
        self._clock = clock
        self._actor = actor

    def _instrument(self, symbol: str) -> KnownInstrument:
        instrument = self._store.instrument(symbol)
        if instrument is None:
            raise MarketDataError("instrument inconnu : importer d'abord le portefeuille")
        return instrument

    def search(self, symbol: str, provider: MarketDataProvider) -> Sequence[Candidate]:
        """Demande les cotations possibles et les garde en vue d'une confirmation."""
        found = provider.search(self._instrument(symbol))
        content = [[c.provider_symbol, c.name, c.currency] for c in found]
        self._store.lock()
        self._store.add_candidates(
            symbol, provider.name, found, sha256_hex(content), self._clock.now()
        )
        return found

    def confirm(self, symbol: str, provider: str, provider_symbol: str) -> Listing:
        """Choix de l'utilisateur. Le dernier choix remplace le précédent, qui reste en base."""
        instrument = self._instrument(symbol)
        if provider == MANUAL:
            provider_symbol = symbol
        else:
            offered = self._store.candidates(symbol, provider)
            chosen = next((c for c in offered if c.provider_symbol == provider_symbol), None)
            if chosen is None:
                raise MarketDataError("cotation absente de la dernière recherche")
            if chosen.currency != CURRENCY:
                raise MarketDataError("seule une cotation en euros est admise")
        listing = Listing(symbol, instrument.is_crypto, provider, provider_symbol)
        self._store.lock()
        self._store.add_listing(listing, self._clock.now())
        self._audit.record(
            self._actor,
            "LISTING_CONFIRMED",
            {"symbol": symbol, "provider": provider, "provider_symbol": provider_symbol},
        )
        return listing

    def update(self, provider: MarketDataProvider) -> Sequence[UpdateResult]:
        """Complète les séances terminées. Un échec sur un instrument n'arrête pas les autres."""
        yesterday = self._clock.now().date() - _ONE_DAY
        listings = [item for item in self._store.listings() if item.provider == provider.name]
        series = self._store.series([listing.symbol for listing in listings])
        first_trades = self._store.first_trade_days()
        results: list[UpdateResult] = []
        fetched: list[tuple[Listing, Sequence[PriceBar]]] = []
        exhausted: str | None = None
        # Les moins à jour d'abord : un quota trop court ne pénalise pas toujours les mêmes.
        listings.sort(key=lambda item: series[item.symbol].last_day or date.min)
        for listing in listings:
            known = series[listing.symbol].bars
            last = series[listing.symbol].last_day
            if last is not None and last >= yesterday:
                results.append(UpdateResult(listing.symbol, 0, last))
                continue
            if exhausted is not None:
                results.append(UpdateResult(listing.symbol, 0, last, error=exhausted))
                continue
            oldest = yesterday - _MIN_HISTORY
            wanted = min(first_trades.get(listing.symbol, oldest), oldest)
            recent = [bar for bar in known[1:] if bar.day > yesterday - _COMPLETE]
            # Cours reçus avant la prise en compte des dividendes : même coût en appels.
            is_partial = any(bar.dividend is None for bar in recent)
            start = wanted if last is None or is_partial else last - _OVERLAP
            try:
                received = provider.daily_bars(listing.provider_symbol, start, yesterday)
            except MarketDataError as error:
                if isinstance(error, QuotaExceededError):
                    exhausted = str(error)
                results.append(UpdateResult(listing.symbol, 0, last, error=str(error)))
                continue
            added = changed_bars(known, received.bars)
            days = [bar.day for bar in (*known, *received.bars)]
            fetched.append((listing, added))
            results.append(
                UpdateResult(
                    listing.symbol, len(added), max(days, default=None), received.is_limited
                )
            )
        # Les appels au réseau sont finis : le verrou ne dure que le temps des écritures.
        self._store.lock()
        for listing, bars in fetched:
            self._save(listing, bars)
        return results

    def import_manual(self, prices: Mapping[str, Sequence[PriceBar]]) -> int:
        self._store.lock()
        today = self._clock.now().date()
        listings = {item.symbol: item for item in self._store.listings()}
        series = self._store.series(list(prices))
        count = 0
        for symbol, bars in prices.items():
            listing = listings.get(symbol)
            if listing is None or listing.provider != MANUAL:
                raise MarketDataError(f"{symbol} n'est pas suivi à la main")
            if bars[-1].day > today:
                raise MarketDataError(f"{symbol} : cours daté du futur")
            added = changed_bars(series[symbol].bars, bars)
            self._save(listing, added)
            count += len(added)
        self._audit.record(self._actor, "PRICES_ENTERED", {"symbols": sorted(prices), "new": count})
        return count

    def _save(self, listing: Listing, bars: Sequence[PriceBar]) -> None:
        if bars:
            digest = sha256_hex([bar.as_json() for bar in bars])
            self._store.add_bars(listing, bars, digest, self._clock.now())
