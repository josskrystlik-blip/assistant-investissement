from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import Engine

from tests.conftest import become
from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.audit.domain.chain import GENESIS
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.shared.clock import SystemClock


def record(engine: Engine, role: str, number: int) -> None:
    with engine.begin() as connection:
        become(connection, role)
        AuditLog(PostgresAuditStore(connection), SystemClock()).record(
            role, "TEST", {"numéro": number, "liste": [None, True, "é😀"], "montant": "10.50"}
        )


def test_entries_survive_the_database(clean_engine: Engine) -> None:
    for number, role in enumerate(("ta_propose", "ta_approve", "ta_worker")):
        record(clean_engine, role, number)
    with clean_engine.connect() as connection:
        become(connection, "ta_approve")
        head = AuditLog(PostgresAuditStore(connection), SystemClock()).verify()
    assert head.sequence == 3


def test_concurrent_writers_keep_one_chain(clean_engine: Engine) -> None:
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda n: record(clean_engine, "ta_worker", n), range(24)))
    with clean_engine.connect() as connection:
        assert AuditLog(PostgresAuditStore(connection), SystemClock()).verify().sequence == 24


def test_audit_follows_the_caller_transaction(clean_engine: Engine) -> None:
    with clean_engine.connect() as connection:
        log = AuditLog(PostgresAuditStore(connection), SystemClock())
        log.record("test", "ANNULÉ", {})
        connection.rollback()
        assert log.verify() == GENESIS


def test_command_line(
    clean_engine: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    record(clean_engine, "ta_worker", 1)
    url = clean_engine.url
    values = {
        "HOST": url.host,
        "PORT": url.port,
        "NAME": url.database,
        "USER": url.username,
        "PASSWORD": url.password,
    }
    for name, value in values.items():
        if value is not None:
            monkeypatch.setenv(f"TA_DB_{name}", str(value))
    assert cli.main(["audit-verify"]) == 0
    anchor = capsys.readouterr().out.strip()
    assert anchor.startswith("1:")
    assert cli.main(["audit-verify", "--anchor", anchor]) == 0
    assert cli.main(["audit-verify", "--anchor", "1:" + "0" * 64]) == 1
    assert "AUDIT_INTEGRITY" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(["audit-verify", "--anchor", "invalide"])
