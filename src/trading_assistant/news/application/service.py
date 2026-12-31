"""Collecte des actualités. Elle date et dédoublonne ; elle n'interprète rien."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from trading_assistant.news.domain.article import Article
from trading_assistant.news.ports import Feed, NewsSource, NewsStore
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import MarketDataError, NewsError, QuotaExceededError

OFFICIAL = "officiel"
OFFICIAL_FEEDS = (Feed(OFFICIAL, "BCE"), Feed(OFFICIAL, "Réserve fédérale"))
_FIRST_PERIOD = timedelta(days=30)
_OVERLAP = timedelta(days=1)
_NEVER = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class CollectResult:
    feed: Feed
    received: int
    new: int
    error: str | None = None


class NewsService:
    def __init__(self, store: NewsStore, clock: Clock) -> None:
        self._store = store
        self._clock = clock

    def collect(
        self,
        sources: Mapping[str, NewsSource],
        symbols: Sequence[str] = (),
        max_instruments: int = 2,
    ) -> Sequence[CollectResult]:
        """Relit les sources officielles, puis quelques instruments, les plus anciens d'abord."""
        now = self._clock.now()
        last = {item.feed: item.last_at for item in self._store.collections()}
        followed = [feed for feed in self._store.followed() if feed.provider in sources]
        if symbols:
            unknown = set(symbols) - {feed.symbol for feed in followed}
            if unknown:
                raise NewsError("instrument non suivi : " + ", ".join(sorted(unknown)))
            followed = [feed for feed in followed if feed.symbol in symbols]
        followed.sort(key=lambda feed: (last.get(feed) or _NEVER, feed.symbol or ""))
        official = [feed for feed in OFFICIAL_FEEDS if feed.provider in sources]

        fetched: list[tuple[Feed, Sequence[Article] | str]] = []
        succeeded = 0
        for feed in [*official, *followed]:
            is_official = feed.provider == OFFICIAL
            # Un instrument en échec ne prend pas la place d'un autre.
            if not is_official and succeeded >= max_instruments:
                break
            known = last.get(feed)
            since = known - _OVERLAP if known else now - _FIRST_PERIOD
            try:
                fetched.append((feed, sources[feed.provider].fetch(feed, since.date(), now)))
                succeeded += not is_official
            except MarketDataError as error:
                fetched.append((feed, str(error)))
                if isinstance(error, QuotaExceededError):
                    break
        # Les appels au réseau sont finis : la base n'attend que le temps des écritures.
        return [
            CollectResult(feed, 0, 0, found)
            if isinstance(found, str)
            else CollectResult(feed, len(found), self._store.add(feed, found, now))
            for feed, found in fetched
        ]
