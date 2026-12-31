"""UNIT-042, INT-022 : actualités nettoyées, datées, et flux hostiles refusés."""

from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr

from trading_assistant.news.adapters.eodhd import EodhdNews
from trading_assistant.news.adapters.rss import ADDRESSES, OfficialNews, read_feed
from trading_assistant.news.domain.article import (
    MAX_TEXT,
    canonical_url,
    clean,
    is_date_uncertain,
    to_article,
)
from trading_assistant.news.ports import Feed
from trading_assistant.shared.errors import MarketDataError

NOW = datetime(2026, 4, 1, 12, tzinfo=UTC)
FEED = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>X</title>
<item><title>Taux &amp; inflation</title><link>https://www.ecb.europa.eu/a.html?utm_source=x</link>
<pubDate>Tue, 31 Mar 2026 14:15:00 +0200</pubDate><description><![CDATA[<p>Un <b>fait</b></p>]]>
</description></item>
<item><title>Ancien</title><link>https://www.ecb.europa.eu/b.html</link>
<pubDate>Thu, 01 Jan 2026 10:00:00 GMT</pubDate></item>
<item><title>Sans date</title><link>https://www.ecb.europa.eu/c.html</link></item>
<item><title>Sans adresse</title></item></channel></rss>"""


def test_text_is_plain_and_visible() -> None:
    hidden = "Achetez\u202e\u200b <script>x</script>\x00\n maintenant &lt;b&gt;ici&lt;/b&gt;"
    assert clean(hidden, 100) == "Achetez x maintenant ici"
    assert len(clean("a" * 9000, MAX_TEXT)) == MAX_TEXT


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("http://Exemple.fr/a?utm_source=x&id=1#haut", "https://exemple.fr/a?id=1"),
        ("https://exemple.fr:8443", "https://exemple.fr:8443/"),
        ("javascript:alert(1)", None),
        ("https://utilisateur@exemple.fr/", None),
        ("https://exemple.fr:port/", None),
        ("https://", None),
        ("https://exemple.fr/" + "a" * 1000, None),
        ("", None),
    ],
)
def test_addresses(url: str, expected: str | None) -> None:
    assert canonical_url(url) == expected


def test_a_future_date_is_unknown() -> None:
    article = to_article("https://a.fr/", "T", "", NOW + timedelta(days=1), NOW)
    assert article is not None
    assert article.published_at is None
    assert is_date_uncertain(None)
    assert is_date_uncertain(datetime(2026, 4, 1, tzinfo=UTC))
    assert not is_date_uncertain(NOW)


def test_official_feeds() -> None:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(200, content=FEED)

    source = OfficialNews(httpx.Client(transport=httpx.MockTransport(answer)))
    found = source.fetch(Feed("officiel", "BCE"), date(2026, 3, 1), NOW)
    assert asked == [ADDRESSES["BCE"]]
    assert [(a.title, a.text, a.url) for a in found] == [
        ("Taux & inflation", "Un fait", "https://www.ecb.europa.eu/a.html"),
        ("Sans date", "", "https://www.ecb.europa.eu/c.html"),
    ]
    assert found[0].published_at == datetime(2026, 3, 31, 12, 15, tzinfo=UTC)


@pytest.mark.parametrize(
    "content",
    [
        b'<!DOCTYPE rss [<!ENTITY a "b">]><rss/>',
        b"<! doctype rss><rss/>",
        '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE rss><rss/>'.encode("utf-16"),
        b"<rss>",
        b"<feed/>",
        b"<rss>" + b" " * 2_100_000 + b"</rss>",
        b'<?xml version="1.0" encoding="inconnu"?><rss/>',
    ],
)
def test_hostile_feeds_are_refused(content: bytes) -> None:
    with pytest.raises(MarketDataError):
        read_feed(content, NOW)


def test_an_unavailable_source_is_an_error() -> None:
    def broken(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("x")

    for transport in (
        httpx.MockTransport(broken),
        httpx.MockTransport(lambda _: httpx.Response(302)),
    ):
        with pytest.raises(MarketDataError):
            OfficialNews(httpx.Client(transport=transport)).fetch(
                Feed("officiel", "BCE"), date(2026, 3, 1), NOW
            )


def test_instrument_news() -> None:
    asked: list[httpx.URL] = []
    items = [
        {
            "date": "2026-03-31T00:00:00+00:00",
            "title": "A",
            "link": "https://a.fr/",
            "content": "x",
        },
        {"date": "illisible", "title": "B", "link": "https://b.fr/", "content": 3},
        {"title": "Sans lien"},
    ]

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url)
        return httpx.Response(200, json=items)

    source = EodhdNews(httpx.Client(transport=httpx.MockTransport(answer)), SecretStr("fictif"))
    first, second = source.fetch(Feed("eodhd", "APC.XETRA", "X"), date(2026, 3, 1), NOW)
    assert asked[0].path == "/api/news"
    assert (asked[0].params["s"], asked[0].params["from"]) == ("APC.XETRA", "2026-03-01")
    assert (first.title, second.published_at, second.text) == ("A", None, "")
