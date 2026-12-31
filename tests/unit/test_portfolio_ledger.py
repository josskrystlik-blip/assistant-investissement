"""UNIT-011 et UNIT-012 : positions, prix de revient, espèces, points à qualifier."""

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.builders import APPLE, ETHER, START, WORLD, eur, move
from trading_assistant.portfolio.domain.control import (
    Blocker,
    ControlBalance,
    Discrepancy,
    blockers,
    compare,
)
from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument, is_isin
from trading_assistant.portfolio.domain.ledger import (
    IssueCode,
    Position,
    Qualification,
    Snapshot,
    rebuild,
)
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.shared.errors import CurrencyMismatchError, InvalidValueError, LedgerError
from trading_assistant.shared.money import Quantity


def only(snapshot: Snapshot) -> Position:
    (position,) = snapshot.positions
    return position


def cash(snapshot: Snapshot) -> dict[str, str]:
    return {balance.account: str(balance.balance) for balance in snapshot.cash}


def test_average_cost_includes_buying_charges() -> None:
    history = [
        move(1, "TRADING/BUY", "2", "-200", fee="-1", tax="-0.60"),
        move(2, "TRADING/BUY", "1", "-130", fee="-1"),
        move(3, "TRADING/SELL", "-1.5", "180", fee="-1", tax="-4"),
    ]
    snapshot = rebuild(history)
    assert only(snapshot).quantity == Quantity.of("1.5")
    assert only(snapshot).cost == eur("166.30")
    assert cash(snapshot) == {"DEFAULT": "-157.6 EUR"}
    assert snapshot.issues == ()


def test_a_full_sale_leaves_nothing_and_the_next_buy_starts_afresh() -> None:
    thirds = [
        move(1, "TRADING/BUY", "3", "-100"),
        move(2, "TRADING/SELL", "-1", "1"),
        move(3, "TRADING/SELL", "-2", "1"),
    ]
    assert rebuild(thirds).positions == ()
    assert only(rebuild([*thirds, move(4, "TRADING/BUY", "1", "-7")])).cost == eur("7")


def test_split_keeps_the_total_cost() -> None:
    snapshot = rebuild(
        [
            move(1, "TRADING/BUY", "0.045566", "-40"),
            move(2, "CORPORATE_ACTION/SPLIT", "0.410094"),
        ]
    )
    assert only(snapshot).quantity == Quantity.of("0.45566")
    assert only(snapshot).cost == eur("40")


def test_isin_change_moves_quantity_and_cost_once() -> None:
    history = [
        move(1, "TRADING/BUY", "10", "-50"),
        move(2, "DELIVERY/MIGRATION", "10", instrument=WORLD),
        move(3, "DELIVERY/MIGRATION", "-10"),
    ]
    snapshot = rebuild(history)
    assert only(snapshot) == Position("DEFAULT", WORLD, Quantity.of("10"), eur("50"))
    assert snapshot.issues == ()


def test_ambiguous_migrations_are_not_guessed() -> None:
    history = [
        move(1, "TRADING/BUY", "10", "-50"),
        move(2, "DELIVERY/MIGRATION", "-10"),
        move(3, "DELIVERY/MIGRATION", "4", instrument=WORLD),
        move(4, "DELIVERY/MIGRATION", "6", instrument=ETHER),
    ]
    snapshot = rebuild(history)
    assert [position.cost for position in snapshot.positions] == [None, None]
    assert [issue.code for issue in snapshot.issues] == [
        IssueCode.UNCONFIRMED_EFFECT,
        IssueCode.COST_UNKNOWN,
        IssueCode.COST_UNKNOWN,
    ]


def test_an_unknown_cost_stays_unknown_until_the_user_answers() -> None:
    bought = move(1, "TRADING/BUY", "1", "-100", instrument=ETHER)
    received = move(2, "DELIVERY/FREE_RECEIPT", "0.5", instrument=ETHER)
    sold = move(3, "TRADING/SELL", "-0.5", "60", instrument=ETHER)
    snapshot = rebuild([bought, received, sold])
    assert only(snapshot).quantity == Quantity.of("1")
    assert only(snapshot).cost is None
    assert [issue.code for issue in snapshot.issues] == [IssueCode.COST_UNKNOWN]

    answered = rebuild([bought, received, sold], [Qualification(received.reference, eur("20.00"))])
    assert only(answered).cost == eur("80")
    assert answered.issues == ()


def test_buying_more_does_not_hide_an_unknown_cost() -> None:
    received = move(1, "DELIVERY/FREE_RECEIPT", "1", instrument=ETHER)
    assert (
        only(rebuild([received, move(2, "TRADING/BUY", "1", "-9", instrument=ETHER)])).cost is None
    )


def test_a_declared_cost_needs_no_question() -> None:
    snapshot = rebuild([move(1, "DELIVERY/DELIVERY_IN", "2", cost="0")])
    assert only(snapshot).cost == eur("0")
    assert snapshot.issues == ()


