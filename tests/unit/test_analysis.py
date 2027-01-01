"""UNIT-040, UNIT-041 : schéma des analyses, chiffres cités et chiffres inventés."""

import json
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from trading_assistant.analysis.domain.analysis import CITABLE, Agent
from trading_assistant.analysis.domain.citation import Citation, Reading, check
from trading_assistant.analysis.domain.numbers import quoted_numbers, unsupported
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import AnalysisError

ROOT = Path(__file__).parents[2]
KNOWN = {Decimal("49.8231"), Decimal("-5.2"), Decimal("1234567.5"), Decimal("0.3")}


@pytest.mark.parametrize(
    "text",
    [
        "RSI à 49,8, soit environ 50.",
        "Baisse de 5,2 % et moyenne à 1 234 567,5.",
        "Moyenne sur 200 séances, vue le 31/12/2026, le 2026-12-31 et le 1er mars 2026.",
        "Le S&P 500 et le CAC 40 montent depuis 2024.",
        "Indicateur sma_50 de IE00BK5BQT80 et de US0378331005.",
        "Aucun chiffre.",
    ],
)
def test_supported_numbers(text: str) -> None:
    assert unsupported([text], KNOWN) == []


@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("RSI à 72.", "72"),
        ("RSI à 49,9.", "49,9"),
        ("Objectif : 250€", "250"),
        ("Chiffre d'affaires de 12Md", "12"),
        ("Hausse de 1 234 600", "1 234 600"),
        ("RSI 14", "14"),
        ("Il vaut 0.", "0"),
        ("Cours en 2024 € puis en 2024,5", "2024"),
        ("Objectif 99999999999999999999999", "99999999999999999999999"),
    ],
)
def test_invented_numbers(text: str, found: str) -> None:
    assert found in unsupported([text], KNOWN)


def test_a_source_is_read_in_both_notations() -> None:
    found = quoted_numbers("Revenue of $1,234.5 million, up 12.5%. Ventes : 3 400,75 ; 7.")
    assert {Decimal("1234.5"), Decimal("12.5"), Decimal("3400.75"), Decimal(7)} <= found


READING = Reading(
    "get_positions",
    {"portfolio": "principal"},
    {
        "is_complete": False,
        "count": 2,
        "positions": [
            {
                "symbol": "ETH",
                "name": "Ether",
                "weight_percent": "8.5",
                "price_state": "STALE",
                "price_day": "2026-03-01",
            },
            {"symbol": "BTC", "name": "Double", "weight_percent": None},
            {"symbol": "X", "name": "Double", "is_known": True},
        ],
    },
    datetime(2026, 4, 1, tzinfo=UTC),
)


def cite(value: str | None, *path: str, snapshot: str = READING.id) -> Citation:
    return Citation(READING.tool, READING.arguments, snapshot, path, value)


def test_state_and_date_come_from_the_reading() -> None:
    found = check(cite("8.50", "positions", "ETH", "weight_percent"), READING)
    assert (found.status, found.as_of) == (DataState.STALE, "2026-03-01")
    assert check(cite("8.5", "positions", "0", "weight_percent"), READING).status == "STALE"
    # Portefeuille mal valorisé : tout ce qui en vient est incertain.
    assert check(cite("2", "count"), READING).status is DataState.UNCERTAIN
    assert check(cite("true", "positions", "X", "is_known"), READING).as_of is None
    missing = check(cite(None, "positions", "BTC", "weight_percent"), READING)
    assert missing.status is DataState.MISSING


@pytest.mark.parametrize(
    ("citation", "message"),
    [
        (cite("8.6", "positions", "ETH", "weight_percent"), "ne correspond pas"),
        (cite(None, "positions", "ETH", "weight_percent"), "ne correspond pas"),
        (cite("1", "positions", "X", "is_known"), "ne correspond pas"),
        (cite("1", "positions", "ETH", "name"), "ne correspond pas"),
        (cite("0", "positions", "BTC", "weight_percent"), "manque"),
        (cite("1", "positions"), "une seule valeur"),
        (cite("1", "positions", "Double", "weight_percent"), "ambigu"),
        (cite("1", "positions", "9", "weight_percent"), "introuvable"),
        (cite("1", "inconnu"), "introuvable"),
        (cite("2", "count", snapshot="0" * 16), "périmé"),
    ],
)
def test_a_wrong_citation_is_refused(citation: Citation, message: str) -> None:
    with pytest.raises(AnalysisError, match=message):
        check(citation, READING)


def test_agents_only_have_their_own_tools() -> None:
    """SEC-020 : ni terminal, ni fichier, ni Web, ni approbation."""
    folder = ROOT / "assistant/.claude"
    files = {path.stem.replace("-", "_"): path for path in (folder / "agents").glob("*.md")}
    assert set(files) == {agent.value for agent in Agent}
    for agent in Agent:
        page = files[agent.value].read_text(encoding="utf-8")
        line = re.search(r"^tools: (.+)$", page, re.MULTILINE)
        assert line is not None
        tools = set(line[1].split(", "))
        assert all(tool.startswith("mcp__trading-") for tool in tools)
        reading = {t.rpartition("__")[2] for t in tools if "-read-" in t}
        # Un agent ne cite que ce qu'il peut lire ; actualités et analyses ont leur propre citation.
        assert reading - {"get_news", "get_analyses"} == CITABLE[agent]
        writing = {t.rpartition("__")[2] for t in tools if "-approval-" in t}
        extra = {"propose_order", "get_pending_orders", "get_order_details"}
        assert writing == {"submit_analysis"} | (extra if agent is Agent.EXECUTION else set())
    denied = json.loads((folder / "settings.json").read_text())["permissions"]["deny"]
    assert {"Bash", "Read", "Edit", "Write", "WebFetch", "WebSearch"} <= set(denied)
