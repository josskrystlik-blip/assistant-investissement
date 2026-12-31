"""Lecture stricte d'un profil de risque en JSON. Une clé inconnue ou un nombre flottant refuse."""

from datetime import timedelta
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from trading_assistant.risk.domain.operation import CURRENCY
from trading_assistant.risk.domain.profile import RiskLimits
from trading_assistant.shared.errors import RiskProfileError
from trading_assistant.shared.money import Money

_Text = Annotated[str, Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,8})?$")]
_Minutes = Annotated[int, Field(gt=0, le=525_600)]


class _Document(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    max_operation_amount: _Text | None = None
    max_instrument_weight: _Text | None = None
    max_class_weights: dict[str, _Text | None] = {}
    max_concentration: _Text | None = None
    min_cash: _Text | None = None
    max_drawdown: _Text | None = None
    max_volatility: _Text | None = None
    max_validity_minutes: _Minutes | None = None
    max_price_deviation: _Text | None = None
    max_portfolio_age_minutes: _Minutes | None = None


def _ratio(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _money(text: str | None) -> Money | None:
    return None if text is None else Money.of(text, CURRENCY)


def _minutes(count: int | None) -> timedelta | None:
    return None if count is None else timedelta(minutes=count)


def read_limits(content: bytes | str) -> RiskLimits:
    try:
        found = _Document.model_validate_json(content)
    except ValidationError as error:
        places = {".".join(map(str, item["loc"])) or "document" for item in error.errors()}
        raise RiskProfileError("valeur refusée : " + ", ".join(sorted(places))) from None
    weights = {name: Decimal(text) for name, text in found.max_class_weights.items() if text}
    return RiskLimits(
        max_operation_amount=_money(found.max_operation_amount),
        max_instrument_weight=_ratio(found.max_instrument_weight),
        max_class_weights=weights,
        max_concentration=_ratio(found.max_concentration),
        min_cash=_money(found.min_cash),
        max_drawdown=_ratio(found.max_drawdown),
        max_volatility=_ratio(found.max_volatility),
        max_validity=_minutes(found.max_validity_minutes),
        max_price_deviation=_ratio(found.max_price_deviation),
        max_portfolio_age=_minutes(found.max_portfolio_age_minutes),
    )
