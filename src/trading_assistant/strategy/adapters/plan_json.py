"""Lecture stricte d'un plan de stratégies en JSON. Une clé inconnue ou un flottant refuse."""

from collections.abc import Mapping
from decimal import ROUND_DOWN, Decimal
from itertools import product
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from trading_assistant.market_data.domain.prices import CURRENCY
from trading_assistant.shared.canonical import JsonValue
from trading_assistant.shared.errors import StrategyError
from trading_assistant.shared.money import Money
from trading_assistant.strategy.domain.plan import (
    MAX_VARIANTS,
    Assumptions,
    Family,
    Plan,
    Split,
    Strategy,
    Variant,
)
from trading_assistant.strategy.domain.rules import (
    BuyAndHold,
    Combined,
    DollarCostAveraging,
    Momentum,
    MovingAverages,
    Rebalancing,
    Rsi,
    Rule,
    SignalRule,
)

_Text = Annotated[str, Field(pattern=r"^[0-9]{1,12}(\.[0-9]{1,8})?$")]
_Symbol = Annotated[str, Field(pattern=r"^[A-Z0-9]{1,15}$")]
_Count = Annotated[int, Field(ge=1, le=2000)]
_SHARE_STEP = Decimal("0.000000001")  # arrondi vers le bas : les parts ne dépassent jamais 100 %
# Une valeur, ou plusieurs à départager sur la période d'entraînement.
_Choice = _Count | Annotated[list[_Count], Field(min_length=1, max_length=MAX_VARIANTS)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Assumptions(_Strict):
    capital: _Text
    fee_per_order: _Text
    spread: _Text
    slippage: _Text
    max_volume_share: _Text
    fractional: bool
    risk_free_rate: _Text


class _Split(_Strict):
    train: _Text
    validation: _Text


class _Averages(_Strict):
    short: _Choice
    long: _Choice


class _Rsi(_Strict):
    period: _Choice
    low: _Choice
    high: _Choice


class _Momentum(_Strict):
    lookback: _Choice
    top: _Choice
    every_months: _Choice


class _Dca(_Strict):
    instalments: _Choice
    every_months: _Choice


class _Rebalancing(_Strict):
    every_months: _Choice


class _None(_Strict):
    pass


class _AveragesMember(_Strict):
    family: Literal["MOVING_AVERAGES"]
    parameters: _Averages


class _RsiMember(_Strict):
    family: Literal["RSI"]
    parameters: _Rsi


class _MomentumMember(_Strict):
    family: Literal["MOMENTUM"]
    parameters: _Momentum


_Member = Annotated[_AveragesMember | _RsiMember | _MomentumMember, Field(discriminator="family")]


class _Named(_Strict):
    name: Annotated[str, Field(pattern=r"^[\w][\w '.-]{0,59}$")]


class _Allocation(_Named):
    """L'utilisateur donne la part de chaque instrument."""

    weights: Annotated[dict[_Symbol, _Text], Field(min_length=1, max_length=30)]


class _Signalled(_Named):
    """Chaque instrument reçoit la même part."""

    instruments: Annotated[list[_Symbol], Field(min_length=1, max_length=30)]


class _HoldStrategy(_Allocation):
    family: Literal["BUY_AND_HOLD"]
    parameters: _None = _None()


class _DcaStrategy(_Allocation):
    family: Literal["DCA"]
    parameters: _Dca


class _RebalancingStrategy(_Allocation):
    family: Literal["REBALANCING"]
    parameters: _Rebalancing


class _AveragesStrategy(_Signalled, _AveragesMember):
    pass


class _RsiStrategy(_Signalled, _RsiMember):
    pass


class _MomentumStrategy(_Signalled, _MomentumMember):
    pass


class _CombinedStrategy(_Signalled):
    family: Literal["COMBINED"]
    members: Annotated[list[_Member], Field(min_length=2, max_length=5)]
    min_votes: Annotated[int, Field(ge=1, le=5)]


_Weighted = _HoldStrategy | _DcaStrategy | _RebalancingStrategy
_Strategy = _Weighted | _AveragesStrategy | _RsiStrategy | _MomentumStrategy | _CombinedStrategy


class _Document(_Strict):
    assumptions: _Assumptions
    split: _Split
    strategies: Annotated[
        list[Annotated[_Strategy, Field(discriminator="family")]],
        Field(min_length=1, max_length=20),
    ]


_SIGNALS: Mapping[str, type[MovingAverages | Rsi | Momentum]] = {
    "MOVING_AVERAGES": MovingAverages,
    "RSI": Rsi,
    "MOMENTUM": Momentum,
}
_ALLOCATIONS: Mapping[str, type[BuyAndHold | DollarCostAveraging | Rebalancing]] = {
    "BUY_AND_HOLD": BuyAndHold,
    "DCA": DollarCostAveraging,
    "REBALANCING": Rebalancing,
}


def _variants(family: str, parameters: BaseModel) -> tuple[Variant, ...]:
    """Toutes les combinaisons possibles ; celles qui se contredisent sont écartées."""
    values: dict[str, Any] = parameters.model_dump()
    choices = [value if isinstance(value, list) else [value] for value in values.values()]
    found: list[Variant] = []
    refused = ""
    for combination in product(*choices):
        chosen = dict(zip(values, combination, strict=True))
        try:
            rule: Rule = {**_SIGNALS, **_ALLOCATIONS}[family](**chosen)
        except StrategyError as error:
            refused = str(error)
            continue
        found.append(Variant(chosen, rule))
        if len(found) > MAX_VARIANTS:
            break
    if not found:
        raise StrategyError(refused)
    return tuple(found)


def _member(item: _AveragesMember | _RsiMember | _MomentumMember) -> SignalRule:
    variants = _variants(item.family, item.parameters)
    rule = variants[0].rule
    if len(variants) > 1 or not isinstance(rule, MovingAverages | Rsi | Momentum):
        raise StrategyError("une règle combinée n'a qu'un seul réglage")
    return rule


def _strategy(item: _Strategy) -> Strategy:
    family = Family(item.family)
    if isinstance(item, _Weighted):
        weights = {symbol: Decimal(share) for symbol, share in sorted(item.weights.items())}
        return Strategy(item.name, family, weights, _variants(item.family, item.parameters))
    symbols = sorted(set(item.instruments))
    if len(symbols) != len(item.instruments):
        raise StrategyError(f"{item.name} : un instrument est écrit deux fois")
    if isinstance(item, _CombinedStrategy):
        rule = Combined(tuple(map(_member, item.members)), item.min_votes)
        variants: tuple[Variant, ...] = (Variant({"min_votes": item.min_votes}, rule),)
    else:
        variants = _variants(item.family, item.parameters)
    places = len(symbols)
    if family is Family.MOMENTUM:
        tops = {variant.rule.top for variant in variants if isinstance(variant.rule, Momentum)}
        if len(tops) != 1:
            raise StrategyError(f"{item.name} : top n'admet qu'une valeur")
        places = min(places, *tops)
    share = (1 / Decimal(places)).quantize(_SHARE_STEP, ROUND_DOWN)
    return Strategy(item.name, family, dict.fromkeys(symbols, share), variants)


def read_plan(content: bytes | str) -> Plan:
    try:
        found = _Document.model_validate_json(content)
    except ValidationError as error:
        places = {".".join(map(str, item["loc"])) or "document" for item in error.errors()}
        raise StrategyError("valeur refusée : " + ", ".join(sorted(places))) from None
    costs = found.assumptions
    document: Mapping[str, JsonValue] = found.model_dump(mode="json")
    return Plan(
        Assumptions(
            Money.of(costs.capital, CURRENCY),
            Money.of(costs.fee_per_order, CURRENCY),
            Decimal(costs.spread),
            Decimal(costs.slippage),
            Decimal(costs.max_volume_share),
            costs.fractional,
            Decimal(costs.risk_free_rate),
        ),
        Split(Decimal(found.split.train), Decimal(found.split.validation)),
        tuple(map(_strategy, found.strategies)),
        document,
    )
