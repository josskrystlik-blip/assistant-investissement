"""Contrôle : ce que l'utilisateur lit dans l'application face à ce qui est reconstruit."""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from trading_assistant.portfolio.domain.ledger import Qualification, rebuild
from trading_assistant.portfolio.domain.movement import ZERO_QUANTITY, Movement
from trading_assistant.shared.money import Money, Quantity


@dataclass(frozen=True, slots=True)
class ControlBalance:
    account: str
    as_of: datetime
    cash: Money
    quantities: Mapping[str, Quantity]


@dataclass(frozen=True, slots=True)
class Discrepancy:
    account: str
    subject: str  # sigle, ISIN ou devise
    expected: str  # valeur lue dans l'application
    rebuilt: str


class Blocker(StrEnum):
    """Raison pour laquelle le portefeuille ne peut pas encore servir de base à une proposition."""

    NO_MOVEMENT = "NO_MOVEMENT"
    OPEN_ISSUES = "OPEN_ISSUES"
    CONTROL_MISSING = "CONTROL_MISSING"
    CONTROL_OUTDATED = "CONTROL_OUTDATED"
    CONTROL_MISMATCH = "CONTROL_MISMATCH"


def compare(control: ControlBalance, movements: Iterable[Movement]) -> tuple[Discrepancy, ...]:
    """Compare au même instant, sans aucune tolérance."""
    snapshot = rebuild(movements, as_of=control.as_of)
    held = {p.instrument.symbol: p.quantity for p in snapshot.positions}
    cash = {c.balance.currency: c.balance for c in snapshot.cash}
    zero = Money.of(0, control.cash.currency)
    found = []
    for symbol in sorted(held.keys() | control.quantities.keys()):
        expected = control.quantities.get(symbol, ZERO_QUANTITY)
        rebuilt = held.get(symbol, ZERO_QUANTITY)
        if expected != rebuilt:
            found.append(Discrepancy(control.account, symbol, str(expected), str(rebuilt)))
    for currency in sorted(cash.keys() | {control.cash.currency}):
        known = control.cash if currency == control.cash.currency else Money.of(0, currency)
        balance = cash.get(currency, zero)
        if known != balance:
            found.append(Discrepancy(control.account, currency, str(known), str(balance)))
    return tuple(found)


def blockers(
    movements: Sequence[Movement],
    qualifications: Sequence[Qualification],
    controls: Iterable[ControlBalance],
) -> tuple[Blocker, ...]:
    """`controls` va du plus ancien au plus récent ; seul le dernier de chaque compte sert."""
    if not movements:
        return (Blocker.NO_MOVEMENT,)
    found: set[Blocker] = set()
    if rebuild(movements, qualifications).issues:
        found.add(Blocker.OPEN_ISSUES)
    latest = {control.account: control for control in controls}
    for account in {movement.account for movement in movements}:
        own = [movement for movement in movements if movement.account == account]
        control = latest.get(account)
        if control is None:
            found.add(Blocker.CONTROL_MISSING)
        elif compare(control, own):
            found.add(Blocker.CONTROL_MISMATCH)
        elif control.as_of < max(movement.occurred_at for movement in own):
            found.add(Blocker.CONTROL_OUTDATED)
    return tuple(sorted(found))
