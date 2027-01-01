"""Reconstruction des positions et des espèces à partir des seuls mouvements.

Fonctions pures. Le prix de revient est un coût moyen pondéré, frais et taxes d'achat inclus : une
convention d'affichage, pas un calcul fiscal. Un coût inconnu reste inconnu (`None`).
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from trading_assistant.portfolio.domain.instrument import Instrument
from trading_assistant.portfolio.domain.movement import (
    ZERO_QUANTITY,
    Category,
    Movement,
    Treatment,
)
from trading_assistant.shared.errors import LedgerError
from trading_assistant.shared.money import MONEY_SCALE, Money, Quantity


class IssueCode(StrEnum):
    COST_UNKNOWN = "COST_UNKNOWN"
    UNCONFIRMED_EFFECT = "UNCONFIRMED_EFFECT"


@dataclass(frozen=True, slots=True)
class Qualification:
    """Réponse de l'utilisateur à un point à qualifier."""

    reference: str
    cost: Money | None


@dataclass(frozen=True, slots=True)
class Issue:
    code: IssueCode
    movement: Movement


@dataclass(frozen=True, slots=True)
class Position:
    account: str
    instrument: Instrument
    quantity: Quantity
    cost: Money | None


@dataclass(frozen=True, slots=True)
class CashBalance:
    account: str
    balance: Money


@dataclass(frozen=True, slots=True)
class Disposal:
    """Sortie de titres, avec la part du coût qui part avec eux."""

    movement: Movement
    cost: Money | None


@dataclass(frozen=True, slots=True)
class Snapshot:
    positions: tuple[Position, ...]
    cash: tuple[CashBalance, ...]
    issues: tuple[Issue, ...]
    disposals: tuple[Disposal, ...]


@dataclass(slots=True)
class _Holding:
    instrument: Instrument
    quantity: Quantity = ZERO_QUANTITY
    cost: Money | None = None

    def add(self, quantity: Quantity, cost: Money | None) -> None:
        if self.quantity == ZERO_QUANTITY:
            self.cost = cost
        elif self.cost is not None:
            self.cost = self.cost + cost if cost is not None else None
        self.quantity += quantity

    def remove(self, quantity: Quantity) -> Money | None:
        """Retire une quantité positive et rend la part de coût correspondante."""
        if self.quantity < quantity:
            raise LedgerError(
                f"{self.instrument.symbol} : sortie supérieure à la quantité détenue."
                " L'historique doit partir de l'ouverture du compte."
            )
        removed = self.cost
        if self.cost is not None and quantity != self.quantity:
            share = self.cost.amount * quantity.value / self.quantity.value
            removed = Money.rounded(share, self.cost.currency, MONEY_SCALE)
        self.quantity -= quantity
        if self.cost is not None and removed is not None:
            self.cost -= removed
        return removed


type _Pairs = dict[str, Movement]


