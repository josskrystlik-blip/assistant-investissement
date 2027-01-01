"""OPS-004 et INT-040 : contrôle de santé, et lignes de journal reliées entre elles."""

import io
import json

import pytest
from sqlalchemy import Engine

from tests.authenticator import NOW, ORIGIN
from tests.conftest import become
from tests.integration.test_console import Browser, browser
from tests.integration.test_decision_postgres import ready
from tests.integration.test_mcp import Agents, agents
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import health
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.entrypoints.mcp import read
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.logging import configure_logging

__all__ = ["agents", "browser", "ready"]


def test_health_says_what_to_look_at(
    ready: Engine,
    environment: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert ready is environment
    monkeypatch.setattr(health, "_CLOCK", FixedClock(NOW))
    assert cli.main(["health"]) == 3
    shown = capsys.readouterr().out
    assert "chaîne intacte" in shown
    assert "principal : CONTROL_MISSING" in shown
    assert "Rien à signaler" not in shown
    with ready.begin() as connection:
        become(connection, "ta_approve")
        wiring.approvals(connection, FixedClock(NOW), "test", 8765).halt("essai")
    assert cli.main(["health"]) == 3
    assert "arrêt d'urgence actif" in capsys.readouterr().out


def test_an_empty_database_is_healthy(
    environment: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["health"]) == 0
    assert "Rien à signaler." in capsys.readouterr().out


def test_a_portfolio_without_import(
    environment: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with environment.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO portfolio (id, name, kind, source, created_at)"
            " VALUES (gen_random_uuid(), 'vide', 'REAL', 'x', now())"
        )
    assert cli.main(["health"]) == 3
    assert "vide : aucun import" in capsys.readouterr().out


def test_an_outdated_database_is_named(
    environment: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    for change, back in (
        (
            "REVOKE SELECT ON alembic_version FROM ta_approve",
            "GRANT SELECT ON alembic_version TO ta_approve",
        ),
        (
            "UPDATE alembic_version SET version_num = '0008'",
            f"UPDATE alembic_version SET version_num = '{health.SCHEMA_VERSION}'",
        ),
    ):
        with environment.begin() as connection:
            connection.exec_driver_sql(change)
        try:
            with environment.connect() as connection:
                become(connection, "ta_approve")
                connection.commit()
                assert health._schema(connection) != health.SCHEMA_VERSION
        finally:
            with environment.begin() as connection:
                connection.exec_driver_sql(back)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(health, "SCHEMA_VERSION", "9999")
        assert cli.main(["health"]) == 1
    assert "migrate" in capsys.readouterr().out


def test_an_altered_log_is_never_healthy(
    ready: Engine, environment: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ready is environment
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql("UPDATE audit_log SET actor = 'intrus' WHERE sequence = 1")
    assert cli.main(["health"]) == 1
    assert "AUDIT_INTEGRITY" in capsys.readouterr().err


def test_log_lines_of_one_request_share_an_identifier(browser: Browser, agents: Agents) -> None:
    stream = io.StringIO()
    configure_logging(stream)
    for _ in range(2):
        body = {"challenge": "x", "response": "x"}
        assert (
            browser.http.post("/api/login", json=body, headers={"Origin": ORIGIN}).status_code
            == 409
        )
    wrong = agents.limited("ta_worker")
    agents.read.server = read.build(wrong, agents.clock, agents.settings)
    agents.read.refused("get_portfolio")
    found = [json.loads(line)["correlation_id"] for line in stream.getvalue().splitlines()]
    assert len(found) == len(set(found)) == 3
