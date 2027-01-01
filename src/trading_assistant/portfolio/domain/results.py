"""Résultat de chaque instrument, et frais payés. Avant impôt dû hors de Trade Republic.

Résultat total = plus-value latente + plus-value réalisée + revenus. Les frais et taxes y sont déjà
comptés : ils augmentent le coût d'un achat et réduisent le produit d'une vente ou d'un revenu.
"""

from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from trading_assistant.portfolio.domain.instrument import Instrument
from trading_assistant.portfolio.domain.ledger import Disposal, Snapshot
from trading_assistant.portfolio.domain.movement import Category, Movement, Treatment
from trading_assistant.portfolio.domain.valuation import Valuation
from trading_assistant.shared.money import Money

_EURO = "EUR"
_ZERO = Money.of(0, _EURO)
_FEE_TYPES = frozenset({"FEE"})
_TAX_TYPES = frozenset({"TAX", "TAX_OPTIMIZATION", "TILG", "PRE_DETERMINED_TAX_BASE"})


@dataclass(frozen=True, slots=True)
class InstrumentResult:
    """`None` veut dire inconnu : cours absent, coût non déclaré ou effet à confirmer."""

    instrument: Instrument
    is_held: bool
    unrealised: Money | None
    realised: Money | None
    income: Money | None  # dividendes et autres revenus, nets de taxe
    costs: Money | None  # frais et taxes déjà comptés dans le résultat

    @property
    def total(self) -> Money | None:
        return _sum((self.unrealised, self.realised, self.income))


@dataclass(frozen=True, slots=True)
class Results:
    instruments: tuple[InstrumentResult, ...]
    other: Money | None  # intérêts et frais rattachés à aucun instrument


@dataclass(frozen=True, slots=True)
class YearCosts:
    year: int
    fees: Money
    taxes: Money
    traded: Money  # montant des achats et des ventes, hors frais
    ignored: int  # mouvements dans une autre devise, absents des sommes


def _sum(amounts: Iterable[Money | None]) -> Money | None:
    total = _ZERO
    for amount in amounts:
        if amount is None or amount.currency != _EURO:
            return None
        total += amount
    return total


def _realised(disposal: Disposal) -> Money | None:
    movement = disposal.movement
    if movement.category is Category.DELIVERY and movement.treatment is Treatment.EXIT:
        return _ZERO  # titres transférés ailleurs : ni gain ni perte
    is_sale = movement.category is Category.TRADING
    # À l'échéance d'un titre, l'argent arrive par un autre mouvement, compté dans les revenus.
    if not is_sale and movement.treatment is not Treatment.EXIT:
        return None
    if disposal.cost is None or movement.amount.currency != _EURO:
        return None
    return movement.cash_effect - disposal.cost


def _is_income(movement: Movement) -> bool:
    return movement.category is Category.CASH and not movement.is_external_cash


def results(movements: Sequence[Movement], snapshot: Snapshot, valuation: Valuation) -> Results:
    instruments = {m.instrument.symbol: m.instrument for m in movements if m.instrument is not None}

    def of(symbol: str, keep: Callable[[Movement], bool]) -> list[Movement]:
        return [
            m
            for m in movements
            if m.instrument is not None and m.instrument.symbol == symbol and keep(m)
        ]

    found = []
    for symbol, instrument in sorted(instruments.items()):
        held = [v for v in valuation.positions if v.position.instrument.symbol == symbol]
        sold = [d for d in snapshot.disposals if d.movement.instrument == instrument]
        found.append(
            InstrumentResult(
                instrument=instrument,
                is_held=bool(held),
                unrealised=_sum(item.gain for item in held),
                realised=_sum(_realised(item) for item in sold),
                income=_sum(m.cash_effect for m in of(symbol, _is_income)),
                costs=_sum(-(m.fee + m.tax) for m in of(symbol, lambda _: True)),
            )
        )
    alone = [m.cash_effect for m in movements if m.instrument is None and _is_income(m)]
    return Results(tuple(found), _sum(alone))


def costs_by_year(movements: Sequence[Movement]) -> tuple[YearCosts, ...]:
    years: dict[int, list[Movement]] = defaultdict(list)
    for movement in movements:
        years[movement.occurred_at.year].append(movement)
    found = []
    for year, items in sorted(years.items()):
        fees = taxes = traded = _ZERO
        known = [m for m in items if m.amount.currency == _EURO]
        for movement in known:
            fees -= movement.fee
            taxes -= movement.tax
            if movement.category is Category.TRADING:
                traded += Money(abs(movement.amount.amount), _EURO)
            elif movement.category is Category.CASH and movement.type in _FEE_TYPES:
                fees -= movement.amount
            elif movement.category is Category.CASH and movement.type in _TAX_TYPES:
                taxes -= movement.amount
        found.append(YearCosts(year, fees, taxes, traded, len(items) - len(known)))
    return tuple(found)
