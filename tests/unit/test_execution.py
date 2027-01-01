"""UNIT-014 : simulation, écarts et rapprochement, sans base."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.builders import APPLE, WORLD, eur, move
from tests.unit import test_risk
from tests.unit.test_risk import NOW
from trading_assistant.decision.domain.proposal import Justification, Proposal
from trading_assistant.decision.domain.state import State
from trading_assistant.execution.adapters.paper import PaperTradingAdapter
from trading_assistant.execution.domain.execution import (
    Deviation,
    Evidence,
    Execution,
    can_fill,
    deviations,
    outcome_of,
    outcome_of_movements,
    simulated_execution,
    simulated_movement,
)
from trading_assistant.execution.domain.reconciliation import (
    Expected,
    Status,
    automatic_matches,
    report,
)
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.ports import Capability, Origin
from trading_assistant.risk.domain.operation import Operation
from trading_assistant.shared.errors import InvalidValueError
from trading_assistant.shared.money import Quantity

BUY = replace(test_risk.BUY, symbol=APPLE.symbol)
SELL = replace(test_risk.SELL, symbol=APPLE.symbol)
LIMIT = BUY.limit_price
STEP = Decimal("0.01")


def expected(number: int = 1, order: Operation = BUY, **values: object) -> Expected:
    proposal = Proposal(
        f"p-{number}", "portefeuille", order, Justification("x", ("x",)), "test", NOW
    )
    return replace(Expected(proposal, State.APPROVED, NOW), **values)  # type: ignore[arg-type]


def declared(order: Operation = BUY, **values: object) -> Execution:
    found = Execution(
        "p-1", Evidence.DECLARED, order.quantity, order.limit_price, eur("0"), NOW, NOW, "test"
    )
    return replace(found, **values)  # type: ignore[arg-type]


def trade(number: int, order: Operation = BUY, *, minutes: int = 5, **values: object) -> Movement:
    sign = 1 if order.side == "BUY" else -1
    amount = -sign * order.quantity.value * order.limit_price
    found = move(
        number,
        f"TRADING/{order.side}",
        str(sign * order.quantity.value),
        str(amount),
        account=order.account,
    )
    return replace(found, occurred_at=NOW + timedelta(minutes=minutes), **values)


def matched(items: Sequence[Expected], movements: Sequence[Movement]) -> list[tuple[str, str]]:
    pairs = automatic_matches(items, movements)
    return [(item.proposal.id, movement.external_id) for item, movement in pairs]


@pytest.mark.parametrize("order", [BUY, SELL])
def test_a_limit_is_never_crossed(order: Operation) -> None:
    worse = STEP if order is BUY else -STEP
    assert can_fill(order, order.limit_price)
    assert can_fill(order, order.limit_price - worse)
    assert not can_fill(order, order.limit_price + worse)


def test_the_paper_adapter_only_simulates() -> None:
    adapter = PaperTradingAdapter()
    detail = adapter.capabilities()
    assert set(detail) == {Capability.SIMULATE_EXECUTION}
    assert detail[Capability.SIMULATE_EXECUTION].origin is Origin.SIMULATED
    assert adapter.format_version == "paper/1"
    assert adapter.simulate("p", BUY, LIMIT + STEP, NOW, "x") is None
    found = adapter.simulate("p", BUY, LIMIT - STEP, NOW, "x")
    assert found is not None
    assert found.price == LIMIT  # jamais mieux que la limite


@given(
    st.decimals("0.0001", "1000", places=4),
    st.decimals("0.01", "10000", places=2),
    st.decimals("0", "20", places=2),
)
def test_a_simulated_buy_never_costs_more_than_approved(
    quantity: Decimal, price: Decimal, costs: Decimal
) -> None:
    order = replace(
        BUY,
        quantity=Quantity(quantity),
        limit_price=price,
        estimated_costs=eur(str(costs)),
        max_amount=eur(str(quantity * price + costs)),
    )
    execution = simulated_execution("p", order, NOW, "x")
    assert deviations(order, outcome_of(execution)) == ()
    movement = simulated_movement(execution, order, APPLE)
    assert -movement.cash_effect <= order.max_amount
    assert movement.quantity == order.quantity


def test_a_simulated_sale_brings_cash() -> None:
    movement = simulated_movement(simulated_execution("p", SELL, NOW, "x"), SELL, APPLE)
    assert movement.quantity == -SELL.quantity
    assert movement.amount == eur(str(SELL.quantity.value * SELL.limit_price))


def test_every_deviation_is_named() -> None:
    def found(order: Operation = BUY, **values: object) -> tuple[Deviation, ...]:
        return deviations(order, outcome_of(declared(order, **values)))

    size = BUY.quantity
    one = Quantity.of("0.000001")
    assert found() == ()
    assert found(quantity=size - one) == (Deviation.QUANTITY_BELOW,)
    assert Deviation.QUANTITY_ABOVE in found(quantity=size + one)
    assert Deviation.PRICE in found(price=LIMIT + STEP)
    assert found(price=LIMIT - STEP) == ()
    assert found(SELL, price=SELL.limit_price - STEP) == (Deviation.PRICE,)
    assert found(SELL, price=SELL.limit_price + STEP) == ()
    assert found(costs=BUY.max_amount) == (Deviation.AMOUNT,)
    assert found(executed_at=BUY.valid_until) == (Deviation.LATE,)
    assert found(executed_at=BUY.valid_until - timedelta(seconds=1)) == ()


@pytest.mark.parametrize(
    "wrong", [{"quantity": Quantity.of(0)}, {"price": Decimal(0)}, {"costs": eur("-1")}]
)
def test_impossible_executions_are_refused(wrong: dict[str, object]) -> None:
    with pytest.raises(InvalidValueError):
        declared(**wrong)


def test_partial_fills_add_up_to_the_worst_price() -> None:
    parts = [
        move(1, "TRADING/BUY", "1", "-100", fee="-1"),
        replace(move(2, "TRADING/BUY", "2", "-210"), price=Decimal("105.5")),
    ]
    outcome = outcome_of_movements(parts)
    assert (outcome.quantity, outcome.gross) == (Quantity.of(3), eur("310"))
    assert (outcome.worst_price, outcome.costs) == (Decimal("105.5"), eur("1"))
    assert outcome.first_at < outcome.last_at
    sales = [move(3, "TRADING/SELL", "-1", "90"), move(4, "TRADING/SELL", "-1", "80", tax="-2")]
    outcome = outcome_of_movements(sales)
    assert (outcome.worst_price, outcome.costs) == (Decimal(80), eur("2"))


def test_only_certain_cases_match_alone() -> None:
    good = trade(1)
    assert matched([expected()], [good]) == [("p-1", "t-1")]
    sale = trade(1, SELL)
    assert matched([expected(order=SELL)], [sale]) == [("p-1", "t-1")]
    for wrong in (
        trade(1, minutes=-5),
        trade(1, account="PEA"),
        trade(1, quantity=BUY.quantity + BUY.quantity),
        trade(1, minutes=60 * 24 * 365),  # après la validité, sans déclaration
        move(1, "CASH/DIVIDEND", "0", "1"),
        replace(trade(1), instrument=WORLD),
    ):
        assert matched([expected()], [wrong]) == []
    # Deux transactions, ou deux ordres possibles : l'utilisateur décide.
    assert matched([expected()], [good, trade(2)]) == []
    assert matched([expected(1), expected(2)], [good]) == []
    assert matched([expected(references=("x",))], [good]) == []
    assert matched([expected(is_closed=True)], [good]) == []


def test_a_declaration_guides_the_match() -> None:
    half = Quantity(BUY.quantity.value / 2)
    item = expected(execution=declared(quantity=half))
    late = trade(1, minutes=60 * 24 * 365, quantity=half)
    assert matched([item], [late, trade(2)]) == [("p-1", "t-1")]


def test_the_report_says_where_each_order_stands() -> None:
    def status(item: Expected, imported: int | None = None) -> Status:
        at = None if imported is None else NOW + timedelta(minutes=imported)
        return report([item], [good], at).items[0].status

    good = trade(1)
    placed = expected(execution=declared())
    assert status(expected()) is Status.TO_PLACE
    assert status(expected(state=State.EXPIRED)) is Status.NOT_PLACED
    assert status(placed) is Status.DECLARED
    assert status(placed, -1) is Status.DECLARED
    assert status(placed, 1) is Status.MISSING
    assert status(replace(placed, is_closed=True), 1) is Status.CLOSED
    assert status(replace(placed, references=(good.reference,)), 1) is Status.RECONCILED

    found = report([expected()], [good, trade(2, minutes=-9), trade(3, account="PEA")], None)
    assert found.items[0].candidates == (good,)
    assert [m.external_id for m in found.outside] == ["t-1", "t-3"]
    linked = report([replace(placed, references=(good.reference,))], [good], None)
    assert (linked.items[0].candidates, linked.outside) == ((), ())
    assert linked.items[0].outcome is not None
    assert linked.items[0].deviations == ()
    assert report([], [good], None).outside == ()
