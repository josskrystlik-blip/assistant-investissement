"""Relie le portefeuille aux cours du module de données de marché."""

from collections.abc import Mapping, Sequence
from datetime import date

from trading_assistant.market_data.ports import MarketDataStore
from trading_assistant.portfolio.domain.market import PriceHistory


class MarketPrices:
    def __init__(self, store: MarketDataStore) -> None:
        self._store = store

    def histories(self, symbols: Sequence[str], today: date) -> Mapping[str, PriceHistory]:
        return {
            symbol: PriceHistory(
                source=f"{series.listing.provider}:{series.listing.provider_symbol}",
                state=series.state(today),
                days=tuple(bar.day for bar in series.bars),
                closes=tuple(bar.close for bar in series.bars),
            )
            for symbol, series in self._store.series(symbols).items()
        }
