"""SEC-054 : deux gestes au même instant ne comptent qu'une fois."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.authenticator import NOW, PORT, SignedUser
from tests.conftest import become
from tests.integration.test_decision_postgres import propose, ready
from trading_assistant.approval.domain.signing import Purpose
from trading_assistant.decision.domain.state import State
from trading_assistant.entrypoints import wiring
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.errors import AppError

__all__ = ["ready"]
AT_ONCE = 6


def _together(action: Callable[[int], object]) -> int:
    """Lance la même action dans plusieurs transactions simultanées ; rend le nombre de succès."""
    start = Barrier(AT_ONCE)

    def one(number: int) -> bool:
        start.wait()
        try:
            action(number)
        except (AppError, DBAPIError):
            return False
        return True

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return sum(pool.map(one, range(AT_ONCE)))


def _verify(engine: Engine) -> None:
    with engine.connect() as connection:
        wiring.audit_log(connection, FixedClock(NOW)).verify()


def test_the_same_order_is_proposed_approved_and_run_once(ready: Engine) -> None:
    states: list[State] = []
    _together(lambda _: states.append(propose(ready).record.state))
    assert states.count(State.PENDING_APPROVAL) == 1

    with ready.connect() as connection:
        identifier = str(
            connection.scalar(
                text("SELECT proposal_id FROM proposal_event WHERE state = 'PENDING_APPROVAL'")
            )
        )
    with ready.begin() as connection:
        user = SignedUser(connection)
        answers = [user.start(Purpose.APPROVE, identifier) for _ in range(AT_ONCE)]
    signed = [(challenge, user.key.sign(options)) for challenge, options in answers]

    def approve(number: int) -> None:
        with ready.begin() as connection:
            become(connection, "ta_approve")
            wiring.approvals(connection, FixedClock(NOW), "test", PORT).approve(*signed[number])

    assert _together(approve) == 1

    def simulate(_: int) -> None:
        with ready.begin() as connection:
            become(connection, "ta_approve")
            wiring.executions(connection, FixedClock(NOW), "test", PORT).simulate(identifier)

    assert _together(simulate) == 1
    with ready.connect() as connection:
        for table in ("approval", "execution"):
            assert connection.scalar(text(f"SELECT count(*) FROM {table}")) == 1
    _verify(ready)
