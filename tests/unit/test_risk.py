"""UNIT-030 à UNIT-033 : chaque règle sous, à et au-dessus de sa limite. Valeurs fictives."""

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.builders import eur
from trading_assistant.risk.adapters.profile_json import read_limits
from trading_assistant.risk.domain.operation import Mode, Operation, Side
from trading_assistant.risk.domain.profile import ProfileStatus, RiskLimits, RiskProfile
from trading_assistant.risk.domain.rules import (
    Facts,
    Holding,
    Outcome,
    RuleResult,
    Verdict,
    evaluate,
)
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import InvalidValueError, RiskProfileError
from trading_assistant.shared.money import Quantity

ROOT = Path(__file__).parents[2]
NOW = datetime(2026, 6, 1, 12, tzinfo=UTC)
HOUR = timedelta(hours=1)
BUY = Operation(
    mode=Mode.PAPER,
    account="DEFAULT",
    symbol="A",
    asset_class="STOCK",
    side=Side.BUY,
    quantity=Quantity.of("2"),
    limit_price=Decimal(50),
    max_amount=eur("101"),
    estimated_costs=eur("1"),
    valid_until=NOW + HOUR,
)
SELL = replace(BUY, side=Side.SELL)
LIMITS = RiskLimits(
    max_operation_amount=eur("1000"),
    max_instrument_weight=Decimal("0.9"),
    max_class_weights={"STOCK": Decimal("0.9"), "FUND": Decimal("0.9"), "CRYPTO": Decimal("0.9")},
    max_concentration=Decimal("0.9"),
    min_cash=eur("0"),
    max_drawdown=Decimal("0.5"),
    max_volatility=Decimal("0.5"),
    max_validity=HOUR,
    max_price_deviation=Decimal("0.5"),
    max_portfolio_age=HOUR,
)
# 1 000 € : A 100, B 200, C 50 et D 50 en actions et fonds, 600 en espèces.
FACTS = Facts(
    now=NOW,
    has_listing=True,
    price=Decimal(50),
    price_state=DataState.FRESH,
    volatility=Decimal("0.2"),
    drawdown=Decimal("0.1"),
    held=Quantity.of("2"),
    account_cash=eur("400"),
    total_cash=eur("600"),
    holdings={
        "A": Holding("STOCK", eur("100")),
        "B": Holding("STOCK", eur("200")),
        "C": Holding("FUND", eur("50")),
        "D": Holding("FUND", eur("50")),
    },
    total=eur("1000"),
    unpriced=(),
    doubtful=(),
    blockers=(),
    last_import_at=NOW - HOUR,
    pending=(),
)


def profile(status: ProfileStatus = ProfileStatus.PLACEHOLDER, **changes: object) -> RiskProfile:
    return RiskProfile(1, status, replace(LIMITS, **changes))  # type: ignore[arg-type]


def judge(
    operation: Operation = BUY, facts: Facts = FACTS, risk: RiskProfile | None = None
) -> Verdict:
    return evaluate(operation, risk or profile(), facts)


def rule(verdict: Verdict, name: str) -> RuleResult:
    (found,) = (result for result in verdict.results if result.rule == name)
    return found


def failed(verdict: Verdict) -> list[str]:
    return [result.rule for result in verdict.failures]


def test_every_rule_is_reported() -> None:
    verdict = judge()
    assert [result.rule for result in verdict.results] == [f"R-{i:02}" for i in range(14)]
    assert verdict.accepted
    assert judge(SELL).accepted


PENDING = replace(BUY, symbol="B", quantity=Quantity.of("1"), max_amount=eur("100"))


