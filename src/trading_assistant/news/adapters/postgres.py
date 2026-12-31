"""Actualités dans PostgreSQL, en ajout seul. La première version vue d'un article fait foi."""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, Row, text

from trading_assistant.news.domain.article import Article
from trading_assistant.news.ports import Collection, Feed, StoredArticle
from trading_assistant.shared.canonical import sha256_hex
from trading_assistant.shared.errors import NewsError

_ARTICLE = """
    SELECT n.*, f.provider, coalesce(
               (SELECT array_agg(i.symbol ORDER BY i.symbol) FROM news_mention m
                  JOIN instrument i ON i.id = m.instrument_id WHERE m.news_id = n.id),
               '{}') AS symbols
      FROM news_item n JOIN news_fetch f ON f.id = n.fetch_id
"""


def _stored(row: Row[Any]) -> StoredArticle:
    return StoredArticle(
        str(row.id),
        Article(row.url, row.title, row.content, row.published_at),
        row.provider,
        row.first_seen_at,
        tuple(row.symbols),
    )


class PostgresNewsStore:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def followed(self) -> Sequence[Feed]:
        rows = self._connection.execute(
            text("""
                SELECT DISTINCT ON (l.instrument_id)
                       i.symbol, i.asset_class, l.provider, l.provider_symbol
                  FROM listing l JOIN instrument i ON i.id = l.instrument_id
                 ORDER BY l.instrument_id, l.id DESC
            """)
        )
        return [
            Feed(
                row.provider,
                # Les actualités d'une cryptomonnaie sont classées sous sa paire en dollars.
                f"{row.symbol}-USD.CC" if row.asset_class == "CRYPTO" else row.provider_symbol,
                row.symbol,
            )
            for row in rows
        ]

    def collections(self) -> Sequence[Collection]:
        rows = self._connection.execute(
            text("""
                SELECT f.provider, f.feed, i.symbol, max(f.fetched_at) AS last_at
                  FROM news_fetch f LEFT JOIN instrument i ON i.id = f.instrument_id
                 GROUP BY f.provider, f.feed, i.symbol ORDER BY i.symbol NULLS FIRST, f.feed
            """)
        )
        return [Collection(Feed(r.provider, r.feed, r.symbol), r.last_at) for r in rows]

    def add(self, feed: Feed, articles: Sequence[Article], at: datetime) -> int:
        fetch = uuid.uuid4()
        self._connection.execute(
            text("""
                INSERT INTO news_fetch VALUES (:id, :provider, :feed,
                    (SELECT id FROM instrument WHERE symbol = :symbol), :at, :digest)
            """),
            {
                "id": fetch,
                "provider": feed.provider,
                "feed": feed.name,
                "symbol": feed.symbol,
                "at": at,
                "digest": sha256_hex([article.as_json() for article in articles]),
            },
        )
        count = 0
        for article in articles:
            count += self._connection.execute(
                text("""
                    INSERT INTO news_item VALUES (:id, :fetch, :url, :title, :content, :date, :at)
                    ON CONFLICT (url) DO NOTHING
                """),
                {
                    "id": uuid.uuid4(),
                    "fetch": fetch,
                    "url": article.url,
                    "title": article.title,
                    "content": article.text,
                    "date": article.published_at,
                    "at": at,
                },
            ).rowcount
            if feed.symbol is not None:
                self._connection.execute(
                    text("""
                        INSERT INTO news_mention
                        SELECT n.id, i.id FROM news_item n, instrument i
                         WHERE n.url = :url AND i.symbol = :symbol
                        ON CONFLICT DO NOTHING
                    """),
                    {"url": article.url, "symbol": feed.symbol},
                )
        return count

    def recent(self, symbol: str | None, since: datetime, limit: int) -> Sequence[StoredArticle]:
        rows = self._connection.execute(
            text(f"""
                SELECT * FROM ({_ARTICLE}) a
                 WHERE coalesce(published_at, first_seen_at) >= :since
                   AND (CAST(:symbol AS text) IS NULL OR :symbol = ANY(symbols))
                 ORDER BY coalesce(published_at, first_seen_at) DESC, id LIMIT :limit
            """),  # noqa: S608
            {"symbol": symbol, "since": since, "limit": limit},
        )
        return [_stored(row) for row in rows]

    def get(self, identifiers: Sequence[str]) -> Sequence[StoredArticle]:
        try:
            wanted = [uuid.UUID(item) for item in identifiers]
        except ValueError:
            raise NewsError("identifiant d'actualité invalide") from None
        rows = self._connection.execute(
            text(f"{_ARTICLE} WHERE n.id = ANY(:ids) ORDER BY n.id"), {"ids": wanted}
        )
        return [_stored(row) for row in rows]
