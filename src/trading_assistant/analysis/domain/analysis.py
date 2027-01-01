"""Analyse d'un agent : un avis structuré, jamais une décision."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from trading_assistant.analysis.domain.citation import DataPoint, Reading
from trading_assistant.shared.canonical import JsonValue, sha256_hex
from trading_assistant.shared.clock import iso_utc
from trading_assistant.shared.data_state import DataState

SCHEMA_VERSION = "1.0"


class Agent(StrEnum):
    MARKET = "market_analyst"
    NEWS = "news_analyst"
    PORTFOLIO = "portfolio_analyst"
    RISK = "risk_manager"
    STRATEGY = "strategy_analyst"
    EXECUTION = "execution_analyst"


class Scope(StrEnum):
    INSTRUMENT = "INSTRUMENT"
    PORTFOLIO = "PORTFOLIO"
    STRATEGY = "STRATEGY"


class Stance(StrEnum):
    FAVORABLE = "FAVORABLE"
    NEUTRAL = "NEUTRAL"
    UNFAVORABLE = "UNFAVORABLE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class Horizon(StrEnum):
    SHORT = "SHORT"
    MEDIUM = "MEDIUM"
    LONG = "LONG"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class Confidence(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


# Ce que chaque rôle peut citer. L'analyste d'actualités ne peut rien dire du portefeuille.
CITABLE: Mapping[Agent, frozenset[str]] = {
    Agent.MARKET: frozenset({"get_market_data", "analyze_instrument", "get_signals"}),
    Agent.NEWS: frozenset({"analyze_instrument"}),
    Agent.PORTFOLIO: frozenset(
        {
            "get_portfolio",
            "get_positions",
            "get_cash_balance",
            "get_transactions",
            "analyze_portfolio",
            "get_performance",
        }
    ),
    Agent.RISK: frozenset(
        {"get_portfolio", "get_cash_balance", "analyze_portfolio", "get_market_data"}
    ),
    Agent.STRATEGY: frozenset(
        {"get_signals", "get_backtests", "get_performance", "get_market_data"}
    ),
    Agent.EXECUTION: frozenset({"get_portfolio", "get_cash_balance", "get_market_data"}),
}


@dataclass(frozen=True, slots=True)
class Author:
    """Déclaré par l'agent : indicatif, pas une preuve d'identité."""

    agent: Agent
    version: str
    model: str


@dataclass(frozen=True, slots=True)
class Opinion:
    stance: Stance
    summary: str
    horizon: Horizon
    confidence: Confidence
    confidence_reason: str
    limitations: tuple[str, ...]
    risks: tuple[str, ...]
    assumptions: tuple[str, ...]

    @property
    def texts(self) -> tuple[str, ...]:
        return (
            self.summary,
            self.confidence_reason,
            *self.limitations,
            *self.risks,
            *self.assumptions,
        )


@dataclass(frozen=True, slots=True)
class NewsSource:
    id: str
    publisher: str
    url: str
    published_at: datetime | None
    first_seen_at: datetime
    is_suspicious: bool  # l'agent y a vu une instruction qui lui était adressée


@dataclass(frozen=True, slots=True)
class Analysis:
    id: str
    author: Author
    scope: Scope
    symbol: str | None
    asset_class: str | None
    opinion: Opinion
    points: tuple[DataPoint, ...]
    readings: tuple[Reading, ...]
    news: tuple[NewsSource, ...]
    created_at: datetime

    def as_json(self) -> dict[str, JsonValue]:
        """Conforme à docs/schemas/agent-analysis.schema.json."""
        document: dict[str, JsonValue] = {
            "schema_version": SCHEMA_VERSION,
            "analysis_id": self.id,
            "agent": {
                "name": self.author.agent.value,
                "version": self.author.version,
                "model": self.author.model,
            },
            "scope": self.scope.value,
            "created_at": iso_utc(self.created_at),
            "sources": [
                *(
                    {
                        "source_id": reading.id,
                        "provider": f"trading-read-mcp:{reading.tool}",
                        "retrieved_at": iso_utc(reading.taken_at),
                    }
                    for reading in self.readings
                ),
                *(_news(item) for item in self.news),
            ],
            "data_points": [_point(point) for point in self.points],
            "assumptions": list(self.opinion.assumptions),
            "result": {
                "stance": self.opinion.stance.value,
                "summary": self.opinion.summary,
                "horizon": self.opinion.horizon.value,
            },
            "confidence": {
                "level": self.opinion.confidence.value,
                "rationale": self.opinion.confidence_reason,
            },
            "limitations": list(self.opinion.limitations),
            "risks": list(self.opinion.risks),
        }
        if self.symbol is not None:
            document["instrument"] = {
                "asset_class": self.asset_class,
                "id_type": "CRYPTO_SYMBOL" if self.asset_class == "CRYPTO" else "ISIN",
                "id": self.symbol,
            }
        return document

    @property
    def digest(self) -> str:
        return sha256_hex(self.as_json())


def _news(item: NewsSource) -> dict[str, JsonValue]:
    source: dict[str, JsonValue] = {
        "source_id": item.id,
        "provider": item.publisher,
        "url": item.url,
        "retrieved_at": iso_utc(item.first_seen_at),
        "is_suspicious": item.is_suspicious,
    }
    if item.published_at is not None:
        source["published_at"] = iso_utc(item.published_at)
    return source


def _point(point: DataPoint) -> dict[str, JsonValue]:
    cited = point.citation
    shown: dict[str, JsonValue] = {
        "name": "/".join(cited.path),
        "tool": cited.tool,
        "arguments": dict(cited.arguments),
        "path": list(cited.path),
        "status": point.status.value,
        "snapshot_id": cited.snapshot_id,
        "as_of": point.as_of,
    }
    if point.status is not DataState.MISSING:
        shown["value"] = cited.value
    return shown