@pytest.mark.parametrize(
    ("kind", "quantity", "amount", "code"),
    [
        ("CASH/TYPE_INCONNU", "0", "-10", IssueCode.UNCONFIRMED_EFFECT),
        ("CASH/PRIVATE_MARKET_BUY", "0", "-10", IssueCode.UNCONFIRMED_EFFECT),
        ("TRADING/BUY_CANCELLED", "-1", "10", IssueCode.UNCONFIRMED_EFFECT),
        ("CORPORATE_ACTION/SPIN_OFF", "1", "0", IssueCode.COST_UNKNOWN),
        ("CORPORATE_ACTION/WRITE_OFF", "-1", "0", IssueCode.UNCONFIRMED_EFFECT),
    ],
)
def test_unknown_types_count_but_ask_for_an_answer(
    kind: str, quantity: str, amount: str, code: IssueCode
) -> None:
    unknown = move(2, kind, quantity, amount)
    snapshot = rebuild([move(1, "TRADING/BUY", "5", "-50"), unknown])
    assert [(issue.code, issue.movement) for issue in snapshot.issues] == [(code, unknown)]
    assert only(snapshot).quantity == Quantity.of("5") + Quantity.of(quantity)
    assert snapshot.cash[0].balance == eur("-50") + eur(amount)


def test_a_reversed_dividend_cancels_out() -> None:
    snapshot = rebuild(
        [
            move(1, "CASH/DIVIDEND", amount="29.58", tax="-7.56"),
            move(2, "CASH/DIVIDEND", amount="-29.58", tax="7.56"),
            move(3, "CASH/DIVIDEND", amount="29.58", tax="-7.80"),
        ]
    )
    assert cash(snapshot) == {"DEFAULT": "21.78 EUR"}


def test_accounts_and_currencies_are_separate() -> None:
    snapshot = rebuild(
        [
            move(1, "CASH/DEPOSIT", amount="10"),
            move(2, "CASH/DEPOSIT", amount="20", account="PEA"),
            move(3, "CASH/DEPOSIT", amount="5", currency="USD"),
            move(4, "TRADING/BUY", "1", "-1", account="PEA"),
            move(5, "TRADING/BUY", "2", "-2"),
        ]
    )
    assert [(c.account, str(c.balance)) for c in snapshot.cash] == [
        ("DEFAULT", "8 EUR"),
        ("DEFAULT", "5 USD"),
        ("PEA", "19 EUR"),
    ]
    assert [(p.account, str(p.quantity)) for p in snapshot.positions] == [
        ("DEFAULT", "2"),
        ("PEA", "1"),
    ]


@pytest.mark.parametrize(
    ("history", "message"),
    [
        ([move(1, "TRADING/SELL", "-1", "5")], "ouverture du compte"),
        ([move(1, "CORPORATE_ACTION/SPLIT", "1")], "sans position"),
        (
            [move(1, "TRADING/BUY", "1", "-5"), move(2, "CORPORATE_ACTION/SPLIT", "-1")],
            "sans position",
        ),
        (
            [
                move(1, "TRADING/BUY", "1", "-5"),
                move(
                    2,
                    "TRADING/BUY",
                    "1",
                    "-5",
                    instrument=Instrument(AssetClass.FUND, APPLE.symbol, "Apple"),
                ),
            ],
            "contradictoire",
        ),
    ],
)
def test_an_impossible_history_is_refused(history: list[Movement], message: str) -> None:
    with pytest.raises(LedgerError, match=message):
        rebuild(history)


def test_a_position_never_mixes_two_currencies() -> None:
    with pytest.raises(CurrencyMismatchError):
        rebuild(
            [
                move(1, "TRADING/BUY", "1", "-5"),
                move(2, "TRADING/BUY", "1", "-5", currency="USD"),
            ]
        )


units = st.decimals("0.000001", "1000", places=6)


@given(st.lists(st.tuples(units, units, units), min_size=1, max_size=12), st.randoms())
def test_the_result_never_depends_on_the_file_order(
    rows: list[tuple[Decimal, Decimal, Decimal]], random: object
) -> None:
    history = []
    for number, (quantity, amount, sold) in enumerate(rows):
        history.append(move(2 * number, "TRADING/BUY", str(quantity), str(-amount)))
        part = min(quantity, sold)
        history.append(move(2 * number + 1, "TRADING/SELL", str(-part), str(amount)))
    snapshot = rebuild(history)
    shuffled = list(history)
    random.shuffle(shuffled)  # type: ignore[attr-defined]
    assert rebuild(shuffled) == snapshot
    left = sum((q - min(q, s) for q, _, s in rows), Decimal(0))
    assert sum((p.quantity.value for p in snapshot.positions), Decimal(0)) == left
    assert all(p.cost is not None and p.cost.amount >= 0 for p in snapshot.positions)
    assert cash(snapshot) == {} or snapshot.cash[0].balance == eur("0")


