"""Données de marché dans PostgreSQL. Un cours corrigé s'ajoute ; le plus récent fait foi."""

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

from sqlalchemy import Connection, Row, text

from trading_assistant.market_data.domain.prices import Listing, PriceBar, PriceSeries
from trading_assistant.market_data.ports import Candidate, KnownInstrument

_LOCK_KEY = 7_201_003  # verrou consultatif réservé aux données de marché
_ACTIVE = """
    SELECT DISTINCT ON (l.instrument_id)
           l.instrument_id, i.symbol, i.asset_class, l.provider, l.provider_symbol
      FROM listing l JOIN instrument i ON i.id = l.instrument_id
     ORDER BY l.instrument_id, l.id DESC
"""


def _listing(row: Row[Any]) -> Listing:
    return Listing(row.symbol, row.asset_class == "CRYPTO", row.provider, row.provider_symbol)


class PostgresMarketDataStore:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def lock(self) -> None:
        self._connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK_KEY})

    def instrument(self, symbol: str) -> KnownInstrument | None:
        row = self._connection.execute(
            text("SELECT symbol, asset_class FROM instrument WHERE symbol = :symbol"),
            {"symbol": symbol},
        ).one_or_none()
        return KnownInstrument(row.symbol, row.asset_class == "CRYPTO") if row else None

    def first_trade_days(self) -> Mapping[str, date]:
        rows = self._connection.execute(
            text("""
                SELECT i.symbol, min((m.occurred_at AT TIME ZONE 'UTC')::date) AS day
                  FROM movement m JOIN instrument i ON i.id = m.instrument_id
                 GROUP BY i.symbol
            """)
        )
        return {row.symbol: row.day for row in rows}

    def listings(self) -> Sequence[Listing]:
        rows = self._connection.execute(text(f"SELECT * FROM ({_ACTIVE}) a ORDER BY symbol"))  # noqa: S608
        return [_listing(row) for row in rows]

    def candidates(self, symbol: str, provider: str) -> Sequence[Candidate]:
        rows = self._connection.execute(
            text("""
                SELECT c.provider_symbol, c.name, c.currency
                  FROM listing_candidate c
                 WHERE c.snapshot_id = (
                    SELECT s.id FROM source_snapshot s JOIN instrument i ON i.id = s.instrument_id
                     WHERE s.kind = 'SEARCH' AND i.symbol = :symbol AND s.provider = :provider
                     ORDER BY s.fetched_at DESC LIMIT 1)
                 ORDER BY c.provider_symbol
            """),
            {"symbol": symbol, "provider": provider},
        )
        return [Candidate(row.provider_symbol, row.name, row.currency) for row in rows]

    def series(self, symbols: Sequence[str]) -> Mapping[str, PriceSeries]:
        bars: dict[str, list[PriceBar]] = defaultdict(list)
        fetched: dict[str, datetime] = {}
        for row in self._connection.execute(
            text(f"""
                SELECT DISTINCT ON (a.symbol, b.day) a.symbol, s.fetched_at, b.*
                  FROM ({_ACTIVE}) a
                  JOIN source_snapshot s ON s.instrument_id = a.instrument_id
                   AND s.provider = a.provider AND s.provider_symbol = a.provider_symbol
                  JOIN price_bar b ON b.snapshot_id = s.id
                 WHERE a.symbol = ANY(:symbols)
                 ORDER BY a.symbol, b.day, s.fetched_at DESC
            """),  # noqa: S608
            {"symbols": list(symbols)},
        ):
            volume = None if row.volume is None else int(row.volume)
            bars[row.symbol].append(
                PriceBar(
                    row.day,
                    row.close,
                    row.open,
                    row.high,
                    row.low,
                    volume,
                    row.split,
                    row.dividend,
                )
            )
            fetched[row.symbol] = max(row.fetched_at, fetched.get(row.symbol, row.fetched_at))
        return {
            listing.symbol: PriceSeries(
                listing, tuple(bars[listing.symbol]), fetched.get(listing.symbol)
            )
            for listing in self.listings()
            if listing.symbol in symbols
        }

    def _snapshot(  # noqa: PLR0913, PLR0917
        self,
        kind: str,
        symbol: str,
        provider: str,
        provider_symbol: str | None,
        digest: str,
        at: datetime,
    ) -> uuid.UUID:
        identifier = uuid.uuid4()
        self._connection.execute(
            text("""
                INSERT INTO source_snapshot
                SELECT :id, :kind, i.id, :provider, :provider_symbol, :at, :digest
                  FROM instrument i WHERE i.symbol = :symbol
            """),
            {
                "id": identifier,
                "kind": kind,
                "symbol": symbol,
                "provider": provider,
                "provider_symbol": provider_symbol,
                "at": at,
                "digest": digest,
            },
        )
        return identifier

    def add_candidates(
        self, symbol: str, provider: str, found: Sequence[Candidate], digest: str, at: datetime
    ) -> None:
        snapshot = self._snapshot("SEARCH", symbol, provider, None, digest, at)
        for candidate in found:
            self._connection.execute(
                text("""
                    INSERT INTO listing_candidate VALUES (:snapshot, :symbol, :name, :currency)
                """),
                {
                    "snapshot": snapshot,
                    "symbol": candidate.provider_symbol,
                    "name": candidate.name,
                    "currency": candidate.currency,
                },
            )

    def add_listing(self, listing: Listing, at: datetime) -> None:
        self._connection.execute(
            text("""
                INSERT INTO listing (instrument_id, provider, provider_symbol, confirmed_at)
                SELECT id, :provider, :provider_symbol, :at FROM instrument WHERE symbol = :symbol
            """),
            {
                "provider": listing.provider,
                "provider_symbol": listing.provider_symbol,
                "at": at,
                "symbol": listing.symbol,
            },
        )

    def add_bars(
        self, listing: Listing, bars: Sequence[PriceBar], digest: str, at: datetime
    ) -> None:
        snapshot = self._snapshot(
            "PRICES", listing.symbol, listing.provider, listing.provider_symbol, digest, at
        )
        self._connection.execute(
            text("""
                INSERT INTO price_bar
                VALUES (:snapshot, :day, :open, :high, :low, :close, :volume, :split, :dividend)
            """),
            [
                {
                    "snapshot": snapshot,
                    "day": bar.day,
                    "open": bar.open,
                    "high": bar.high,
                    "low": bar.low,
                    "close": bar.close,
                    "volume": bar.volume,
                    "split": bar.split,
                    "dividend": bar.dividend,
                }
                for bar in bars
            ],
        )
