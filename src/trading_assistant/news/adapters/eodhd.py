"""Actualités d'un instrument chez EODHD. Une demande y coûte 5 à 10 appels du quota quotidien."""

from collections.abc import Sequence
from datetime import date, datetime

import httpx
from pydantic import SecretStr

from trading_assistant.news.domain.article import Article, to_article
from trading_assistant.news.ports import Feed
from trading_assistant.shared.clock import as_utc
from trading_assistant.shared.eodhd import EodhdApi, text
from trading_assistant.shared.errors import InvalidValueError

PROVIDER = "eodhd"
_LIMIT = "50"


class EodhdNews:
    def __init__(self, client: httpx.Client, key: SecretStr) -> None:
        self._api = EodhdApi(client, key)

    def fetch(self, feed: Feed, since: date, now: datetime) -> Sequence[Article]:
        items = self._api.get("news", s=feed.name, limit=_LIMIT, **{"from": since.isoformat()})
        found = (
            to_article(
                text(item, "link"),
                text(item, "title"),
                text(item, "content"),
                _instant(text(item, "date")),
                now,
            )
            for item in items
        )
        return [article for article in found if article is not None]


def _instant(value: str) -> datetime | None:
    try:
        return as_utc(datetime.fromisoformat(value))
    except (ValueError, InvalidValueError):
        return None