@pytest.mark.parametrize(
    ("name", "changes", "facts", "passed"),
    [
        ("R-01", {"max_operation_amount": eur("101.01")}, {}, True),
        ("R-01", {"max_operation_amount": eur("101")}, {}, True),
        ("R-01", {"max_operation_amount": eur("100.99")}, {}, False),
        # A : 100 + 101 sur 1 000
        ("R-02", {"max_instrument_weight": Decimal("0.2011")}, {}, True),
        ("R-02", {"max_instrument_weight": Decimal("0.201")}, {}, True),
        ("R-02", {"max_instrument_weight": Decimal("0.2009")}, {}, False),
        # Actions : 100 + 200 + 101
        ("R-03", {"max_class_weights": {"STOCK": Decimal("0.402")}}, {}, True),
        ("R-03", {"max_class_weights": {"STOCK": Decimal("0.401")}}, {}, True),
        ("R-03", {"max_class_weights": {"STOCK": Decimal("0.4")}}, {}, False),
        ("R-03", {"max_class_weights": {"STOCK": Decimal("0.5")}}, {"pending": (PENDING,)}, False),
        ("R-03", {"max_class_weights": {"FUND": Decimal(1)}}, {}, False),
        # A 201, B 200, C 50
        ("R-04", {"max_concentration": Decimal("0.452")}, {}, True),
        ("R-04", {"max_concentration": Decimal("0.451")}, {}, True),
        ("R-04", {"max_concentration": Decimal("0.45")}, {}, False),
        ("R-04", {"max_concentration": Decimal("0.451")}, {"pending": (PENDING,)}, False),
        # 600 - 101
        ("R-05", {"min_cash": eur("498")}, {}, True),
        ("R-05", {"min_cash": eur("499")}, {}, True),
        ("R-05", {"min_cash": eur("499.01")}, {}, False),
        ("R-05", {"min_cash": eur("499")}, {"pending": (PENDING,)}, False),
        ("R-05", {}, {"account_cash": eur("101")}, True),
        ("R-05", {}, {"account_cash": eur("100.99")}, False),
        ("R-05", {}, {"account_cash": eur("200"), "pending": (PENDING,)}, False),
        ("R-06", {"max_drawdown": Decimal("0.11")}, {}, True),
        ("R-06", {"max_drawdown": Decimal("0.1")}, {}, True),
        ("R-06", {"max_drawdown": Decimal("0.0999")}, {}, False),
        ("R-06", {}, {"drawdown": None}, False),
        ("R-07", {"max_volatility": Decimal("0.21")}, {}, True),
        ("R-07", {"max_volatility": Decimal("0.2")}, {}, True),
        ("R-07", {"max_volatility": Decimal("0.1999")}, {}, False),
        ("R-07", {}, {"volatility": None}, False),
        ("R-08", {"max_validity": HOUR + timedelta(minutes=1)}, {}, True),
        ("R-08", {"max_validity": HOUR}, {}, True),
        ("R-08", {"max_validity": HOUR - timedelta(minutes=1)}, {}, False),
        ("R-08", {}, {"now": NOW + HOUR}, False),
        ("R-10", {}, {"price_state": DataState.STALE}, False),
        ("R-10", {}, {"price_state": DataState.UNCERTAIN}, False),
        ("R-10", {}, {"price": None, "price_state": DataState.MISSING}, False),
        ("R-10", {}, {"unpriced": ("B",)}, False),
        ("R-10", {}, {"doubtful": ("B",), "blockers": ("OPEN_ISSUES",)}, True),
        ("R-11", {"max_price_deviation": Decimal("0.25")}, {"price": Decimal(39)}, False),
        ("R-11", {"max_price_deviation": Decimal("0.25")}, {"price": Decimal(40)}, True),
        ("R-11", {"max_price_deviation": Decimal("0.25")}, {"price": Decimal(41)}, True),
        ("R-11", {"max_price_deviation": Decimal("0.25")}, {"price": Decimal(67)}, False),
        ("R-11", {}, {"price": None}, False),
        ("R-12", {}, {"has_listing": False}, False),
        ("R-13", {}, {"pending": (BUY,)}, False),
        ("R-13", {}, {"pending": (SELL, PENDING)}, True),
    ],
)
def test_each_limit(
    name: str, changes: dict[str, object], facts: dict[str, object], passed: bool
) -> None:
    result = rule(judge(facts=replace(FACTS, **facts), risk=profile(**changes)), name)  # type: ignore[arg-type]
    assert result.outcome is (Outcome.PASSED if passed else Outcome.FAILED), result


@pytest.mark.parametrize("facts", [{"unpriced": ("B",)}, {"total": eur("0")}])
def test_a_share_that_cannot_be_checked_is_refused(facts: dict[str, object]) -> None:
    verdict = judge(facts=replace(FACTS, **facts))  # type: ignore[arg-type]
    assert {"R-02", "R-03", "R-04"} <= set(failed(verdict))


@pytest.mark.parametrize(
    ("held", "pending", "passed"),
    [
        ("2.1", (), True),
        ("2", (), True),
        ("1.9", (), False),
        ("4", (SELL,), True),
        ("3.9", (SELL,), False),
        ("2", (replace(SELL, account="PEA"), replace(SELL, symbol="B"), BUY), True),
    ],
)
def test_only_free_shares_can_be_sold(
    held: str, pending: tuple[Operation, ...], passed: bool
) -> None:
    facts = replace(FACTS, held=Quantity.of(held), pending=pending)
    assert (rule(judge(SELL, facts), "R-09").outcome is Outcome.PASSED) is passed


def test_a_sale_is_never_blocked_for_reducing_risk() -> None:
    strict = profile(
        max_instrument_weight=Decimal(0),
        max_class_weights={"STOCK": Decimal(0)},
        max_concentration=Decimal(0),
        min_cash=eur("10000"),
        max_drawdown=Decimal(0),
        max_volatility=Decimal(0),
    )
    verdict = judge(SELL, risk=strict)
    assert verdict.accepted
    assert rule(verdict, "R-06").outcome is Outcome.NOT_APPLICABLE
    assert failed(judge(risk=strict)) == ["R-02", "R-03", "R-04", "R-05", "R-06", "R-07"]


