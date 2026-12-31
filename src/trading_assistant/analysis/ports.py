"""Interfaces des analyses avec l'extérieur."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from trading_assistant.analysis.domain.analysis import Agent, Analysis, Author, Opinion, Scope
from trading_assistant.analysis.domain.citation import Citation, Reading
from trading_assistant.shared.canonical import JsonValue


@dataclass(frozen=True, slots=True)
class Draft:
    """Ce que dépose l'agent. Dates, états et sources sont ajoutés par le code."""

    author: Author
    scope: Scope
    symbol: str | None
    opinion: Opinion
    citations: tuple[Citation, ...]
    news_ids: tuple[str, ...]
    suspicious_news_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CitedNews:
    id: str
    url: str
    text: str
    published_at: datetime | None
    first_seen_at: datetime


@dataclass(frozen=True, slots=True)
class StoredAnalysis:
    id: str
    agent: Agent
    scope: Scope
    symbol: str | None
    document: Mapping[str, Any]  # conforme au schéma, relu et revérifié
    digest: str
    created_at: datetime


class TakesReadings(Protocol):
    def take(self, tool: str, arguments: Mapping[str, JsonValue]) -> Reading:
        """Refait la lecture. Lève `AppError` si la demande est invalide."""
        ...


class ReadsNews(Protocol):
    def cited(self, identifiers: Sequence[str]) -> Sequence[CitedNews]: ...


class AnalysisStore(Protocol):
    def asset_class(self, symbol: str) -> str | None: ...
    def add(self, analysis: Analysis) -> None: ...
    def get(self, analysis_id: str) -> StoredAnalysis: ...
    def recent(self, symbol: str | None, limit: int) -> Sequence[StoredAnalysis]: ...
