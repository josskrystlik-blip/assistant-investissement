"""Actualité datée et sourcée. Son texte vient de l'extérieur : jamais une instruction."""

import html
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from trading_assistant.shared.canonical import JsonValue
from trading_assistant.shared.clock import as_utc, iso_utc

MAX_TITLE = 300
MAX_TEXT = 4000
MAX_URL = 1000
_CLOCK_DRIFT = timedelta(minutes=10)
_TRACKING = re.compile(r"^(utm_.*|fbclid|gclid|mc_cid|mc_eid|guccounter|\.tsrc)$")


def clean(text: str, limit: int) -> str:
    """Texte brut : sans balise, sans caractère invisible, sur une ligne."""
    plain = html.unescape(re.sub(r"<[^>]*>", " ", html.unescape(text)))
    visible = (
        # Un caractère de contrôle ou de sens d'écriture peut cacher un texte à la relecture.
        " " if unicodedata.category(char) in {"Cc", "Zl", "Zp"} else char
        for char in plain
        if unicodedata.category(char) not in {"Cf", "Cs", "Co", "Cn"}
    )
    short = " ".join("".join(visible).split())
    return short if len(short) <= limit else short[: limit - 1].rstrip() + "…"


def canonical_url(text: str) -> str | None:
    """Adresse unique d'un article, sans paramètre de suivi. `None` si elle est inutilisable."""
    try:
        parts = urlsplit(text.strip())
        host = parts.hostname
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not host or parts.username is not None:
        return None
    query = [item for item in parse_qsl(parts.query) if not _TRACKING.match(item[0].lower())]
    place = host.lower() + (f":{port}" if port else "")
    url = urlunsplit(("https", place, parts.path or "/", urlencode(query), ""))
    return url if len(url) <= MAX_URL and url.isprintable() and " " not in url else None


@dataclass(frozen=True, slots=True)
class Article:
    url: str
    title: str
    text: str
    published_at: datetime | None

    def as_json(self) -> dict[str, JsonValue]:
        return {
            "url": self.url,
            "title": self.title,
            "text": self.text,
            "published_at": iso_utc(self.published_at) if self.published_at else None,
        }


def to_article(
    url: str, title: str, content: str, published_at: datetime | None, now: datetime
) -> Article | None:
    """Article exploitable, ou `None` s'il n'a ni titre ni adresse."""
    address = canonical_url(url)
    heading = clean(title, MAX_TITLE)
    if address is None or not heading:
        return None
    if published_at is not None:
        published_at = as_utc(published_at)
        if published_at > now + _CLOCK_DRIFT:
            published_at = None  # une date future est fausse : mieux vaut la dire inconnue
    return Article(address, heading, clean(content, MAX_TEXT), published_at)


def is_date_uncertain(published_at: datetime | None) -> bool:
    """Minuit pile veut dire, chez le fournisseur, que l'heure n'est pas connue."""
    return published_at is None or as_utc(published_at).time() == time()
