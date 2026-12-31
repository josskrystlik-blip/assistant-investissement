"""Proposition d'ordre. Son contenu ne change jamais ; seul son état avance."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from trading_assistant.decision.domain.state import State
from trading_assistant.risk.domain.operation import CURRENCY, Operation
from trading_assistant.shared.canonical import JsonValue, sha256_hex
from trading_assistant.shared.clock import iso_utc
from trading_assistant.shared.errors import InvalidValueError
from trading_assistant.shared.money import plain

ORDER_TYPE = "LIMIT"
_MAX_TEXT = 2000
_MAX_ITEMS = 20


class Stance(StrEnum):
    FAVORABLE = "FAVORABLE"
    NEUTRAL = "NEUTRAL"
    UNFAVORABLE = "UNFAVORABLE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


@dataclass(frozen=True, slots=True)
class Opinion:
    """Avis d'un agent. Affiché à l'utilisateur, jamais transmis au moteur de risque."""

    agent: str
    stance: Stance
    summary: str
    analysis_id: str | None = None  # analyse déposée d'où vient l'avis, avec son empreinte
    analysis_digest: str | None = None

    def as_json(self) -> dict[str, JsonValue]:
        shown: dict[str, JsonValue] = {
            "agent": self.agent,
            "stance": self.stance.value,
            "summary": self.summary,
        }
        # Absents, ils ne s'écrivent pas : les empreintes déjà signées restent valables.
        if self.analysis_id is not None:
            shown |= {"analysis_id": self.analysis_id, "analysis_digest": self.analysis_digest}
        return shown


@dataclass(frozen=True, slots=True)
class Justification:
    summary: str
    risks: tuple[str, ...]
    assumptions: tuple[str, ...] = ()
    opinions: tuple[Opinion, ...] = ()

    def __post_init__(self) -> None:
        if not self.risks:
            raise InvalidValueError("au moins un risque doit être cité")
        texts = [self.summary, *self.risks, *self.assumptions]
        texts += [part for item in self.opinions for part in (item.agent, item.summary)]
        if any(not text.strip() or len(text) > _MAX_TEXT for text in texts):
            raise InvalidValueError("justification : texte vide ou trop long")
        if max(map(len, (self.risks, self.assumptions, self.opinions))) > _MAX_ITEMS:
            raise InvalidValueError("justification : trop d'éléments")

    def as_json(self) -> dict[str, JsonValue]:
        return {
            "summary": self.summary,
            "risks": list(self.risks),
            "assumptions": list(self.assumptions),
            "opinions": [item.as_json() for item in self.opinions],
        }


@dataclass(frozen=True, slots=True)
class Proposal:
    id: str
    portfolio_id: str
    operation: Operation
    justification: Justification
    created_by: str
    created_at: datetime
    supersedes_id: str | None = None

    def as_json(self) -> dict[str, JsonValue]:
        order = self.operation
        return {
            "domain": "trading-assistant/proposal/v1",
            "id": self.id,
            "portfolio_id": self.portfolio_id,
            "account": order.account,
            "mode": order.mode.value,
            "symbol": order.symbol,
            "asset_class": order.asset_class,
            "side": order.side.value,
            "quantity": str(order.quantity),
            "order_type": ORDER_TYPE,
            "limit_price": plain(order.limit_price),
            "max_amount": plain(order.max_amount.amount),
            "estimated_costs": plain(order.estimated_costs.amount),
            "currency": CURRENCY,
            "valid_until": iso_utc(order.valid_until),
            "justification": self.justification.as_json(),
            "created_by": self.created_by,
            "created_at": iso_utc(self.created_at),
            "supersedes_id": self.supersedes_id,
        }

    @property
    def digest(self) -> str:
        """Change avec le moindre paramètre : c'est elle que l'approbation signera."""
        return sha256_hex(self.as_json())


@dataclass(frozen=True, slots=True)
class Event:
    state: State
    actor: str
    reason: str
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class ProposalRecord:
    proposal: Proposal
    events: tuple[Event, ...]  # du plus ancien au plus récent

    @property
    def state(self) -> State:
        return self.events[-1].state
