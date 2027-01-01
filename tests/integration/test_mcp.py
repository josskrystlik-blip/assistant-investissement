"""INT-030, INT-031, SEC-003, SEC-022, DOC-001 : les deux serveurs MCP, avec leurs droits réels."""

import asyncio
import io
import json
import os
import re
import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from mcp import Client, StdioServerParameters
from mcp.server.mcpserver import MCPServer
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from tests.authenticator import PORT
from tests.integration.test_approval_postgres import add_user, state
from tests.integration.test_decision_postgres import (
    APPLE,
    LIMITS,
    NOW,
    REQUEST,
    audit,
    ready,
    set_profile,
)
from tests.integration.test_execution_postgres import approve, executions
from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.decision.domain.state import State
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.mcp import approval, read
from trading_assistant.portfolio.adapters.postgres import PostgresPortfolioStore
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.config import Settings
from trading_assistant.shared.logging import configure_logging

__all__ = ["ready"]

DOCUMENT = Path(__file__).parents[2] / "docs/MCP_TOOLS.md"
READ_TOOLS = {
    "get_portfolio",
    "get_cash_balance",
    "get_positions",
    "get_transactions",
    "get_market_data",
    "analyze_portfolio",
    "analyze_instrument",
    "get_signals",
    "get_performance",
    "get_backtests",
    "get_news",
    "get_analyses",
}
APPROVAL_TOOLS = {
    "propose_order",
    "submit_analysis",
    "get_pending_orders",
    "get_order_details",
    "approve_order",
    "reject_order",
    "get_approval_history",
}
UNKNOWN = "00000000-0000-4000-8000-000000000000"
ORDER = {
    "portfolio": "principal",
    "mode": "PAPER",
    "side": "BUY",
    "symbol": "ETH",
    "target_weight_percent": "10",
    "limit_price_eur": "2500",
    "valid_minutes": 60,
    "summary": "Exemple fictif.",
    "risks": ["Le cours peut baisser."],
}


class Agent:
    """Claude, vu du serveur : il ne dispose que des outils publiés."""

    def __init__(self, server: MCPServer) -> None:
        self.server = server

    def call(self, name: str, **arguments: object) -> tuple[bool, Any, str]:
        async def run() -> tuple[bool, Any, str]:
            async with Client(self.server) as client:
                found = await client.call_tool(name, arguments)
                shown = "".join(getattr(item, "text", "") for item in found.content)
                return not found.is_error, found.structured_content, shown

        return asyncio.run(run())

    def ok(self, name: str, **arguments: object) -> Any:  # noqa: ANN401
        done, answer, shown = self.call(name, **arguments)
        assert done, shown
        return answer

    def refused(self, name: str, **arguments: object) -> str:
        done, _, shown = self.call(name, **arguments)
        assert not done
        return shown

    def tools(self) -> list[Any]:
        async def run() -> list[Any]:
            async with Client(self.server) as client:
                return (await client.list_tools()).tools

        return asyncio.run(run())


class Agents:
    def __init__(self, admin: Engine) -> None:
        self.admin = admin
        self.clock = FixedClock(NOW)
        self.settings = Settings(db_user="x", console_port=PORT)
        self.engines: list[Engine] = []
        self.read = Agent(read.build(self.limited("ta_read"), self.clock, self.settings))
        self.approval = Agent(approval.build(self.limited("ta_propose"), self.clock, self.settings))

    def limited(self, role: str) -> Engine:
        engine = create_engine(self.admin.url, poolclass=NullPool)

        @event.listens_for(engine, "connect")
        def become_role(connection: psycopg.Connection, _record: object) -> None:
            connection.execute(f"SET SESSION AUTHORIZATION {role}")  # type: ignore[call-overload]
            connection.commit()

        self.engines.append(engine)
        return engine


@pytest.fixture
def agents(ready: Engine) -> Iterator[Agents]:
    configure_logging(io.StringIO())
    found = Agents(ready)
    yield found
    for engine in found.engines:
        engine.dispose()


def test_only_the_requested_tools_exist_and_each_is_documented(agents: Agents) -> None:
    names = {tool.name: tool for tool in agents.read.tools()}
    assert set(names) == READ_TOOLS
    assert all(tool.annotations.read_only_hint for tool in names.values())
    writers = {tool.name: tool for tool in agents.approval.tools()}
    assert set(writers) == APPROVAL_TOOLS
    page = DOCUMENT.read_text(encoding="utf-8")
    for tool in [*names.values(), *writers.values()]:
        assert tool.description
        section = page.split(f"### `{tool.name}`")[1].split("\n### ")[0]
        for parameter in tool.input_schema.get("properties", {}):
            assert f"`{parameter}`" in section, (tool.name, parameter)


