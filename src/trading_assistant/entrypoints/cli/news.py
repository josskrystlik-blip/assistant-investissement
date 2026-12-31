"""Commandes des actualités et des analyses."""

import argparse
from collections.abc import Mapping
from datetime import timedelta

from sqlalchemy import Connection

from trading_assistant.analysis.adapters.postgres import PostgresAnalysisStore
from trading_assistant.entrypoints.cli import market
from trading_assistant.news.adapters.eodhd import PROVIDER, EodhdNews
from trading_assistant.news.adapters.postgres import PostgresNewsStore
from trading_assistant.news.adapters.rss import OfficialNews
from trading_assistant.news.application.service import OFFICIAL, NewsService
from trading_assistant.news.ports import NewsSource
from trading_assistant.shared.clock import SystemClock, iso_utc
from trading_assistant.shared.config import Settings
from trading_assistant.shared.eodhd import new_client

_CLOCK = SystemClock()


def _sources() -> Mapping[str, NewsSource]:
    client = new_client()
    found: dict[str, NewsSource] = {OFFICIAL: OfficialNews(client)}
    key = Settings().eodhd_key()
    if key is not None:
        found[PROVIDER] = EodhdNews(client, key)
    return found


def _update(connection: Connection, arguments: argparse.Namespace) -> int:
    results = NewsService(PostgresNewsStore(connection), _CLOCK).collect(
        _sources(), arguments.symbols, arguments.max
    )
    for result in results:
        outcome = (
            f"ÉCHEC : {result.error}"
            if result.error
            else f"{result.received} articles lus, {result.new} nouveaux"
        )
        market.write(f"{result.feed.symbol or result.feed.name} | {outcome}")
    return 1 if any(result.error for result in results) else 0


def _show(connection: Connection, arguments: argparse.Namespace) -> int:
    since = _CLOCK.now() - timedelta(days=arguments.days)
    for item in PostgresNewsStore(connection).recent(arguments.symbol, since, 50):
        date = item.article.published_at
        about = ", ".join(item.symbols) or "économie"
        market.write(
            f"{iso_utc(date) if date else 'date inconnue'} | {about} | {item.article.title}",
            f"  {item.article.url}",
        )
    return 0


def _analyses(connection: Connection, arguments: argparse.Namespace) -> int:
    for item in PostgresAnalysisStore(connection).recent(arguments.symbol, 50):
        result = item.document["result"]
        market.write(
            f"{item.id} | {iso_utc(item.created_at)} | {item.agent} | {item.symbol or item.scope}"
            f" | {result['stance']} | {result['summary']}"
        )
    return 0


def add_commands(commands: market.Commands) -> None:
    update = commands.add_parser("news-update", help="collecter les actualités")
    update.add_argument("symbols", nargs="*", help="ISIN ou sigles ; sinon les plus anciens")
    update.add_argument(
        "--max", type=int, choices=range(21), default=2, metavar="N", help="instruments par appel"
    )
    update.set_defaults(run=_update)

    show = commands.add_parser("news", help="lire les actualités collectées")
    show.add_argument("--days", type=int, choices=range(1, 366), default=7, metavar="N")
    show.set_defaults(run=_show)

    analyses = commands.add_parser("analyses", help="lire les analyses des agents")
    analyses.set_defaults(run=_analyses)
    for command in (show, analyses):
        command.add_argument("--symbol", help="ISIN ou sigle")
