"""SEC-033 et SEC-034 : droits minimaux et journal en ajout seul."""

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError, ProgrammingError

from tests.conftest import become
from tests.integration.test_audit_postgres import record
from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.shared.clock import SystemClock
from trading_assistant.shared.errors import AuditIntegrityError

SERVICES = ("ta_read", "ta_propose", "ta_approve", "ta_worker")
CHANGES = (
    "UPDATE audit_log SET actor = 'x'",
    "DELETE FROM audit_log",
    "TRUNCATE audit_log",
)


@pytest.mark.parametrize("role", SERVICES)
@pytest.mark.parametrize(
    "statement",
    [
        *CHANGES,
        "DROP TABLE audit_log",
        "ALTER TABLE audit_log DISABLE TRIGGER USER",
        "CREATE TABLE intrus (x int)",
        "CREATE ROLE intrus",
        "SET ROLE ta_admin",
        "UPDATE alembic_version SET version_num = 'x'",
    ],
)
def test_services_cannot_tamper(clean_engine: Engine, role: str, statement: str) -> None:
    record(clean_engine, "ta_worker", 1)
    with clean_engine.connect() as connection:
        become(connection, role)
        with pytest.raises(ProgrammingError, match=r"permission denied|must be owner"):
            connection.exec_driver_sql(statement)


@pytest.mark.parametrize("statement", CHANGES)
def test_even_the_owner_hits_the_trigger(clean_engine: Engine, statement: str) -> None:
    record(clean_engine, "ta_worker", 1)
    with clean_engine.connect() as connection:
        become(connection, "ta_admin")
        with pytest.raises(DBAPIError, match="ajout seul"):
            connection.exec_driver_sql(statement)


@pytest.mark.parametrize(
    ("role", "columns"),
    [("ta_read", "sequence"), ("ta_read", "payload"), ("ta_propose", "payload")],
)
def test_agent_accounts_cannot_read_the_log(engine: Engine, role: str, columns: str) -> None:
    with engine.connect() as connection:
        become(connection, role)
        with pytest.raises(ProgrammingError, match="permission denied"):
            connection.exec_driver_sql(f"SELECT {columns} FROM audit_log")


@pytest.mark.parametrize(("sequence", "previous"), [(1, "f"), (2, "0"), (5, "0")])
def test_a_forged_link_is_refused(clean_engine: Engine, sequence: int, previous: str) -> None:
    with clean_engine.connect() as connection:
        become(connection, "ta_propose")
        with pytest.raises(DBAPIError, match="maillon invalide"):
            connection.exec_driver_sql(
                "INSERT INTO audit_log VALUES"
                f" ({sequence}, now(), 'x', 'x', '{{}}', repeat('{previous}', 64), repeat('a', 64))"
            )


def test_tampering_by_a_superuser_is_detected(clean_engine: Engine) -> None:
    for number in range(3):
        record(clean_engine, "ta_worker", number)
    with clean_engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE audit_log DISABLE TRIGGER USER")
        connection.exec_driver_sql("UPDATE audit_log SET payload = '[]' WHERE sequence = 2")
        connection.exec_driver_sql("ALTER TABLE audit_log ENABLE TRIGGER USER")
    with clean_engine.connect() as connection:
        log = AuditLog(PostgresAuditStore(connection), SystemClock())
        with pytest.raises(AuditIntegrityError, match="2 altérée"):
            log.verify()
