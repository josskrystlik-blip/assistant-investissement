"""Cycle de vie d'une proposition. Toute transition absente de ce tableau est refusée."""

from enum import StrEnum

from trading_assistant.shared.errors import ForbiddenTransitionError


class State(StrEnum):
    DRAFT = "DRAFT"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    EXECUTED = "EXECUTED"
    CANCELLED = "CANCELLED"
    FAILED = "FAILED"


ALLOWED: dict[State, frozenset[State]] = {
    State.DRAFT: frozenset({State.PENDING_APPROVAL, State.REJECTED, State.CANCELLED}),
    State.PENDING_APPROVAL: frozenset(
        {State.APPROVED, State.REJECTED, State.EXPIRED, State.CANCELLED}
    ),
    State.APPROVED: frozenset({State.EXECUTED, State.EXPIRED, State.CANCELLED, State.FAILED}),
}
OPEN = frozenset({State.PENDING_APPROVAL, State.APPROVED})


def check_transition(current: State, target: State) -> None:
    if target not in ALLOWED.get(current, frozenset()):
        raise ForbiddenTransitionError(f"passage interdit de {current.value} à {target.value}")
