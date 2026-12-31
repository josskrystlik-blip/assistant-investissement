"""Interfaces des actualités avec l'extérieur."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from trading_assistant.news.domain.article import Article


@dataclass(frozen=True, slots=True)
class Feed:
    """Flux à relire. `symbol` est l'instrument concerné, ou rien pour l'économie en général."""

    provider: str
    name: str
    symbol: str | None = None


@dataclass(frozen=True, slots=True)
class Collection:
    feed: Feed
    last_at: datetime | None


@dataclass(frozen=True, slots=True)
class StoredArticle:
    id: str
    article: Article
    provider: str
    first_seen_at: datetime
    symbols: tuple[str, ...]


class NewsSource(Protocol):
    def fetch(self, feed: Feed, since: date, now: datetime) -> Sequence[Article]:
        """Articles récents, ou lève `MarketDataError`."""
        ...


class NewsStore(Protocol):
    """Stockage dans la transaction de l'appelant."""

    def followed(self) -> Sequence[Feed]:
        """Un flux par instrument dont la cotation est confirmée chez le fournisseur."""
        ...

    def collections(self) -> Sequence[Collection]: ...
    def add(self, feed: Feed, articles: Sequence[Article], at: datetime) -> int:
        """Garde les articles inconnus et rend leur nombre."""
        ...

    def recent(
        self, symbol: str | None, since: datetime, limit: int
    ) -> Sequence[StoredArticle]: ...
    def get(self, identifiers: Sequence[str]) -> Sequence[StoredArticle]: ...