def amounts(engine: Engine) -> set[str]:
    """Quantités, montants et espèces. Les nombres ronds sont ambigus : 100 est aussi un %."""
    with engine.connect() as connection:
        reporting = wiring.reporting(connection, FixedClock(NOW))
        valuation = reporting.valuation("principal")
        identifier = PostgresPortfolioStore(connection).find("principal")
        assert identifier is not None
        movements = PostgresPortfolioStore(connection).movements(identifier.id)
        found = {valuation.cash.amount, valuation.total.amount}
        for item in valuation.positions:
            found.add(item.position.quantity.value)
            found |= {m.amount for m in (item.value, item.gain, item.position.cost) if m}
        for cash in reporting.status("principal").cash:
            found.add(cash.balance.amount)
        for movement in movements:
            found |= {movement.amount.amount, movement.cash_effect.amount}
    return {format(abs(value).normalize(), "f") for value in found if value % 1}


def numbers(answer: object) -> set[str]:
    return set(re.findall(r"[0-9]+(?:\.[0-9]+)?", json.dumps(answer)))


def test_the_portfolio_is_shown_in_percentages_only(agents: Agents) -> None:
    summary = agents.read.ok("get_portfolio")
    assert summary["cash_percent"] == "69.8"  # 1 038,31 sur 1 488,56
    assert summary["allocation_percent"]["FUND"] == "13.4"
    assert summary["open_points"] == ["CONTROL_MISSING"]
    positions = agents.read.ok("get_positions", portfolio="principal")["positions"]
    apple = next(line for line in positions if line["symbol"] == APPLE)
    assert (apple["weight_percent"], apple["last_close_eur"]) == ("10.1", "50")
    assert (apple["price_state"], apple["price_source"]) == ("FRESH", f"manual:{APPLE}")
    cash = agents.read.ok("get_cash_balance")
    assert cash["by_account_percent"] == {"DEFAULT/EUR": "36.2", "PEA/EUR": "33.6"}

    transactions = agents.read.ok("get_transactions", days=365)
    kinds = {line["type"] for line in transactions["transactions"]}
    assert kinds == {"BUY", "SELL", "SPLIT", "FREE_RECEIPT", "DIVIDEND"}
    assert len(agents.read.ok("get_transactions", days=365, limit=2)["transactions"]) == 2
    results = agents.read.ok("get_performance")["results"]
    assert {line["scope"] for line in results} == {"TOTAL", "INVESTED"}

    hidden = amounts(agents.admin)
    assert {"1488.56", "1038.31", "0.0401", "538.31"} <= hidden
    for name in ("get_portfolio", "get_positions", "get_cash_balance", "analyze_portfolio"):
        answer = agents.read.ok(name)
        # Les cours sont publics : 50 ou 2 500 peuvent aussi être une valeur détenue.
        for line in answer.get("positions", []):
            line.pop("last_close_eur")
        assert not hidden & numbers(answer), name
    for line in transactions["transactions"]:
        line.pop("price")
    assert not hidden & numbers(transactions)
    text_shown = json.dumps(transactions)
    assert "Camille" not in text_shown
    assert "COMMERCE" not in text_shown


def test_limits_are_compared_without_their_amounts(agents: Agents) -> None:
    limits = replace(LIMITS, max_instrument_weight=None, max_concentration=None)
    set_profile(agents.admin, limits)
    found = agents.read.ok("analyze_portfolio")
    assert found["risk_profile_status"] == "PLACEHOLDER"
    assert found["limits_not_set"] == ["max_instrument_weight", "max_concentration"]
    lines = {(line["name"], line["subject"]): line for line in found["limits"]}
    assert lines["max_class_weights", "CRYPTO"]["is_respected"]
    assert lines["max_instrument_weight", APPLE]["is_respected"] is None
    cash = next(line for name, line in lines.items() if name[0] == "min_cash")
    assert (cash["is_respected"], cash["limit_percent"]) == (True, None)


def test_simulated_orders_only_show_in_the_simulated_portfolio(agents: Agents) -> None:
    key = add_user(agents.admin)
    identifier = approve(agents.admin, key, REQUEST)
    with agents.admin.begin() as connection:
        executions(connection).simulate(identifier)
    assert agents.read.ok("get_portfolio", simulated=True)["cash_percent"] == "68.1"
    assert agents.read.ok("get_portfolio")["cash_percent"] == "69.8"


def test_market_tools_say_nothing_of_the_portfolio(agents: Agents) -> None:
    data = agents.read.ok("get_market_data", symbol="ETH", days=3)
    assert [bar["close_eur"] for bar in data["bars"]] == ["2500"] * 3
    assert (data["state"], data["last_day"], data["source"]) == (
        "FRESH",
        "2026-03-31",
        "manual:ETH",
    )
    found = agents.read.ok("analyze_instrument", symbol="ETH")
    assert (found["sma_20"], found["rsi_14"], found["sma_200"]) == ("2500", "50", None)
    assert not {name for name in found if "weight" in name or "gain" in name}
    assert len(agents.read.ok("get_signals")["signals"]) == 3
    assert "cotation non confirmée" in agents.read.refused("get_market_data", symbol="BTC")


