"""Valorisation et répartition à partir des dernières clôtures connues."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from trading_assistant.portfolio.domain.ledger import Position, Snapshot
from trading_assistant.portfolio.domain.market import PriceHistory, market_value
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.money import Money

CASH = "CASH"
_EURO = "EUR"
_WEIGHT_STEP = Decimal("0.0001")


@dataclass(frozen=True, slots=True)
class ValuedPosition:
    position: Position
    state: DataState
    source: str | None
    price: Decimal | None
    price_day: date | None
    value: Money | None
    gain: Money | None  # latente, avant impôt ; inconnue si le coût l'est
    weight: Decimal | None


@dataclass(frozen=True, slots=True)
class Valuation:
    positions: tuple[ValuedPosition, ...]
    cash: Money
    total: Money  # somme de ce qui est valorisé
    allocation: Mapping[str, Decimal]  # part du total par classe d'actif, espèces comprises
    unpriced: tuple[str, ...]  # positions ou devises absentes du total

    @property
    def is_complete(self) -> bool:
        return not self.unpriced


def _weight(value: Money, total: Money) -> Decimal | None:
    if total.amount <= 0:
        return None
    return (value.amount / total.amount).quantize(_WEIGHT_STEP)


def value_portfolio(snapshot: Snapshot, histories: Mapping[str, PriceHistory]) -> Valuation:
    cash = Money.of(0, _EURO)
    unpriced = []
    for balance in snapshot.cash:
        if balance.balance.currency == _EURO:
            cash += balance.balance
        else:
            unpriced.append(balance.balance.currency)
    values: list[Money | None] = []
    for position in snapshot.positions:
        history = histories.get(position.instrument.symbol)
        if history is None or not history.closes:
            values.append(None)
            unpriced.append(position.instrument.symbol)
        else:
            values.append(market_value(position.quantity, history.closes[-1]))
    total = sum((value for value in values if value is not None), cash)

    positions = []
    classes: dict[str, Money] = defaultdict(lambda: Money.of(0, _EURO))
    classes[CASH] = cash
    for position, value in zip(snapshot.positions, values, strict=True):
        history = histories.get(position.instrument.symbol)
        cost = position.cost
        if value is not None:
            classes[position.instrument.asset_class.value] += value
        positions.append(
            ValuedPosition(
                position=position,
                state=history.state if history else DataState.MISSING,
                source=history.source if history else None,
                price=history.closes[-1] if history and history.closes else None,
                price_day=history.days[-1] if history and history.days else None,
                value=value,
                gain=value - cost if value is not None and cost is not None else None,
                weight=None if value is None else _weight(value, total),
            )
        )
    weights = {name: _weight(value, total) for name, value in classes.items()}
    return Valuation(
        positions=tuple(positions),
        cash=cash,
        total=total,
        allocation={name: weight for name, weight in weights.items() if weight is not None},
        unpriced=tuple(sorted(set(unpriced))),
    )
