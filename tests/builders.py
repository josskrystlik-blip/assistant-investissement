"""Fabrique de mouvements fictifs."""

from datetime import UTC, datetime, timedelta

from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument
from trading_assistant.portfolio.domain.movement import Category, Movement
from trading_assistant.shared.money import Money, Quantity

START = datetime(2026, 1, 1, tzinfo=UTC)
APPLE = Instrument(AssetClass.STOCK, "US0378331005", "Apple")
WORLD = Instrument(AssetClass.FUND, "IE00BK5BQT80", "FTSE All-World")
ETHER = Instrument(AssetClass.CRYPTO, "ETH", "Ethereum")


def eur(amount: str) -> Money:
    return Money.of(amount, "EUR")


def move(  # noqa: PLR0913
    number: int,
    kind: str,
    quantity: str = "0",
    amount: str = "0",
    *,
    fee: str = "0",
    tax: str = "0",
    instrument: Instrument | None = APPLE,
    account: str = "DEFAULT",
    cost: str | None = None,
    currency: str = "EUR",
) -> Movement:
    """`kind` s'écrit CATÉGORIE/TYPE ; le mouvement `number` a lieu `number` heures après START."""
    category, _, name = kind.partition("/")
    return Movement(
        external_id=f"t-{number}",
        occurred_at=START + timedelta(hours=number),
        account=account,
        category=Category(category),
        type=name,
        instrument=instrument,
        quantity=Quantity.of(quantity),
        amount=Money.of(amount, currency),
        fee=Money.of(fee, currency),
        tax=Money.of(tax, currency),
        declared_cost=None if cost is None else Money.of(cost, currency),
    )