def test_an_unvalued_or_empty_database_is_said_so(clean_engine: Engine) -> None:
    configure_logging(io.StringIO())
    agents = Agents(clean_engine)
    assert "préciser le portefeuille" in agents.read.refused("get_portfolio")
    assert agents.read.ok("get_signals")["signals"] == []
    from tests.integration.test_portfolio_postgres import EXPORT, load  # noqa: PLC0415

    load(clean_engine, EXPORT)
    assert "autre" not in agents.read.refused("get_portfolio", portfolio="autre")
    summary = agents.read.ok("get_portfolio")
    assert not summary["is_complete"]
    assert set(summary["without_price"]) == {APPLE, "IE00BK5BQT80", "ETH"}
    (line, *_) = agents.read.ok("get_positions")["positions"]
    assert (line["weight_percent"], line["price_state"]) == (None, "MISSING")
    assert agents.read.ok("get_performance")["results"][0]["unavailable"]
    assert agents.read.ok("analyze_portfolio")["limits"] == []
    set_profile(clean_engine)
    limits = agents.read.ok("analyze_portfolio")["limits"]
    assert all(item["is_respected"] is None for item in limits)


def test_a_proposal_waits_for_the_human(agents: Agents) -> None:
    made = agents.approval.ok("propose_order", **ORDER)
    assert (made["state"], made["accepted"]) == ("PENDING_APPROVAL", True)
    assert made["console_url"] == f"http://localhost:{PORT}/proposals/{made['id']}"
    rules = {rule["rule"]: rule for rule in made["rules"]}
    assert rules["R-02"]["measured_percent"] == "10"
    for hidden in ("R-01", "R-05", "R-09"):
        assert (rules[hidden]["measured_percent"], rules[hidden]["limit_percent"]) == (None, None)
    with agents.admin.connect() as connection:
        record = PostgresProposalStore(connection).get(made["id"])
    order = record.proposal.operation
    assert (str(order.quantity), str(order.max_amount)) == ("0.01904", "48.6 EUR")
    assert record.proposal.created_by == "agent-mcp"
    assert "part visée 10 %" in record.events[0].reason

    (pending,) = agents.approval.ok("get_pending_orders")["orders"]
    details = agents.approval.ok("get_order_details", id=made["id"])
    history = agents.approval.ok("get_approval_history")
    for answer in (made, pending, details, history):
        assert not {"0.01904", "48.6", "48.60", "47.6"} & numbers(answer)
        assert not {"quantity", "max_amount", "estimated_costs"} & set(answer)

    # approve_order ne change rien, autant de fois qu'on l'appelle.
    for _ in range(3):
        asked = agents.approval.ok("approve_order", id=made["id"])
        assert (asked["status"], asked["state"]) == ("ACTION_HUMAINE_REQUISE", "PENDING_APPROVAL")
    with agents.admin.connect() as connection:
        assert state(connection, made["id"]) is State.PENDING_APPROVAL
        assert connection.scalar(text("SELECT count(*) FROM approval")) == 0
        assert connection.scalar(text("SELECT count(*) FROM challenge")) == 0
        audit(connection, NOW).verify()

    # Un doublon est refusé par le code, puis le refus clôt la proposition pour de bon.
    double = agents.approval.ok("propose_order", **ORDER)
    assert (double["accepted"], double["state"]) == (False, "REJECTED")
    assert agents.approval.ok("reject_order", id=made["id"], reason="x")["state"] == "REJECTED"
    assert "PROPOSAL_TRANSITION" in agents.approval.refused(
        "reject_order", id=made["id"], reason="x"
    )


def test_changing_an_order_cancels_the_approved_one(agents: Agents) -> None:
    key = add_user(agents.admin)
    identifier = approve(agents.admin, key, REQUEST)
    (line,) = agents.approval.ok("get_approval_history")["proposals"]
    assert line["signed_at"]
    assert "PROPOSAL_TRANSITION" in agents.approval.refused(
        "reject_order", id=identifier, reason="x"
    )
    changed = agents.approval.ok("propose_order", **ORDER, supersedes_id=identifier)
    assert changed["state"] == "PENDING_APPROVAL"
    with agents.admin.connect() as connection:
        assert state(connection, identifier) is State.CANCELLED


