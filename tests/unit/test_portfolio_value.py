"""UNIT-013 : valorisation, répartition et performance."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from tests.builders import APPLE, ETHER, START, WORLD, eur, move
from trading_assistant.portfolio.domain.ledger import Qualification, rebuild
from trading_assistant.portfolio.domain.market import PriceHistory, checked_against_trades
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.domain.performance import (
    Performance,
    Scope,
    Unavailable,
    measure,
)
from trading_assistant.portfolio.domain.valuation import value_portfolio
from trading_assistant.shared.data_state import DataState

FIRST = START.date()


def prices(*closes: str, start: date = FIRST) -> PriceHistory:
    days = tuple(start + timedelta(days=i) for i in range(len(closes)))
    return PriceHistory("test:X", DataState.FRESH, days, tuple(map(Decimal, closes)))


def day(number: int, kind: str, *args: str, **options: object) -> Movement:
    """Mouvement du jour `number`, le jour 0 étant le premier."""
    return move(number * 24 + 1, kind, *args, **options)  # type: ignore[arg-type]


def result(  # noqa: PLR0913
    movements: list[Movement],
    histories: dict[str, PriceHistory],
    scope: Scope = Scope.TOTAL,
    *,
    last: int,
    start: date | None = None,
    answers: tuple[Qualification, ...] = (),
) -> Performance:
    found = measure(
        movements, answers, histories, scope, end=FIRST + timedelta(days=last), start=start
    )
    assert isinstance(found, Performance), found
    return found


def refusal(
    movements: list[Movement],
    histories: dict[str, PriceHistory],
    scope: Scope = Scope.TOTAL,
    *,
    last: int = 2,
    start: date | None = None,
) -> str:
    found = measure(movements, (), histories, scope, end=FIRST + timedelta(days=last), start=start)
    assert isinstance(found, Unavailable), found
    return " ".join(found.reasons)


def test_valuation() -> None:
    snapshot = rebuild(
        [
            day(0, "CASH/DEPOSIT", amount="1000", instrument=None),
            day(0, "TRADING/BUY", "2", "-200", fee="-1"),
            day(0, "DELIVERY/FREE_RECEIPT", "1", instrument=ETHER),
            day(0, "TRADING/BUY", "1", "-100", instrument=WORLD),
        ]
    )
    found = value_portfolio(snapshot, {"US0378331005": prices("100", "150.5"), "ETH": prices("99")})
    by_symbol = {item.position.instrument.symbol: item for item in found.positions}
    apple, ether, world = (by_symbol[i.symbol] for i in (APPLE, ETHER, WORLD))
    assert (apple.value, apple.gain, apple.price) == (eur("301"), eur("100"), Decimal("150.5"))
    assert apple.price_day == FIRST + timedelta(days=1)
    assert (ether.value, ether.gain) == (eur("99"), None)
    assert (world.value, world.state, world.weight) == (None, DataState.MISSING, None)
    assert found.cash == eur("699")
    assert found.total == eur("1099")
    assert found.unpriced == (WORLD.symbol,)
    assert not found.is_complete
    assert found.allocation == {
        "CASH": Decimal("0.6360"),
        "CRYPTO": Decimal("0.0901"),
        "STOCK": Decimal("0.2739"),
    }


def test_valuation_without_positive_total() -> None:
    snapshot = rebuild([day(0, "CASH/CARD_TRANSACTION", amount="-5", currency="USD")])
    found = value_portfolio(snapshot, {})
    assert found.allocation == {}
    assert found.unpriced == ("USD",)


def test_the_user_trades_reveal_a_wrong_listing() -> None:
    from dataclasses import replace  # noqa: PLC0415

    trade = replace(day(1, "TRADING/BUY", "1", "-100"), price=Decimal(100))
    good, bad = prices("90", "80", "500"), prices("90", "79", "500")
    assert checked_against_trades(APPLE.symbol, good, [trade]).state is DataState.FRESH
    assert checked_against_trades(APPLE.symbol, bad, [trade]).state is DataState.UNCERTAIN
    assert checked_against_trades("ETH", bad, [trade]).state is DataState.FRESH
    later = prices("1", start=FIRST + timedelta(days=5))
    assert checked_against_trades(APPLE.symbol, later, [trade]).state is DataState.FRESH


def test_deposits_and_withdrawals_are_not_performance() -> None:
    movements = [
        day(0, "CASH/DEPOSIT", amount="1000", instrument=None),
        day(0, "TRADING/BUY", "10", "-1000"),
        day(1, "CASH/DEPOSIT", amount="5000", instrument=None),
        day(2, "CASH/CARD_TRANSACTION", amount="-5000", instrument=None),
    ]
    found = result(movements, {APPLE.symbol: prices("100", "100", "110")}, last=2)
    assert (found.start_value, found.end_value) == (eur("0"), eur("1100"))
    assert (found.net_flows, found.gain) == (eur("1000"), eur("100"))
    # Le jour 2, 6 000 € étaient présents pour un gain de 100 €.
    assert found.time_weighted == Decimal("0.016667")
    assert found.annualised is found.money_weighted is None


def test_time_weighting_ignores_the_timing_of_deposits() -> None:
    history = {APPLE.symbol: prices("100", "110", "99", "99")}
    alone = [day(0, "TRADING/BUY", "1", "-100")]
    more = [*alone, day(1, "TRADING/BUY", "50", "-5500")]
    first = result(alone, history, Scope.INVESTED, last=3)
    second = result(more, history, Scope.INVESTED, last=3)
    assert first.time_weighted == Decimal("-0.010000")
    assert first.max_drawdown == Decimal("-0.100000")
    # L'achat au cours de clôture ne change ce jour-là que la base de calcul.
    assert second.max_drawdown == first.max_drawdown
    assert second.gain == eur("-551") + eur("10") - eur("0") + eur("-20") + eur("10")


def test_income_and_costs_count_in_the_result() -> None:
    movements = [
        day(0, "TRADING/BUY", "1", "-100", fee="-1"),
        day(1, "CASH/DIVIDEND", amount="4", tax="-1"),
        day(2, "TRADING/SELL", "-1", "100", fee="-1"),
    ]
    history = {APPLE.symbol: prices("100", "100", "100")}
    found = result(movements, history, Scope.INVESTED, last=2)
    assert found.gain == eur("1")
    assert found.end_value == eur("0")
    funded = [day(0, "CASH/DEPOSIT", amount="101", instrument=None), *movements]
    assert result(funded, history, last=2).gain == eur("1")


def test_interest_belongs_to_the_total_only() -> None:
    movements = [
        day(0, "CASH/DEPOSIT", amount="1000", instrument=None),
        day(1, "CASH/INTEREST_PAYMENT", amount="10", instrument=None),
    ]
    assert result(movements, {}, last=1).time_weighted == Decimal("0.01")
    assert result(movements, {}, Scope.INVESTED, last=1).gain == eur("0")


def test_transfers_between_own_accounts_cancel_out() -> None:
    movements = [
        day(0, "CASH/DEPOSIT", amount="100", instrument=None),
        day(1, "CASH/TRANSFER_OUT", amount="-100", instrument=None),
        day(1, "CASH/TRANSFER_IN", amount="100", instrument=None, account="PEA"),
    ]
    found = result(movements, {}, last=1)
    assert (found.time_weighted, found.net_flows) == (0, eur("100"))


def test_received_shares_are_a_gain_or_a_contribution() -> None:
    received = day(0, "DELIVERY/FREE_RECEIPT", "1")
    history = {APPLE.symbol: prices("100", "120")}
    gift = (Qualification(received.reference, eur("0")),)
    transfer = (Qualification(received.reference, eur("60")),)
    bought = day(0, "TRADING/BUY", "1", "-100")
    found = result([bought, received], history, Scope.INVESTED, last=1, answers=gift)
    assert found.gain == eur("140")
    found = result([bought, received], history, Scope.INVESTED, last=1, answers=transfer)
    assert (found.gain, found.net_flows) == (eur("40"), eur("200"))
    assert found.time_weighted == Decimal("0.2")
    assert "à qualifier" in refusal([received], history)


def test_split_and_isin_change_are_neutral() -> None:
    movements = [
        day(0, "TRADING/BUY", "1", "-100"),
        day(1, "CORPORATE_ACTION/SPLIT", "9"),
        day(2, "DELIVERY/MIGRATION", "-10"),
        day(2, "DELIVERY/MIGRATION", "10", instrument=WORLD),
    ]
    history = {APPLE.symbol: prices("100", "10"), WORLD.symbol: prices("1", "1", "11")}
    movements[3] = move(50, "DELIVERY/MIGRATION", "10", instrument=WORLD)
    found = result(movements, history, Scope.INVESTED, last=2)
    assert found.time_weighted == Decimal("0.1")


def test_a_year_gives_annual_rates() -> None:
    history = {
        APPLE.symbol: PriceHistory(
            "test:X",
            DataState.FRESH,
            tuple(FIRST + timedelta(days=i) for i in range(732)),
            tuple(Decimal(100) if i < 731 else Decimal(121) for i in range(732)),
        )
    }
    found = result([day(0, "TRADING/BUY", "1", "-100")], history, Scope.INVESTED, last=731)
    assert found.time_weighted == Decimal("0.21")
    assert found.annualised == pytest.approx(0.1, abs=0.001)
    assert found.money_weighted == pytest.approx(0.1, abs=0.001)
    idle = [day(0, "TRADING/BUY", "1", "-100"), day(1, "TRADING/SELL", "-1", "100")]
    assert result(idle, history, Scope.INVESTED, last=731).money_weighted is not None
    nothing = [day(0, "CASH/DEPOSIT", amount="5", instrument=None)]
    assert result(nothing, {}, Scope.INVESTED, last=731).money_weighted is None


def test_the_measure_starts_where_the_prices_start() -> None:
    movements = [day(0, "TRADING/BUY", "1", "-50")]
    history = {APPLE.symbol: prices("100", "110", start=FIRST + timedelta(days=3))}
    found = result(movements, history, Scope.INVESTED, last=4)
    assert found.start == FIRST + timedelta(days=3)
    assert found.time_weighted == Decimal("0.1")
    chosen = result(movements, history, Scope.INVESTED, last=4, start=found.start)
    assert chosen == found
    assert APPLE.symbol in refusal(movements, history, last=4, start=FIRST)


def test_no_measure_rather_than_a_wrong_one() -> None:
    bought = [day(0, "TRADING/BUY", "1", "-50")]
    assert "aucun mouvement" in refusal([], {})
    assert "devise" in refusal([day(0, "CASH/DEPOSIT", amount="1", currency="USD")], {})
    assert APPLE.symbol in refusal(bought, {})
    assert "cours manquants" in refusal(bought, {APPLE.symbol: prices("1")}, last=20)
    assert "période vide" in refusal(bought, {APPLE.symbol: prices("1", "1", "1")}, start=date.max)
    overdrawn = refusal(bought, {APPLE.symbol: prices("10", "10", "10")})
    assert "nulle ou négative" in overdrawn
