"""Dépôt d'une analyse. Un chiffre qui ne vient pas d'un outil la fait refuser."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from urllib.parse import urlsplit

from trading_assistant.analysis.domain.analysis import (
    CITABLE,
    Agent,
    Analysis,
    NewsSource,
    Scope,
    Stance,
)
from trading_assistant.analysis.domain.citation import Citation, DataPoint, Reading, check
from trading_assistant.analysis.domain.numbers import quoted_numbers, unsupported
from trading_assistant.analysis.ports import (
    AnalysisStore,
    CitedNews,
    Draft,
    ReadsNews,
    TakesReadings,
)
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.shared.canonical import canonical_json
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import AnalysisError, AppError

_BOOLEANS = frozenset({"true", "false"})


@dataclass(frozen=True, slots=True)
class Submission:
    analysis: Analysis | None
    problems: tuple[str, ...] = ()


class AnalysisService:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        store: AnalysisStore,
        readings: TakesReadings,
        news: ReadsNews,
        audit: AuditLog,
        clock: Clock,
        actor: str,
    ) -> None:
        self._store = store
        self._readings = readings
        self._news = news
        self._audit = audit
        self._clock = clock
        self._actor = actor

    def submit(self, draft: Draft) -> Submission:
        """Enregistre l'analyse, ou rend tous les défauts trouvés sans rien garder d'elle."""
        problems: list[str] = []
        asset_class = self._asset_class(draft, problems)
        points, readings = self._points(draft, problems)
        news = self._cited_news(draft, problems)

        known = {
            Decimal(point.citation.value)
            for point in points
            if point.citation.value is not None and point.citation.value not in _BOOLEANS
        }
        for item in news:
            known |= quoted_numbers(item.text)
        invented = unsupported(draft.opinion.texts, known)
        if invented:
            problems.append("chiffres sans donnée citée : " + " ; ".join(invented))
        usable = [point for point in points if point.status is not DataState.MISSING]
        if not usable and not news and draft.opinion.stance is not Stance.INSUFFICIENT_DATA:
            problems.append("sans donnée citée, l'avis doit être INSUFFICIENT_DATA")

        if problems:
            self._audit.record(
                self._actor,
                "ANALYSIS_REFUSED",
                {"agent": draft.author.agent.value, "problems": len(problems)},
            )
            return Submission(None, tuple(problems))
        analysis = Analysis(
            id=str(uuid.uuid4()),
            author=draft.author,
            scope=draft.scope,
            symbol=draft.symbol,
            asset_class=asset_class,
            opinion=draft.opinion,
            points=tuple(points),
            readings=tuple(readings),
            news=tuple(
                NewsSource(
                    item.id,
                    urlsplit(item.url).hostname or "",
                    item.url,
                    item.published_at,
                    item.first_seen_at,
                    item.id in draft.suspicious_news_ids,
                )
                for item in news
            ),
            created_at=self._clock.now(),
        )
        self._store.add(analysis)
        self._audit.record(
            self._actor,
            "ANALYSIS_SUBMITTED",
            {
                "analysis": analysis.id,
                "agent": draft.author.agent.value,
                "digest": analysis.digest,
                "suspicious_news": len(draft.suspicious_news_ids),
            },
        )
        return Submission(analysis)

    def _asset_class(self, draft: Draft, problems: list[str]) -> str | None:
        if (draft.scope is Scope.INSTRUMENT) != (draft.symbol is not None):
            problems.append("symbol est requis pour INSTRUMENT, et seulement pour lui")
            return None
        if draft.symbol is None:
            return None
        found = self._store.asset_class(draft.symbol)
        if found is None:
            problems.append("instrument inconnu")
        return found

    def _points(self, draft: Draft, problems: list[str]) -> tuple[list[DataPoint], list[Reading]]:
        taken: dict[str, Reading | str] = {}
        points: list[DataPoint] = []
        for number, citation in enumerate(draft.citations, start=1):
            try:
                points.append(self._point(draft, citation, taken))
            except AnalysisError as error:
                problems.append(f"donnée {number} ({citation.tool}) : {error}")
        # Deux écritures d'une même demande donnent le même relevé : il n'est gardé qu'une fois.
        readings = {
            (item.tool, item.id): item for item in taken.values() if isinstance(item, Reading)
        }
        return points, list(readings.values())

    def _point(
        self, draft: Draft, citation: Citation, taken: dict[str, Reading | str]
    ) -> DataPoint:
        if citation.tool not in CITABLE[draft.author.agent]:
            raise AnalysisError("cet agent ne peut pas citer cet outil")
        about = citation.arguments.get("symbol", draft.symbol)
        if draft.scope is Scope.INSTRUMENT and about != draft.symbol:
            raise AnalysisError("ce relevé porte sur un autre instrument")
        key = canonical_json([citation.tool, dict(citation.arguments)])
        if key not in taken:
            try:
                taken[key] = self._readings.take(citation.tool, citation.arguments)
            except AppError as error:
                taken[key] = str(error)
        reading = taken[key]
        if isinstance(reading, str):
            raise AnalysisError(reading)
        return check(citation, reading)

    def _cited_news(self, draft: Draft, problems: list[str]) -> Sequence[CitedNews]:
        wanted = set(draft.news_ids) | set(draft.suspicious_news_ids)
        if not wanted:
            return []
        if draft.author.agent is not Agent.NEWS:
            problems.append("seul news_analyst cite des actualités")
            return []
        try:
            found = self._news.cited(sorted(wanted))
        except AppError as error:
            problems.append(str(error))
            return []
        if len(found) != len(wanted):
            problems.append("actualité inconnue")
        return found
