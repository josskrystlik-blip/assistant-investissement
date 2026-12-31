"""Exécution d'une proposition approuvée : simulée ici, ou constatée après coup dans la réalité.

Ce module ne sait pas passer d'ordre. Il enregistre un résultat et le compare à ce qui était
approuvé. Un écart ne bloque jamais l'enregistrement : la réalité doit pouvoir s'écrire.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from trading_assistant.portfolio.domain.instrument import Instrument
from trading_assistant.portfolio.domain.movement import ZERO_QUANTITY, Category, Movement
from trading_assistant.risk.domain.operation import CURRENCY, ZERO, Operation, Side
from trading_assistant.shared.errors import InvalidValueError
from trading_assistant.shared.money import MONEY_SCALE, Money, Quantity


class Evidence(StrEnum):
    SIMULATED = "SIMULATED"
    DECLARED = "DECLARED"  # l'utilisateur dit avoir passé l'ordre
    RECONCILED = "RECONCILED"  # retrouvée dans l'export sans déclaration


class Deviation(StrEnum):
    """Différence entre l'ordre approuvé et l'ordre passé."""

    QUANTITY_ABOVE = "QUANTITY_ABOVE"
    QUANTITY_BELOW = "QUANTITY_BELOW"
    PRICE = "PRICE"  # prix moins bon que la limite
    AMOUNT = "AMOUNT"  # montant maximum dépassé
    LATE = "LATE"  # après la fin de validité


@dataclass(frozen=True, slots=True)
class Execution:
    proposal_id: str
    evidence: Evidence
    quantity: Quantity
    price: Decimal
    costs: Money
    executed_at: datetime
    recorded_at: datetime
    actor: str

    def __post_init__(self) -> None:
        if self.quantity.value <= 0 or Quantity(self.price).value <= 0:
            raise InvalidValueError("quantité et prix positifs attendus")
        if self.costs < ZERO:
            raise InvalidValueError("les frais ne peuvent pas être négatifs")


@dataclass(frozen=True, slots=True)
class Outcome:
    """Ce qui a été obtenu, d'après la meilleure preuve disponible."""

    quantity: Quantity
    worst_price: Decimal
    gross: Money  # hors frais, toujours positif
    costs: Money
    first_at: datetime
    last_at: datetime


def gross_amount(quantity: Quantity, price: Decimal) -> Money:
    return Money.rounded(quantity.value * price, CURRENCY, MONEY_SCALE)


def outcome_of(execution: Execution) -> Outcome:
    return Outcome(
        execution.quantity,
        execution.price,
        gross_amount(execution.quantity, execution.price),
        execution.costs,
        execution.executed_at,
        execution.executed_at,
    )


def outcome_of_movements(movements: Sequence[Movement]) -> Outcome:
    """Additionne les transactions d'un même ordre, qui a pu s'exécuter en plusieurs fois."""
    is_buy = movements[0].quantity.value > 0
    quantity, gross, costs = ZERO_QUANTITY, ZERO, ZERO
    prices = []
    for item in movements:
        size = item.quantity if is_buy else -item.quantity
        amount = -item.amount if is_buy else item.amount
        quantity += size
        gross += amount
        costs -= item.fee + item.tax
        # Le prix de l'export évite l'erreur d'arrondi d'un montant au centime.
        prices.append(item.price or _unit_price(amount, size))
    times = [item.occurred_at for item in movements]
    worst = max(prices) if is_buy else min(prices)
    return Outcome(quantity, worst, gross, costs, min(times), max(times))


def _unit_price(amount: Money, quantity: Quantity) -> Decimal:
    return amount.amount / quantity.value


def deviations(order: Operation, outcome: Outcome) -> tuple[Deviation, ...]:
    is_buy = order.side is Side.BUY
    worse = (
        outcome.worst_price > order.limit_price
        if is_buy
        else outcome.worst_price < order.limit_price
    )
    checks = {
        Deviation.QUANTITY_ABOVE: order.quantity < outcome.quantity,
        Deviation.QUANTITY_BELOW: outcome.quantity < order.quantity,
        Deviation.PRICE: worse,
        Deviation.AMOUNT: is_buy and order.max_amount < outcome.gross + outcome.costs,
        Deviation.LATE: outcome.last_at >= order.valid_until,
    }
    return tuple(name for name, found in checks.items() if found)


def can_fill(order: Operation, last_close: Decimal) -> bool:
    """Un ordre limité ne passe que si le dernier cours connu respecte sa limite."""
    if order.side is Side.BUY:
        return last_close <= order.limit_price
    return last_close >= order.limit_price


def simulated_execution(proposal_id: str, order: Operation, now: datetime, actor: str) -> Execution:
    """Exécute au prix limite, le pire prix permis : la simulation ne flatte pas le résultat."""
    return Execution(
        proposal_id,
        Evidence.SIMULATED,
        order.quantity,
        order.limit_price,
        order.estimated_costs,
        now,
        now,
        actor,
    )


def simulated_movement(execution: Execution, order: Operation, instrument: Instrument) -> Movement:
    """Mouvement fictif, ajouté aux vrais seulement pour afficher le portefeuille simulé."""
    gross = gross_amount(execution.quantity, execution.price)
    is_buy = order.side is Side.BUY
    return Movement(
        external_id=f"simulation-{execution.proposal_id}",
        occurred_at=execution.executed_at,
        account=order.account,
        category=Category.TRADING,
        type=order.side.value,
        instrument=instrument,
        quantity=execution.quantity if is_buy else -execution.quantity,
        amount=-gross if is_buy else gross,
        fee=-execution.costs,
        tax=ZERO,
        # Sans prix : une simulation ne doit pas servir à juger la qualité d'un cours.
        price=None,
    )
