"""Quantité d'un ordre à partir de la part visée du portefeuille.

Un agent ne voit que des pourcentages : il donne la part visée, ce code calcule la quantité et le
montant, et seul l'utilisateur les voit, dans la console. Règle provisoire, voir ADR-041.
"""

from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_DOWN, Context, Decimal, localcontext

from trading_assistant.risk.domain.operation import CURRENCY, ZERO, Side, notional
from trading_assistant.risk.domain.rules import Facts
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import ProposalError
from trading_assistant.shared.money import Money, Quantity

# Forfait par ordre visible dans les exports. Estimation : l'application affiche le montant exact.
ORDER_COSTS = Money.of(1, CURRENCY)
# Trade Republic refuse les fractions de titre dans un ordre à cours limité.
_WHOLE = Decimal(1)
_CRYPTO_STEP = Decimal("0.000001")
_CENT = Decimal("0.01")
_EXACT = Context(prec=100)


@dataclass(frozen=True, slots=True)
class Size:
    quantity: Quantity
    max_amount: Money


@dataclass(frozen=True, slots=True)
class Aim:
    symbol: str
    asset_class: str
    side: Side
    target_weight: Decimal  # part de l'actif après l'ordre, tous comptes confondus
    limit_price: Decimal


def size_order(aim: Aim, facts: Facts) -> Size:
    """Ne dépasse jamais la part visée : l'arrondi se fait toujours vers un ordre plus petit."""
    if not 0 <= aim.target_weight <= 1:
        raise ProposalError("la part visée va de 0 à 100 %")
    if aim.limit_price <= 0:
        raise ProposalError("le prix limite doit être positif")
    if facts.price is None or facts.price_state is not DataState.FRESH:
        raise ProposalError(f"part non calculable : cours {facts.price_state.value}")
    if facts.unpriced or facts.total <= ZERO:
        raise ProposalError("part non calculable : portefeuille sans valeur complète")
    holding = facts.holdings.get(aim.symbol)
    step = _CRYPTO_STEP if aim.asset_class == "CRYPTO" else _WHOLE
    with localcontext(_EXACT):
        held = holding.value.amount if holding else Decimal(0)
        gap = aim.target_weight * facts.total.amount - held
        if (gap > 0) is not (aim.side is Side.BUY):
            raise ProposalError("la part visée ne correspond pas au sens de l'ordre")
        if aim.side is Side.BUY:
            # Frais compris, au centime inférieur et au plus haut des deux prix.
            budget = gap.quantize(_CENT, ROUND_DOWN) - ORDER_COSTS.amount
            raw = budget / max(aim.limit_price, facts.price)
        elif aim.target_weight == 0:
            raw = facts.held.value
            step = min(step, _smallest_unit(aim, raw))
        else:
            raw = -gap / facts.price
        quantity = (raw / step).to_integral_value(ROUND_DOWN) * step
        if quantity <= 0:
            raise ProposalError("part visée trop proche de la part actuelle pour un ordre")
        found = Quantity(quantity)
        amount = notional(found, aim.limit_price)
        if aim.side is Side.BUY:
            amount += ORDER_COSTS
        rounded = amount.amount.quantize(_CENT, ROUND_CEILING)
    return Size(found, Money(rounded, CURRENCY))


def _smallest_unit(aim: Aim, held: Decimal) -> Decimal:
    """Tout vendre ne laisse pas de reste en cryptomonnaie ; un titre reste entier."""
    exponent = held.normalize().as_tuple().exponent
    if aim.asset_class != "CRYPTO" or not isinstance(exponent, int):
        return _WHOLE
    return Decimal(1).scaleb(min(exponent, 0))