def test_entries_come_first_at_the_same_instant() -> None:
    sale = move(1, "TRADING/SELL", "-1", "5")
    purchase = replace(move(2, "TRADING/BUY", "1", "-5"), occurred_at=sale.occurred_at)
    assert rebuild([sale, purchase]).positions == ()


@pytest.mark.parametrize(
    ("kind", "quantity", "amount", "options"),
    [
        ("TRADING/BUY", "-1", "-5", {}),
        ("TRADING/BUY", "1", "5", {}),
        ("TRADING/SELL", "1", "5", {}),
        ("TRADING/SELL", "-1", "-5", {}),
        ("TRADING/BUY", "1", "-5", {"instrument": None}),
        ("CORPORATE_ACTION/FINAL_MATURITY", "1", "0", {}),
        ("CORPORATE_ACTION/SPLIT", "0", "0", {}),
        ("CORPORATE_ACTION/SPLIT", "1", "5", {}),
        ("DELIVERY/FREE_RECEIPT", "-1", "0", {}),
        ("DELIVERY/FREE_RECEIPT", "1", "0", {"fee": "-1"}),
        ("DELIVERY/DELIVERY_IN", "1", "0", {"cost": "-1"}),
        ("TRADING/BUY", "1", "-5", {"cost": "5"}),
        ("CASH/DIVIDEND", "1", "5", {}),
        ("CASH/type minuscule", "0", "5", {}),
        ("CASH/DIVIDEND", "0", "5", {"account": "é"}),
    ],
)
def test_incoherent_movements_are_refused(
    kind: str, quantity: str, amount: str, options: dict[str, object]
) -> None:
    with pytest.raises(InvalidValueError):
        move(1, kind, quantity, amount, **options)  # type: ignore[arg-type]


def test_other_movement_guards() -> None:
    valid = move(1, "CASH/DIVIDEND", amount="5")
    with pytest.raises(CurrencyMismatchError):
        replace(valid, fee=eur("0").rounded("1", "USD"))
    with pytest.raises(InvalidValueError):
        replace(valid, external_id="a b")
    with pytest.raises(InvalidValueError):
        replace(valid, occurred_at=datetime(2026, 1, 1))  # noqa: DTZ001


def test_instruments() -> None:
    assert is_isin("US0378331005")
    assert not is_isin("US0378331006")
    assert not is_isin("us0378331005")
    assert Instrument(AssetClass.CRYPTO, "ETH", "Ancien nom") == ETHER
    for asset_class, symbol, name in (
        (AssetClass.STOCK, "ETH", "x"),
        (AssetClass.CRYPTO, "eth", "x"),
        (AssetClass.CRYPTO, "ETH", "\x1b[31m"),
        (AssetClass.CRYPTO, "ETH", "x" * 201),
    ):
        with pytest.raises(InvalidValueError):
            Instrument(asset_class, symbol, name)


HISTORY = [
    move(1, "CASH/DEPOSIT", amount="100", instrument=None),
    move(2, "TRADING/BUY", "1", "-40"),
]


def control(cash_amount: str = "60", hours: int = 3, **quantities: str) -> ControlBalance:
    held = {symbol: Quantity.of(value) for symbol, value in quantities.items()}
    return ControlBalance("DEFAULT", START + timedelta(hours=hours), eur(cash_amount), held)


def test_control_has_no_tolerance_and_sees_both_sides() -> None:
    assert compare(control(US0378331005="1"), HISTORY) == ()
    assert compare(control("60.01", US0378331005="1.000001", ETH="2"), HISTORY) == (
        Discrepancy("DEFAULT", "ETH", "2", "0"),
        Discrepancy("DEFAULT", "US0378331005", "1.000001", "1"),
        Discrepancy("DEFAULT", "EUR", "60.01 EUR", "60 EUR"),
    )
    foreign = [*HISTORY, move(3, "CASH/DEPOSIT", amount="1", currency="USD")]
    assert compare(control(US0378331005="1"), foreign) == (
        Discrepancy("DEFAULT", "USD", "0 USD", "1 USD"),
    )
    assert compare(control("0", hours=0), HISTORY) == ()


def test_blockers() -> None:
    good = control(US0378331005="1")
    assert blockers([], [], []) == (Blocker.NO_MOVEMENT,)
    assert blockers(HISTORY, [], []) == (Blocker.CONTROL_MISSING,)
    assert blockers(HISTORY, [], [good]) == ()
    assert blockers(HISTORY, [], [good, control("1")]) == (Blocker.CONTROL_MISMATCH,)
    assert blockers(HISTORY, [], [control("1"), good]) == ()
    later = [*HISTORY, move(9, "CASH/INCONNU", amount="1")]
    assert blockers(later, [], [good]) == (Blocker.CONTROL_OUTDATED, Blocker.OPEN_ISSUES)
    pea = [*HISTORY, move(1, "CASH/DEPOSIT", amount="1", account="PEA")]
    assert blockers(pea, [], [good]) == (Blocker.CONTROL_MISSING,)