REAL = replace(BUY, mode=Mode.REAL)


def test_real_mode_needs_a_confirmed_profile_and_a_checked_portfolio() -> None:
    confirmed = profile(ProfileStatus.CONFIRMED)
    assert failed(judge(REAL)) == ["R-00"]
    assert judge(REAL, risk=confirmed).accepted
    recent = replace(FACTS, last_import_at=NOW - HOUR + timedelta(seconds=1))
    assert judge(REAL, recent, confirmed).accepted
    for facts in (
        {"doubtful": ("B",)},
        {"blockers": ("CONTROL_MISSING",)},
        {"last_import_at": None},
        {"last_import_at": NOW - HOUR - timedelta(seconds=1)},
    ):
        assert failed(judge(REAL, replace(FACTS, **facts), confirmed)) == ["R-10"]  # type: ignore[arg-type]


def test_an_unset_limit_refuses_even_a_sale() -> None:
    empty = RiskProfile(1, ProfileStatus.PLACEHOLDER, RiskLimits())
    expected = [f"R-{i:02}" for i in (1, 2, 3, 4, 5, 6, 7, 8, 10, 11)]
    assert failed(judge(risk=empty)) == expected
    assert failed(judge(SELL, risk=empty)) == expected
    assert len(empty.limits.missing) == 12


def test_unsupported_classes_are_refused() -> None:
    assert "R-12" in failed(judge(replace(BUY, asset_class="DERIVATIVE")))


amounts = st.decimals(min_value=0, max_value=10_000, places=2)


@given(amounts, amounts, amounts, st.decimals(min_value=0, max_value=1, places=4))
def test_no_accepted_purchase_breaks_a_limit(
    maximum: Decimal, held: Decimal, cash: Decimal, weight: Decimal
) -> None:
    operation = replace(BUY, max_amount=eur(str(maximum + 101)))
    facts = replace(
        FACTS,
        holdings={"A": Holding("STOCK", eur(str(held)))},
        account_cash=eur(str(cash)),
        total_cash=eur(str(cash)),
        total=eur(str(held + cash)),
    )
    risk = profile(max_operation_amount=eur("5000"), max_instrument_weight=weight)
    if judge(operation, facts, risk).accepted:
        spent = maximum + 101
        assert spent <= 5000
        assert spent <= cash
        assert held + spent <= weight * (held + cash)


@pytest.mark.parametrize(
    "changes",
    [
        {"quantity": Quantity.of("0")},
        {"quantity": Quantity.of("-1")},
        {"limit_price": Decimal(0)},
        {"limit_price": Decimal("NaN")},
        {"estimated_costs": eur("-1")},
        {"max_amount": eur("100.99")},
    ],
)
def test_an_incoherent_order_does_not_exist(changes: dict[str, object]) -> None:
    with pytest.raises(InvalidValueError):
        replace(BUY, **changes)  # type: ignore[arg-type]


def test_the_needed_amount_is_rounded_up() -> None:
    tiny = {"quantity": Quantity.of("0.000000001"), "limit_price": Decimal("1.1")}
    with pytest.raises(InvalidValueError, match=r"0\.00000001 EUR"):
        replace(SELL, **tiny, max_amount=eur("0"))  # type: ignore[arg-type]


def test_profiles_are_read_strictly() -> None:
    content = (ROOT / "tests/fixtures/profil-fictif.json").read_text(encoding="utf-8")
    limits = read_limits(content)
    assert limits.missing == ()
    assert read_limits(json.dumps(limits.as_json())) == limits
    values = json.loads(content)
    for key, bad in (
        ("max_operation_amount", 100.5),
        ("max_operation_amount", "-1"),
        ("min_cash", "1e3"),
        ("max_validity_minutes", 0),
        ("max_validity_minutes", "60"),
        ("inconnu", "1"),
    ):
        with pytest.raises(RiskProfileError, match=key):
            read_limits(json.dumps(values | {key: bad}))
    for key, wrong in (
        ("max_instrument_weight", "25"),
        ("max_instrument_weight", "0.12345"),
        ("max_class_weights", {"STOCK": "2"}),
        ("max_class_weights", {"BOND": "0.1"}),
    ):
        with pytest.raises(InvalidValueError, match=key):
            read_limits(json.dumps(values | {key: wrong}))
    with pytest.raises(RiskProfileError, match="document"):
        read_limits("{")
    for changes in (
        {"min_cash": eur("-1")},
        {"max_validity": timedelta(0)},
        {"max_drawdown": Decimal(-1)},
    ):
        with pytest.raises(InvalidValueError):
            RiskLimits(**changes)  # type: ignore[arg-type]


def test_the_delivered_template_suggests_no_value() -> None:
    template = (ROOT / "deploy/risk-profile.example.json").read_text(encoding="utf-8")
    assert read_limits(template) == RiskLimits()
    assert read_limits(json.dumps(RiskLimits().as_json())) == RiskLimits()
