"""Communiqués officiels en RSS : deux adresses fixes, aucune autre n'est appelée."""

import re
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as ET

import httpx

from trading_assistant.news.domain.article import Article, to_article
from trading_assistant.news.ports import Feed
from trading_assistant.shared.clock import as_utc
from trading_assistant.shared.errors import InvalidValueError, MarketDataError

ADDRESSES = {
    "BCE": "https://www.ecb.europa.eu/rss/press.html",
    "Réserve fédérale": "https://www.federalreserve.gov/feeds/press_all.xml",
}
_MAX_BYTES = 2 * 1024 * 1024
_DECLARATION = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)


class OfficialNews:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def fetch(self, feed: Feed, since: date, now: datetime) -> Sequence[Article]:
        try:
            response = self._client.get(ADDRESSES[feed.name])
        except httpx.HTTPError:
            raise MarketDataError("source injoignable") from None
        if response.status_code != httpx.codes.OK:
            raise MarketDataError(f"réponse {response.status_code}")
        start = datetime.combine(since, time(), UTC)
        return [
            article
            for article in read_feed(response.content, now)
            if article.published_at is None or article.published_at >= start
        ]


def read_feed(content: bytes, now: datetime) -> list[Article]:
    # Sans déclaration de type, le format n'admet ni entité externe ni expansion en cascade.
    # Un autre encodage que l'UTF-8 pourrait la cacher à cette recherche.
    try:
        content.decode("utf-8")
    except UnicodeDecodeError:
        raise MarketDataError("flux illisible") from None
    if len(content) > _MAX_BYTES or b"\x00" in content or _DECLARATION.search(content):
        raise MarketDataError("flux refusé")
    try:
        root = ET.fromstring(content)  # noqa: S314
    except (ET.ParseError, LookupError, ValueError):
        raise MarketDataError("flux illisible") from None
    if root.tag != "rss":
        raise MarketDataError("format de flux inconnu")
    found = (
        to_article(
            item.findtext("link") or "",
            item.findtext("title") or "",
            item.findtext("description") or "",
            _instant(item.findtext("pubDate") or ""),
            now,
        )
        for item in root.iter("item")
    )
    return [article for article in found if article is not None]


def _instant(value: str) -> datetime | None:
    try:
        return as_utc(parsedate_to_datetime(value.strip()))
    except (ValueError, InvalidValueError):
        return None
