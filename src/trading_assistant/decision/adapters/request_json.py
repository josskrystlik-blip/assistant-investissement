"""Lecture stricte d'une demande de proposition en JSON. Les nombres exacts s'écrivent en texte."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from trading_assistant.decision.domain.proposal import Justification, Opinion, Stance
from trading_assistant.decision.ports import OrderRequest
from trading_assistant.risk.domain.operation import Mode, Side
from trading_assistant.shared.errors import ProposalError

_Number = Annotated[str, Field(pattern=r"^[0-9]{1,18}(\.[0-9]{1,18})?$")]


class _Strict(BaseModel):
    # Depuis du JSON, le mode strict admet encore le texte pour les énumérations et les UUID.
    model_config = ConfigDict(extra="forbid", strict=True)


class _Opinion(_Strict):
    agent: str
    stance: Stance
    summary: str
    analysis_id: str | None = None
    analysis_digest: str | None = None


class _Justification(_Strict):
    summary: str
    risks: list[str]
    assumptions: list[str] = []
    opinions: list[_Opinion] = []

    def to_domain(self) -> Justification:
        return Justification(
            self.summary,
            tuple(self.risks),
            tuple(self.assumptions),
            tuple(Opinion(**item.model_dump()) for item in self.opinions),
        )


class _Request(_Strict):
    portfolio: str
    account: str = "DEFAULT"
    mode: Mode
    side: Side
    symbol: str
    quantity: _Number
    limit_price: _Number
    max_amount: _Number
    estimated_costs: _Number
    valid_minutes: Annotated[int, Field(gt=0, le=525_600)]
    justification: _Justification
    supersedes_id: UUID | None = None


def _parse[T: BaseModel](model: type[T], content: bytes | str) -> T:
    try:
        return model.model_validate_json(content)
    except ValidationError as error:
        places = {".".join(map(str, item["loc"])) or "document" for item in error.errors()}
        raise ProposalError("valeur refusée : " + ", ".join(sorted(places))) from None


def read_justification(content: str) -> Justification:
    return _parse(_Justification, content).to_domain()


def read_request(content: bytes) -> OrderRequest:
    found = _parse(_Request, content)
    if any(item.analysis_id or item.analysis_digest for item in found.justification.opinions):
        raise ProposalError("un avis rattaché à une analyse ne vient que de la base")
    return OrderRequest(
        portfolio=found.portfolio,
        account=found.account,
        mode=found.mode,
        side=found.side,
        symbol=found.symbol,
        quantity=found.quantity,
        limit_price=found.limit_price,
        max_amount=found.max_amount,
        estimated_costs=found.estimated_costs,
        valid_minutes=found.valid_minutes,
        justification=found.justification.to_domain(),
        supersedes_id=None if found.supersedes_id is None else str(found.supersedes_id),
    )
