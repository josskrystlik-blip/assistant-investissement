"""UNIT-050 : résultat par instrument, frais, historique et repère, vérifiés à la main."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.builders import APPLE, ETHER, START, WORLD, eur, move
from trading_assistant.entrypoints.dashboard import wording
from trading_assistant.market_data.domain.benchmark import compare
from trading_assistant.market_data.domain.prices import Listing, PriceBar, PriceSeries
from trading_assistant.portfolio.domain.ledger import Qualification, rebuild
from trading_assistant.portfolio.domain.market import PriceHistory
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.domain.performance import (
    Performance,
    Scope,
    Unavailable,
    daily_values,
    measure,
)
from trading_assistant.portfolio.domain.results import (
    InstrumentResult,
    Results,
    costs_by_year,
    results,
)
from trading_assistant.portfolio.domain.valuation import value_portfolio
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.money import Money

FIRST = START.date()
ZERO = eur("0")


def prices(*closes: str) -> PriceHistory:
    days = tuple(FIRST + timedelta(days=i) for i in range(len(closes)))
    return PriceHistory("test:X", DataState.FRESH, days, tuple(map(Decimal, closes)))


def found(
    movements: list[Movement],
    histories: dict[str, PriceHistory],
    answers: tuple[Qualification, ...] = (),
) -> tuple[dict[str, InstrumentResult], Results]:
    snapshot = rebuild(movements, answers)
    answer = results(movements, snapshot, value_portfolio(snapshot, histories))
    return {item.instrument.symbol: item for item in answer.instruments}, answer


LIFE = [
    move(1, "CASH/DEPOSIT", amount="1000", instrument=None),
    move(2, "TRADING/BUY", "10", "-100", fee="-1"),
    move(30, "TRADING/SELL", "-4", "60", fee="-1", tax="-2"),
    move(31, "CASH/DIVIDEND", amount="5", tax="-1"),
    move(32, "CASH/INTEREST_PAYMENT", amount="3", instrument=None),
    move(33, "CASH/FEE", amount="-2", instrument=None),
]


def test_a_sale_a_dividend_and_what_remains() -> None:
    by_symbol, answer = found(LIFE, {APPLE.symbol: prices("10", "12", "12")})
    apple = by_symbol[APPLE.symbol]
    assert apple.is_held
    # Coût 101 pour dix titres : 40,40 partent avec les quatre vendus, 60,60 restent.
    assert apple.realised == eur("16.6")
    assert apple.unrealised == eur("11.4")
    assert apple.income == eur("4")
    assert apple.costs == eur("5")
    assert apple.total == eur("32")
    assert answer.other == eur("1")


def test_the_sum_of_the_results_is_the_gain_of_the_portfolio() -> None:
    """Deux calculs indépendants du même gain."""
    gift = move(3, "DELIVERY/FREE_RECEIPT", "1", instrument=ETHER)
    movements = [
        *LIFE,
        gift,
        move(5, "TRADING/BUY", "3", "-90", instrument=WORLD),
        move(40, "TRADING/SELL", "-3", "75", instrument=WORLD),
        move(41, "CORPORATE_ACTION/SPLIT", "6"),
    ]
    answers = (Qualification(gift.reference, ZERO),)
    histories = {
        APPLE.symbol: prices("10", "6", "7"),
        WORLD.symbol: prices("30", "25", "25"),
        ETHER.symbol: prices("50", "40", "45"),
    }
    by_symbol, answer = found(movements, histories, answers)
    total = answer.other
    assert total is not None
    for item in by_symbol.values():
        assert item.total is not None
        total += item.total
    whole = measure(movements, answers, histories, Scope.TOTAL, end=FIRST + timedelta(days=2))
    assert isinstance(whole, Performance)
    assert total == whole.gain
    assert not by_symbol[WORLD.symbol].is_held
    assert by_symbol[WORLD.symbol].total == eur("-15")


def test_an_unknown_part_makes_the_total_unknown() -> None:
    bought = move(1, "TRADING/BUY", "2", "-20")
    received = move(2, "DELIVERY/FREE_RECEIPT", "1", instrument=ETHER)
    by_symbol, _ = found([bought, received], {ETHER.symbol: prices("5")})
    apple, ether = by_symbol[APPLE.symbol], by_symbol[ETHER.symbol]
    assert (apple.unrealised, apple.realised, apple.total) == (None, ZERO, None)
    assert ether.total is None
    # Vendre un titre au coût inconnu donne un gain inconnu, jamais le prix entier.
    sold = move(3, "TRADING/SELL", "-1", "5", instrument=ETHER)
    assert found([received, sold], {})[0][ETHER.symbol].realised is None


def test_securities_that_leave_without_a_sale() -> None:
    bought = move(1, "TRADING/BUY", "2", "-20")
    given = move(2, "DELIVERY/DELIVERY_OUT", "-2")
    assert found([bought, given], {})[0][APPLE.symbol].total == ZERO
    ended = [
        move(2, "CORPORATE_ACTION/FINAL_MATURITY", "-2"),
        move(2, "CASH/FINAL_MATURITY", amount="21"),
    ]
    assert found([bought, *ended], {})[0][APPLE.symbol].total == eur("1")
    unclear = move(2, "CORPORATE_ACTION/MERGER", "-2")
    assert found([bought, unclear], {})[0][APPLE.symbol].realised is None


def test_another_currency_is_never_added_to_euros() -> None:
    dollars = move(1, "CASH/DIVIDEND", amount="5", currency="USD")
    by_symbol, answer = found([dollars], {})
    assert by_symbol[APPLE.symbol].income is None
    assert answer.other == ZERO
    (year,) = costs_by_year([dollars, *LIFE])
    assert year.ignored == 1


def test_costs_of_each_year() -> None:
    later = move(24 * 400, "TRADING/BUY", "1", "-50", fee="-1")
    tax = move(50, "CASH/TAX", amount="-7", instrument=None)
    first, second = costs_by_year([*LIFE, tax, later])
    assert (first.year, first.fees, first.taxes) == (2026, eur("4"), eur("10"))
    assert (first.traded, first.ignored) == (eur("160"), 0)
    assert (second.year, second.fees, second.traded) == (2027, eur("1"), eur("50"))
    assert costs_by_year([]) == ()


def test_daily_values_keep_their_gaps() -> None:
    movements = [
        move(1, "CASH/DEPOSIT", amount="100", instrument=None),
        move(25, "TRADING/BUY", "1", "-40"),
        move(73, "CASH/WITHDRAWAL", amount="-10", instrument=None),
    ]
    late = PriceHistory("t", DataState.FRESH, (FIRST + timedelta(days=2),), (Decimal(50),))
    days = daily_values(movements, (), {APPLE.symbol: late}, end=FIRST + timedelta(days=3))
    assert isinstance(days, tuple)
    assert [d.value for d in days] == [eur("100"), None, eur("110"), eur("100")]
    assert [d.contributed for d in days] == [eur("100")] * 3 + [eur("90")]


def test_a_transfer_without_price_makes_the_contributions_unknown() -> None:
    moved = move(1, "DELIVERY/DELIVERY_IN", "1", cost="40")
    late = PriceHistory("t", DataState.FRESH, (FIRST + timedelta(days=1),), (Decimal(50),))
    days = daily_values([moved], (), {APPLE.symbol: late}, end=FIRST + timedelta(days=1))
    assert isinstance(days, tuple)
    assert [(d.value, d.contributed) for d in days] == [(None, None), (eur("50"), None)]


def test_no_history_without_answers() -> None:
    received = move(1, "DELIVERY/FREE_RECEIPT", "1")
    refused = daily_values([received], (), {}, end=FIRST)
    assert isinstance(refused, Unavailable)
    assert refused.reasons == ("points à qualifier ouverts",)


def test_the_curve_starts_at_one_and_ends_at_the_result() -> None:
    bought = [move(1, "TRADING/BUY", "1", "-100")]
    histories = {APPLE.symbol: prices("100", "110", "99")}
    item = measure(bought, (), histories, Scope.INVESTED, end=FIRST + timedelta(days=2))
    assert isinstance(item, Performance)
    assert [str(level.normalize()) for _, level in item.curve] == ["1", "1", "1.1", "0.99"]
    assert item.curve[-1][1] - 1 == item.time_weighted
    later = item.since(FIRST + timedelta(days=1))
    assert later == ((item.curve[2][0], Decimal(1)), (item.curve[3][0], Decimal("0.9")))
    assert item.since(FIRST + timedelta(days=9)) == ()


def series(*bars: tuple[int, str, str]) -> PriceSeries:
    found = tuple(
        PriceBar(FIRST + timedelta(days=n), Decimal(close), split=Decimal(split))
        for n, close, split in bars
    )
    return PriceSeries(Listing("X", False, "test", "X"), found, None)


def test_benchmark_follows_splits_and_covers_the_period() -> None:
    listed = series((0, "90", "1"), (1, "100", "1"), (3, "55", "2"), (9, "60", "1"))
    answer = compare(listed, FIRST + timedelta(days=2), FIRST + timedelta(days=5))
    assert answer is not None
    assert answer.points == ((FIRST + timedelta(days=2), 1.0), (FIRST + timedelta(days=3), 1.1))
    assert answer.change == pytest.approx(0.1)


@pytest.mark.parametrize(("start", "end"), [(-1, 5), (12, 15), (0, 20)])
def test_benchmark_refuses_a_partial_period(start: int, end: int) -> None:
    listed = series((0, "90", "1"), (1, "100", "1"))
    assert compare(listed, FIRST + timedelta(days=start), FIRST + timedelta(days=end)) is None


def test_benchmark_without_price() -> None:
    assert compare(series(), FIRST, FIRST) is None


def test_values_are_written_in_french() -> None:
    assert wording.euros(eur("-1234.505")) == "\u22121\u202f234,50\u00a0€"
    assert wording.euros(eur("0.001"), sign=True) == "0,00\u00a0€"
    assert wording.euros(eur("5"), sign=True) == "+5,00\u00a0€"
    assert wording.euros(Money.of(1, "USD")) == "1,00\u00a0USD"
    assert wording.percent(Decimal("0.0849")) == "8,5\u00a0%"
    assert wording.percent(-0.5, sign=True) == "\u221250,0\u00a0%"
    assert wording.number(Decimal("0.0401")) == "0,0401"
    assert wording.day(date(2026, 4, 1)) == "01/04/2026"
    assert wording.moment_of("2026-04-01T12:00:00.000000Z") == "01/04/2026 12:00 UTC"
    for unknown in (wording.euros(None), wording.percent(None), wording.points(None)):
        assert unknown == wording.UNKNOWN
    assert wording.day_of(None) == wording.moment_of(None) == wording.UNKNOWN


def test_foreign_text_loses_its_markdown() -> None:
    assert wording.escape("![x](https://a.b) <b>") == (r"\!\[x\]\(https\://a\.b\) \<b\>")
