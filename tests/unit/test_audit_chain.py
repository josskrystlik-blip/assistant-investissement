from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from trading_assistant.audit.domain.chain import (
    GENESIS,
    AuditEntry,
    ChainHead,
    next_entry,
    verify_chain,
)
from trading_assistant.shared.errors import AuditIntegrityError, InvalidValueError

START = datetime(2026, 12, 31, 12, tzinfo=UTC)


def chain(length: int, marker: str = "x") -> list[AuditEntry]:
    entries: list[AuditEntry] = []
    head = GENESIS
    for index in range(length):
        entry = next_entry(head, START, "test", "action", {"n": index, "marker": marker})
        entries.append(entry)
        head = entry.head
    return entries


def test_valid_chain_and_anchor() -> None:
    entries = chain(5)
    assert verify_chain([]) == GENESIS
    assert verify_chain([], GENESIS) == GENESIS
    assert verify_chain(entries, entries[2].head) == entries[-1].head


@given(
    st.integers(0, 4),
    st.sampled_from(
        [
            {"actor": "autre"},
            {"action": "autre"},
            {"payload": {"n": 99}},
            {"occurred_at": START + timedelta(microseconds=1)},
            {"entry_hash": "f" * 64},
            {"previous_hash": "f" * 64},
            {"sequence": 9},
        ]
    ),
)
def test_any_altered_field_is_detected(position: int, change: dict[str, object]) -> None:
    entries = chain(5)
    entries[position] = replace(entries[position], **change)  # type: ignore[arg-type]
    with pytest.raises(AuditIntegrityError):
        verify_chain(entries)


def test_removed_or_swapped_entries_are_detected() -> None:
    entries = chain(4)
    for broken in (entries[1:], [entries[0], *entries[2:]], [entries[1], entries[0]]):
        with pytest.raises(AuditIntegrityError):
            verify_chain(broken)


def test_only_an_external_anchor_reveals_a_rewrite_or_a_cut() -> None:
    anchor = chain(4)[-1].head
    for forged in (chain(4)[:3], chain(4, marker="falsifié")):
        verify_chain(forged)
        with pytest.raises(AuditIntegrityError):
            verify_chain(forged, anchor)
    with pytest.raises(AuditIntegrityError):
        verify_chain(chain(4), ChainHead(2, "0" * 64))


@pytest.mark.parametrize(("actor", "action"), [("", "a"), ("a", "")])
def test_actor_and_action_are_required(actor: str, action: str) -> None:
    with pytest.raises(InvalidValueError):
        next_entry(GENESIS, START, actor, action, {})