@dataclass(slots=True)
class _Ledger:
    costs: Mapping[str, Money | None]
    pairs: _Pairs
    holdings: dict[tuple[str, str], _Holding] = field(default_factory=dict)
    cash: dict[tuple[str, str], Money] = field(default_factory=dict)
    disposals: list[Disposal] = field(default_factory=list)

    def _holding(self, account: str, instrument: Instrument) -> _Holding:
        holding = self.holdings.setdefault((account, instrument.symbol), _Holding(instrument))
        if holding.instrument != instrument:
            raise LedgerError(f"{instrument.symbol} : classe d'actif contradictoire")
        return holding

    def apply(self, movement: Movement) -> None:
        effect = movement.cash_effect
        if effect.amount != 0:
            place = (movement.account, effect.currency)
            self.cash[place] = self.cash.get(place, Money.of(0, effect.currency)) + effect
        if movement.instrument is None or movement.quantity == ZERO_QUANTITY:
            return
        holding = self._holding(movement.account, movement.instrument)
        if movement.reference in self.pairs:
            self._migrate(movement, holding)
        elif movement.treatment is Treatment.QUANTITY_ONLY:
            self._change_quantity(movement.quantity, holding)
        elif movement.quantity.value > 0:
            holding.add(movement.quantity, self._entry_cost(movement))
        else:
            self.disposals.append(Disposal(movement, holding.remove(-movement.quantity)))

    def _entry_cost(self, movement: Movement) -> Money | None:
        if movement.category is Category.TRADING:
            return -movement.cash_effect
        if movement.declared_cost is not None:
            return movement.declared_cost
        return self.costs.get(movement.reference)

    @staticmethod
    def _change_quantity(quantity: Quantity, holding: _Holding) -> None:
        if holding.quantity == ZERO_QUANTITY or holding.quantity + quantity <= ZERO_QUANTITY:
            raise LedgerError(f"{holding.instrument.symbol} : division de titres sans position")
        holding.quantity += quantity

    def _migrate(self, movement: Movement, holding: _Holding) -> None:
        """Déplace titres et coût au passage de la jambe sortante ; l'autre jambe est incluse."""
        incoming = self.pairs[movement.reference]
        if movement.quantity.value > 0 or incoming.instrument is None:
            return
        cost = holding.remove(-movement.quantity)
        self._holding(incoming.account, incoming.instrument).add(incoming.quantity, cost)


def _pair_migrations(movements: Iterable[Movement]) -> _Pairs:
    """Relie les deux jambes d'un changement d'ISIN, seulement si aucun doute n'est possible."""
    groups: dict[tuple[str, object], list[Movement]] = defaultdict(list)
    for movement in movements:
        if movement.treatment is Treatment.MIGRATION:
            groups[movement.account, movement.occurred_at.date()].append(movement)
    pairs: _Pairs = {}
    for group in groups.values():
        match sorted(group, key=lambda movement: movement.quantity.value):
            case [out, incoming] if out.quantity.value < 0 < incoming.quantity.value:
                pairs[out.reference] = incoming
                pairs[incoming.reference] = out
    return pairs


def _issue(movement: Movement, pairs: _Pairs) -> Issue | None:
    entering = movement.quantity.value > 0
    match movement.treatment:
        case Treatment.DELIVERY_IN if movement.declared_cost is None:
            return Issue(IssueCode.COST_UNKNOWN, movement)
        case Treatment.MIGRATION if movement.reference in pairs:
            return None
        case Treatment.UNKNOWN | Treatment.MIGRATION:
            if entering and movement.category is not Category.TRADING:
                return Issue(IssueCode.COST_UNKNOWN, movement)
            return Issue(IssueCode.UNCONFIRMED_EFFECT, movement)
        case _:
            return None


def rebuild(
    movements: Iterable[Movement],
    qualifications: Sequence[Qualification] = (),
    as_of: datetime | None = None,
) -> Snapshot:
    """Rejoue l'historique jusqu'à `as_of` inclus."""
    # À instant égal, les entrées passent d'abord ; la clé rend l'ordre indépendant du fichier.
    history = sorted(
        (m for m in movements if as_of is None or m.occurred_at <= as_of),
        key=lambda m: (m.occurred_at, -m.quantity.value, m.key),
    )
    costs = {answer.reference: answer.cost for answer in qualifications}
    ledger = _Ledger(costs, _pair_migrations(history))
    for movement in history:
        ledger.apply(movement)
    issues = (_issue(movement, ledger.pairs) for movement in history)
    return Snapshot(
        positions=tuple(
            Position(account, holding.instrument, holding.quantity, holding.cost)
            for (account, _), holding in sorted(ledger.holdings.items(), key=lambda item: item[0])
            if holding.quantity.value != Decimal(0)
        ),
        cash=tuple(CashBalance(place[0], ledger.cash[place]) for place in sorted(ledger.cash)),
        issues=tuple(i for i in issues if i is not None and i.movement.reference not in costs),
        disposals=tuple(ledger.disposals),
    )