def test_expired_and_halted_orders(agents: Agents) -> None:
    agents.approval.ok("propose_order", **ORDER)
    agents.clock.instant = NOW + timedelta(minutes=60)
    assert agents.approval.ok("get_pending_orders") == {"orders": [], "is_halted": False}
    agents.clock.instant = NOW
    with agents.admin.begin() as connection:
        wiring.approvals(connection, FixedClock(NOW), "x", PORT).halt("doute")
    assert agents.approval.ok("get_pending_orders")["is_halted"]
    assert "TRADING_HALTED" in agents.approval.refused("propose_order", **ORDER)


@pytest.mark.parametrize(
    "change",
    [
        {"quantity": "5"},  # paramètre inconnu : refusé, pas ignoré
        {"max_amount": "1000000"},
        {"approved": True},
        {"target_weight_percent": "-1"},
        {"target_weight_percent": "NaN"},
        {"target_weight_percent": "101"},
        {"limit_price_eur": "1e9"},
        {"limit_price_eur": "0"},
        {"side": "HOLD"},
        {"risks": []},
        {"summary": ""},
        {"valid_minutes": 0},
        {"portfolio": "'; DROP TABLE proposal; --"},
        {"symbol": "BTC"},
        {"supersedes_id": UNKNOWN},
        {"supersedes_id": "x"},
    ],
)
def test_bad_requests_leave_nothing(agents: Agents, change: dict[str, Any]) -> None:
    shown = agents.approval.refused("propose_order", **ORDER | change)
    assert "SELECT" not in shown
    with agents.admin.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM proposal")) == 0


def test_a_server_refuses_any_other_account(agents: Agents) -> None:
    """Lancé avec un compte plus puissant, ou l'autre, un serveur ne sert rien."""
    for role in ("ta_approve", "ta_propose", "ta_worker"):
        server = Agent(read.build(agents.limited(role), agents.clock, agents.settings))
        assert "ACCESS_DENIED" in server.refused("get_portfolio")
    for role in ("ta_approve", "ta_read", "ta_admin"):
        server = Agent(approval.build(agents.limited(role), agents.clock, agents.settings))
        assert "ACCESS_DENIED" in server.refused("propose_order", **ORDER)


def test_a_compromised_server_still_cannot_approve(agents: Agents) -> None:
    """SEC-003 : les droits SQL tiennent même si le code du serveur est remplacé."""
    made = agents.approval.ok("propose_order", **ORDER)["id"]
    statements = {
        "ta_read": ["INSERT INTO halt_event DEFAULT VALUES", "DELETE FROM proposal"],
        "ta_propose": [
            f"INSERT INTO approval (proposal_id) VALUES ('{made}')",
            "INSERT INTO signature DEFAULT VALUES",
            "INSERT INTO credential DEFAULT VALUES",
            "INSERT INTO execution DEFAULT VALUES",
            "INSERT INTO risk_profile DEFAULT VALUES",
            "UPDATE proposal SET quantity = 1000",
        ],
    }
    for role, attempts in statements.items():
        for statement in attempts:
            with agents.limited(role).connect() as connection:
                with pytest.raises(DBAPIError) as caught:
                    connection.exec_driver_sql(statement)
                assert "permission denied" in str(caught.value.orig), statement
    forged = f"INSERT INTO proposal_event VALUES ('{made}', 3, 'APPROVED', 'x', 'x', '{NOW}')"
    with agents.limited("ta_propose").connect() as connection:
        with pytest.raises(DBAPIError) as caught:
            connection.exec_driver_sql(forged)
        assert "aucune approbation signée" in str(caught.value.orig)


def test_a_database_failure_gives_no_detail(agents: Agents) -> None:
    broken = create_engine("postgresql+psycopg://x:motdepasse@127.0.0.1:1/x")
    server = Agent(read.build(broken, agents.clock, agents.settings))
    shown = server.refused("get_portfolio")
    assert "DATABASE" in shown
    assert "motdepasse" not in shown


@pytest.mark.parametrize(
    ("module", "role", "tool", "message"),
    [
        ("read", "ta_read", "get_portfolio", "principal"),
        ("read", "ta_propose", "get_portfolio", "ACCESS_DENIED"),
        ("approval", "ta_propose", "get_pending_orders", "is_halted"),
    ],
)
def test_over_real_standard_streams(  # noqa: PLR0913, PLR0917
    ready: Engine, environment: Engine, module: str, role: str, tool: str, message: str
) -> None:
    assert ready is environment
    names = {
        name: value for name, value in os.environ.items() if name.startswith(("TA_", "COVERAGE_"))
    }
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-c", f"from trading_assistant.entrypoints.mcp.{module} import main; main()"],
        env=names | {"PGOPTIONS": f"-c role={role}"},
    )

    async def run() -> str:
        async with Client(parameters) as client:
            found = await client.call_tool(tool, {})
            return "".join(getattr(item, "text", "") for item in found.content)

    assert message in asyncio.run(run())
