"""UNIT-001 à UNIT-003 : contenu exact, empreinte et transitions d'une proposition."""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from tests.builders import eur
from tests.unit.test_risk import BUY, NOW
from trading_assistant.decision.adapters.request_json import read_request
from trading_assistant.decision.domain.proposal import (
    Justification,
    Opinion,
    Proposal,
    Stance,
)
from trading_assistant.decision.domain.state import ALLOWED, State, check_transition
from trading_assistant.risk.domain.operation import Mode, Side
from trading_assistant.shared.errors import (
    ForbiddenTransitionError,
    InvalidValueError,
    ProposalError,
)
from trading_assistant.shared.money import Quantity

WHY = Justification("résumé", ("risque",), ("hypothèse",), (Opinion("a", Stance.NEUTRAL, "x"),))
PROPOSAL = Proposal("p", "portefeuille", BUY, WHY, "test", NOW)
REQUEST = (Path(__file__).parents[1] / "fixtures/proposition.json").read_text(encoding="utf-8")


def test_any_change_gives_another_digest() -> None:
    changed = [
        replace(PROPOSAL, operation=replace(BUY, **{name: value}))  # type: ignore[arg-type]
        for name, value in {
            "mode": Mode.REAL,
            "account": "PEA",
            "symbol": "B",
            "asset_class": "FUND",
            "side": Side.SELL,
            "quantity": Quantity.of("1"),
            "limit_price": Decimal("49.99"),
            "max_amount": eur("101.01"),
            "estimated_costs": eur("0.99"),
            "valid_until": BUY.valid_until + timedelta(microseconds=1),
        }.items()
    ]
    changed += [
        replace(PROPOSAL, **{name: value})  # type: ignore[arg-type]
        for name, value in {
            "id": "q",
            "portfolio_id": "autre",
            "justification": replace(WHY, risks=("autre",)),
            "created_by": "autre",
            "created_at": NOW + timedelta(microseconds=1),
            "supersedes_id": "p0",
        }.items()
    ]
    digests = {PROPOSAL.digest, *(item.digest for item in changed)}
    assert len(digests) == len(changed) + 1
    assert replace(PROPOSAL).digest == PROPOSAL.digest


def test_only_the_planned_transitions_exist() -> None:
    allowed = {(current, target) for current, targets in ALLOWED.items() for target in targets}
    assert len(allowed) == 11
    for current in State:
        for target in State:
            if (current, target) in allowed:
                check_transition(current, target)
            else:
                with pytest.raises(ForbiddenTransitionError):
                    check_transition(current, target)


@pytest.mark.parametrize(
    "build",
    [
        lambda: Justification("x", ()),
        lambda: Justification(" ", ("x",)),
        lambda: Justification("x", ("x" * 2001,)),
        lambda: Justification("x", ("x",) * 21),
    ],
)
def test_a_proposal_must_be_justified(build: Callable[[], Justification]) -> None:
    with pytest.raises(InvalidValueError, match=r"risque|justification"):
        build()


def test_requests_are_read_strictly() -> None:
    request = read_request(REQUEST.encode())
    assert (request.symbol, request.account, request.mode) == ("ETH", "DEFAULT", Mode.PAPER)
    assert request.justification.opinions[0].stance is Stance.FAVORABLE
    values = json.loads(REQUEST)
    for key, bad in (
        ("quantity", 0.01),
        ("quantity", "-1"),
        ("mode", "LIVE"),
        ("valid_minutes", 0),
        ("order_type", "MARKET"),
        ("state", "APPROVED"),
        ("supersedes_id", "x"),
    ):
        with pytest.raises(ProposalError, match=key):
            read_request(json.dumps(values | {key: bad}).encode())
