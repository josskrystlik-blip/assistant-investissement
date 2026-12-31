from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from trading_assistant.shared.errors import CurrencyMismatchError, InvalidValueError
from trading_assistant.shared.money import Money, Quantity, plain

amounts = st.decimals(min_value=-(10**10), max_value=10**10, places=8)
quantities = st.decimals(min_value=-(10**18), max_value=10**18, places=18)


@given(amounts, amounts, amounts)
def test_addition_is_exact_and_associative(a: Decimal, b: Decimal, c: Decimal) -> None:
    x, y, z = (Money.of(v, "EUR") for v in (a, b, c))
    assert (x + y) + z == x + (y + z)
    assert (x + y) - y == x


@given(quantities, quantities)
def test_quantity_round_trip(a: Decimal, b: Decimal) -> None:
    x, y = Quantity.of(a), Quantity.of(b)
    assert (x + y) - y == x
    assert Quantity.of(str(x)) == x
    assert (x <= y) == (a <= b)
    assert (x < y) == (a < b)


@pytest.mark.parametrize(
    "bad", [1.5, True, None, "NaN", "Infinity", "1e3", " 1", "1_000", "1,5", "", "٣", "1\n"]
)
def test_inexact_or_ambiguous_numbers_are_refused(bad: object) -> None:
    with pytest.raises(InvalidValueError):
        Money.of(bad, "EUR")  # type: ignore[arg-type]
    with pytest.raises(InvalidValueError):
        Quantity(bad)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad", [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")])
def test_non_finite_decimals_are_refused(bad: Decimal) -> None:
    with pytest.raises(InvalidValueError):
        Money.of(bad, "EUR")


def test_nothing_is_rounded_silently() -> None:
    with pytest.raises(InvalidValueError):
        Money.of("0.000000001", "EUR")
    with pytest.raises(InvalidValueError):
        Quantity.of("0.0000000000000000001")
    assert Money.rounded("2.345", "EUR") == Money.of("2.34", "EUR")
    assert Money.rounded("2.355", "EUR") == Money.of("2.36", "EUR")


def test_limits_match_the_sql_columns() -> None:
    assert Money.of("999999999999.99999999", "EUR")
    assert Quantity.of("99999999999999999999.999999999999999999")
    for bad in ("1000000000000", "1" + "0" * 200):
        with pytest.raises(InvalidValueError):
            Money.of(bad, "EUR")
        with pytest.raises(InvalidValueError):
            Money.rounded(bad, "EUR")
    with pytest.raises(InvalidValueError):
        Quantity.of("1" + "0" * 20)
    with pytest.raises(InvalidValueError):
        Money.of("999999999999", "EUR") + Money.of("1", "EUR")
    with pytest.raises(InvalidValueError):
        Money.rounded("1", "EUR", places=9)


def test_currencies_never_mix() -> None:
    euro, dollar = Money.of(1, "EUR"), Money.of(1, "USD")
    for operation in (
        lambda: euro + dollar,
        lambda: euro - dollar,
        lambda: euro < dollar,
        lambda: euro <= dollar,
    ):
        with pytest.raises(CurrencyMismatchError):
            operation()
    assert euro != dollar


@pytest.mark.parametrize("bad", ["eur", "EURO", "", "EUR\n", None])
def test_invalid_currency(bad: object) -> None:
    with pytest.raises(InvalidValueError):
        Money.of(1, bad)  # type: ignore[arg-type]


def test_order_and_text() -> None:
    assert Money.of(1, "EUR") < Money.of(2, "EUR")
    assert Money.of(2, "EUR") <= Money.of(2, "EUR")
    assert str(Money.of("10.50", "EUR")) == "10.5 EUR"
    assert str(Quantity.of("100")) == "100"
    assert str(Quantity.of("-0.0")) == "0"
    assert plain(Decimal("1E+3")) == "1000"
