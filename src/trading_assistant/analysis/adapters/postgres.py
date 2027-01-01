"""Analyses dans PostgreSQL, en ajout seul, avec la copie des données lues."""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Connection, Row, text

from trading_assistant.analysis.domain.analysis import Agent, Analysis, Scope
from trading_assistant.analysis.ports import CitedNews, StoredAnalysis
from trading_assistant.news.adapters.postgres import PostgresNewsStore
from trading_assistant.shared.canonical import canonical_json, sha256_hex
from trading_assistant.shared.errors import AnalysisError

_ANALYSIS = """
    SELECT a.*, i.symbol FROM analysis a LEFT JOIN instrument i ON i.id = a.instrument_id
"""


def _stored(row: Row[Any]) -> StoredAnalysis:
    if sha256_hex(row.document) != row.digest:
        raise AnalysisError("contenu altéré : l'empreinte ne correspond plus")
    return StoredAnalysis(
        str(row.id),
        Agent(row.agent),
        Scope(row.scope),
        row.symbol,
        row.document,
        row.digest,
        row.created_at,
    )


class PostgresAnalysisStore:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def asset_class(self, symbol: str) -> str | None:
        found = self._connection.scalar(
            text("SELECT asset_class FROM instrument WHERE symbol = :symbol"), {"symbol": symbol}
        )
        return None if found is None else str(found)

    def add(self, analysis: Analysis) -> None:
        identifier = uuid.UUID(analysis.id)
        self._connection.execute(
            text("""
                INSERT INTO analysis VALUES (:id, :agent, :scope,
                    (SELECT id FROM instrument WHERE symbol = :symbol),
                    CAST(:document AS jsonb), :digest, :at)
            """),
            {
                "id": identifier,
                "agent": analysis.author.agent.value,
                "scope": analysis.scope.value,
                "symbol": analysis.symbol,
                "document": canonical_json(analysis.as_json()),
                "digest": analysis.digest,
                "at": analysis.created_at,
            },
        )
        for reading in analysis.readings:
            self._connection.execute(
                text("""
                    INSERT INTO analysis_reading VALUES
                        (:id, :snapshot, :tool, CAST(:arguments AS jsonb), CAST(:content AS jsonb))
                """),
                {
                    "id": identifier,
                    "snapshot": reading.id,
                    "tool": reading.tool,
                    "arguments": canonical_json(reading.arguments),
                    "content": canonical_json(reading.content),
                },
            )
        for item in analysis.news:
            self._connection.execute(
                text("INSERT INTO analysis_news VALUES (:id, :news)"),
                {"id": identifier, "news": uuid.UUID(item.id)},
            )

    def get(self, analysis_id: str) -> StoredAnalysis:
        try:
            wanted = uuid.UUID(analysis_id)
        except ValueError:
            raise AnalysisError("identifiant d'analyse invalide") from None
        row = self._connection.execute(
            text(f"{_ANALYSIS} WHERE a.id = :id"), {"id": wanted}
        ).one_or_none()
        if row is None:
            raise AnalysisError("analyse inconnue")
        return _stored(row)

    def recent(self, symbol: str | None, limit: int) -> Sequence[StoredAnalysis]:
        rows = self._connection.execute(
            text(f"""
                {_ANALYSIS} WHERE CAST(:symbol AS text) IS NULL OR i.symbol = :symbol
                 ORDER BY a.created_at DESC, a.id LIMIT :limit
            """),
            {"symbol": symbol, "limit": limit},
        )
        return [_stored(row) for row in rows]


class CollectedNews:
    """Actualités collectées, vues du dépôt d'analyses."""

    def __init__(self, connection: Connection) -> None:
        self._store = PostgresNewsStore(connection)

    def cited(self, identifiers: Sequence[str]) -> Sequence[CitedNews]:
        return [
            CitedNews(
                item.id,
                item.article.url,
                f"{item.article.title}\n{item.article.text}",
                item.article.published_at,
                item.first_seen_at,
            )
            for item in self._store.get(identifiers)
        ]
