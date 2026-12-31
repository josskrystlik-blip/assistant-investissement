"""Opération envisagée, telle que l'utilisateur devrait la saisir. Aucun code ne l'envoie."""

from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_UP, Context, Decimal, localcontext
from enum import StrEnum

from trading_assistant.shared.errors import InvalidValueError
from trading_assistant.shared.money import MONEY_SCALE, Money, Quantity

CURRENCY = "EUR"
ZERO = Money.of(0, CURRENCY)
_EXACT = Context(prec=100, rounding=ROUND_UP)


class Mode(StrEnum):
    PAPER = "PAPER"
    REAL = "REAL"


class Side(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


def notional(quantity: Quantity, price: Decimal) -> Money:
    """Quantité multipliée par le prix, arrondie vers le haut pour ne jamais sous-estimer."""
    with localcontext(_EXACT):
        return Money((quantity.value * price).quantize(Decimal(1).scaleb(-MONEY_SCALE)), CURRENCY)


@dataclass(frozen=True, slots=True)
class Operation:
    """Ordre à cours limité : sans limite, aucun montant maximum ne peut être garanti."""

    mode: Mode
    account: str
    symbol: str
    asset_class: str
    side: Side
    quantity: Quantity
    limit_price: Decimal
    # Achat : somme maximale à payer, frais compris. Vente : valeur de l'ordre au prix limite.
    max_amount: Money
    estimated_costs: Money
    valid_until: datetime

    def __post_init__(self) -> None:
        if self.quantity.value <= 0:
            raise InvalidValueError("la quantité doit être positive")
        # Quantity vérifie aussi que le prix tient dans sa colonne SQL sans être arrondi.
        if Quantity(self.limit_price).value <= 0:
            raise InvalidValueError("le prix limite doit être positif")
        if self.estimated_costs < ZERO:
            raise InvalidValueError("les frais ne peuvent pas être négatifs")
        needed = notional(self.quantity, self.limit_price)
        if self.side is Side.BUY:
            needed += self.estimated_costs
        if self.max_amount < needed:
            raise InvalidValueError(f"montant maximum insuffisant : il faut au moins {needed}")
