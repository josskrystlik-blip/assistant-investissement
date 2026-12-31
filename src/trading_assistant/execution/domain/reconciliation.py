"""Rapproche les ordres approuvés des transactions de l'export. Fonctions pures.

Seul un cas sans ambiguïté est rapproché automatiquement : même compte, même instrument, même sens
et quantité exacte. Tout le reste est montré à l'utilisateur, qui décide.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from trading_assistant.decision.domain.proposal import Proposal
from trading_assistant.decision.domain.state import OPEN, State
from trading_assistant.execution.domain.execution import (
    Deviation,
    Execution,
    Outcome,
    deviations,
    outcome_of,
    outcome_of_movements,
)
from trading_assistant.portfolio.domain.movement import Movement, Treatment
from trading_assistant.risk.domain.operation import CURRENCY, Side

_TREATMENTS = {Treatment.BUY: Side.BUY, Treatment.SELL: Side.SELL}


class Status(StrEnum):
    TO_PLACE = "TO_PLACE"  # approuvé et encore valable
    NOT_PLACED = "NOT_PLACED"  # périmé ou annulé, sans exécution connue
    DECLARED = "DECLARED"  # déclaré, export pas encore importé
    MISSING = "MISSING"  # déclaré, mais absent d'un export importé depuis
    CLOSED = "CLOSED"  # écart clos par l'utilisateur
    RECONCILED = "RECONCILED"


@dataclass(frozen=True, slots=True)
class Expected:
    """Ordre réel approuvé, avec ce que l'on sait de son exécution."""

    proposal: Proposal
    state: State
    approved_at: datetime
    execution: Execution | None = None
    references: tuple[str, ...] = ()  # transactions déjà rapprochées
    is_closed: bool = False


@dataclass(frozen=True, slots=True)
class FollowUp:
    expected: Expected
    status: Status
    outcome: Outcome | None
    deviations: tuple[Deviation, ...]
    candidates: tuple[Movement, ...]  # transactions qui pourraient correspondre


@dataclass(frozen=True, slots=True)
class Report:
    items: tuple[FollowUp, ...]
    # Achats et ventes sans proposition : plans d'investissement, ordres décidés seul...
    outside: tuple[Movement, ...]


def trades(movements: Sequence[Movement]) -> list[Movement]:
    return [movement for movement in movements if movement.treatment in _TREATMENTS]


def fits(expected: Expected, movement: Movement) -> bool:
    order = expected.proposal.operation
    # Une déclaration est à la minute près : la minute de l'approbation est admise.
    start = expected.approved_at.replace(second=0, microsecond=0)
    return (
        movement.instrument is not None
        and movement.instrument.symbol == order.symbol
        and movement.account == order.account
        and movement.amount.currency == CURRENCY
        and _TREATMENTS.get(movement.treatment) is order.side
        and movement.occurred_at >= start
    )


def _is_exact(expected: Expected, movement: Movement) -> bool:
    order = expected.proposal.operation
    if expected.execution is None:
        wanted = order.quantity
        if movement.occurred_at >= order.valid_until:
            return False
    else:
        wanted = expected.execution.quantity
    size = movement.quantity if order.side is Side.BUY else -movement.quantity
    return fits(expected, movement) and size == wanted


def _free(expected: Sequence[Expected], movements: Sequence[Movement]) -> list[Movement]:
    used = {reference for item in expected for reference in item.references}
    return [movement for movement in trades(movements) if movement.reference not in used]


def automatic_matches(
    expected: Sequence[Expected], movements: Sequence[Movement]
) -> list[tuple[Expected, Movement]]:
    pairs = [
        (item, movement)
        for item in expected
        if not item.references and not item.is_closed
        for movement in _free(expected, movements)
        if _is_exact(item, movement)
    ]
    orders = Counter(item.proposal.id for item, _ in pairs)
    found = Counter(movement.reference for _, movement in pairs)
    return [
        (item, movement)
        for item, movement in pairs
        if orders[item.proposal.id] == 1 and found[movement.reference] == 1
    ]


def _status(expected: Expected, last_import_at: datetime | None) -> Status:
    if expected.references:
        return Status.RECONCILED
    if expected.is_closed:
        return Status.CLOSED
    if expected.execution is None:
        return Status.TO_PLACE if expected.state in OPEN else Status.NOT_PLACED
    if last_import_at is not None and last_import_at > expected.execution.executed_at:
        return Status.MISSING
    return Status.DECLARED


def report(
    expected: Sequence[Expected], movements: Sequence[Movement], last_import_at: datetime | None
) -> Report:
    free = _free(expected, movements)
    known = {movement.reference: movement for movement in movements}
    items = []
    for item in expected:
        outcome = None
        if item.references:
            outcome = outcome_of_movements([known[reference] for reference in item.references])
        elif item.execution is not None:
            outcome = outcome_of(item.execution)
        status = _status(item, last_import_at)
        settled = status in {Status.RECONCILED, Status.CLOSED}
        items.append(
            FollowUp(
                item,
                status,
                outcome,
                deviations(item.proposal.operation, outcome) if outcome else (),
                () if settled else tuple(m for m in free if fits(item, m)),
            )
        )
    start = min((item.approved_at for item in expected), default=None)
    outside = tuple(m for m in free if start is not None and m.occurred_at >= start)
    return Report(tuple(items), outside)
