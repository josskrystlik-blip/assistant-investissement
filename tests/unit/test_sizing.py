"""UNIT-034 : la quantité calculée ne dépasse jamais la part visée."""

from dataclasses import replace
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.builders import eur
from tests.unit.test_risk import FACTS
from trading_assistant.decision.domain.sizing import Aim, size_order
from trading_assistant.risk.domain.operation import Side
from trading_assistant.risk.domain.rules import Holding
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import ProposalError
from trading_assistant.shared.money import Quantity

HELD = replace(
    FACTS,
    price=Decimal(50),
    price_state=DataState.FRESH,
    total=eur("1000"),
    holdings={"A": Holding("STOCK", eur("200"))},
    held=Quantity.of("4"),
    unpriced=(),
)


def aim(side: Side, target: str, limit: str = "50", asset_class: str = "STOCK") -> Aim:
    return Aim("A", asset_class, side, Decimal(target), Decimal(limit))


@pytest.mark.parametrize(
    ("wanted", "quantity", "amount"),
    [
        # Il manque 100 €, dont 1 € de frais : un seul titre entier à 50 €, pas 1,98.
        (aim(Side.BUY, "0.3"), "1", "51"),
        (aim(Side.BUY, "0.3", asset_class="CRYPTO"), "1.98", "100"),
        # Le plus haut des deux prix sert au calcul.
        (aim(Side.BUY, "0.3", "40", "CRYPTO"), "1.98", "80.2"),
        (aim(Side.BUY, "0.3", "60", "CRYPTO"), "1.65", "100"),
        (aim(Side.SELL, "0.11"), "1", "50"),
        (aim(Side.SELL, "0"), "4", "200"),
    ],
)
def test_sizes(wanted: Aim, quantity: str, amount: str) -> None:
    found = size_order(wanted, HELD)
    assert (str(found.quantity), found.max_amount) == (quantity, eur(amount))


def test_selling_everything_leaves_no_crypto_but_whole_shares_only() -> None:
    dust = replace(HELD, held=Quantity.of("4.000000001"))
    crypto = aim(Side.SELL, "0", asset_class="CRYPTO")
    assert str(size_order(crypto, dust).quantity) == "4.000000001"
    assert str(size_order(crypto, HELD).quantity) == "4"
    assert str(size_order(aim(Side.SELL, "0"), dust).quantity) == "4"


@pytest.mark.parametrize(
    ("wanted", "facts", "message"),
    [
        (aim(Side.BUY, "1.01"), HELD, "de 0 à 100"),
        (aim(Side.BUY, "0.3", "0"), HELD, "prix limite"),
        (aim(Side.BUY, "0.1"), HELD, "sens"),
        (aim(Side.SELL, "0.3"), HELD, "sens"),
        (aim(Side.BUY, "0.2"), HELD, "sens"),
        (aim(Side.BUY, "0.21"), HELD, "trop proche"),
        (aim(Side.SELL, "0"), replace(HELD, holdings={}, held=Quantity.of("0")), "trop proche"),
        (aim(Side.BUY, "0.3"), replace(HELD, price=None), "cours"),
        (aim(Side.BUY, "0.3"), replace(HELD, price_state=DataState.STALE), "cours STALE"),
        (aim(Side.BUY, "0.3"), replace(HELD, unpriced=("B",)), "valeur complète"),
        (aim(Side.BUY, "0.3"), replace(HELD, total=eur("0")), "valeur complète"),
    ],
)
def test_what_cannot_be_sized_is_refused(wanted: Aim, facts: object, message: str) -> None:
    with pytest.raises(ProposalError, match=message):
        size_order(wanted, facts)  # type: ignore[arg-type]


@given(
    target=st.decimals("0.2001", "1", places=4),
    limit=st.decimals("0.01", "900", places=4),
    price=st.decimals("0.01", "900", places=4),
    asset_class=st.sampled_from(["STOCK", "CRYPTO"]),
)
def test_a_purchase_never_exceeds_the_target(
    target: Decimal, limit: Decimal, price: Decimal, asset_class: str
) -> None:
    facts = replace(HELD, price=price)
    try:
        found = size_order(Aim("A", asset_class, Side.BUY, target, limit), facts)
    except ProposalError:
        return
    assert Decimal(200) + found.max_amount.amount <= target * 1000
    assert Decimal(200) + found.quantity.value * price <= target * 1000
