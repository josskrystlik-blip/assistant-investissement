"""Base PostgreSQL réelle et temporaire. Sans serveur, les tests échouent : rien n'est ignoré."""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, make_url, text
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    admin_url = os.environ.get("TA_TEST_ADMIN_URL")
    if not admin_url:
        pytest.fail("TA_TEST_ADMIN_URL est requis (serveur PostgreSQL réservé aux tests)")
    name = f"ta_test_{uuid.uuid4().hex[:12]}"
    server = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with server.connect() as connection:
        known = connection.scalar(text("SELECT 1 FROM pg_roles WHERE rolname = 'ta_admin'"))
        if not known:
            roles = (ROOT / "deploy/postgres/roles.sql").read_text(encoding="utf-8")
            connection.exec_driver_sql(roles)
        connection.exec_driver_sql(f"CREATE DATABASE {name} OWNER ta_admin")
    database = create_engine(make_url(admin_url).set(database=name), poolclass=NullPool)
    try:
        with database.connect() as connection:
            connection.exec_driver_sql("SET SESSION AUTHORIZATION ta_admin")
            connection.commit()
            config = Config(ROOT / "alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            connection.commit()
        yield database
    finally:
        database.dispose()
        with server.connect() as connection:
            connection.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")
        server.dispose()


TABLES = (
    "audit_log",
    "portfolio",
    "instrument",
    "import_batch",
    "movement",
    "qualification",
    "control_balance",
    "control_position",
    "source_snapshot",
    "listing_candidate",
    "listing",
    "price_bar",
    "risk_profile",
    "proposal",
    "risk_verdict",
    "proposal_event",
    "enrolment",
    "challenge",
    "credential",
    "credential_revocation",
    "signature",
    "approval",
    "halt_event",
    "execution",
    "reconciliation",
    "execution_closure",
    "simulation_reset",
    "news_fetch",
    "news_item",
    "news_mention",
    "analysis",
    "analysis_reading",
    "analysis_news",
    "strategy_plan",
    "strategy_run",
)


@pytest.fixture
def clean_engine(engine: Engine) -> Engine:
    """Vide les tables en coupant leurs protections : seul le super-utilisateur peut le faire."""
    with engine.begin() as connection:
        connection.exec_driver_sql("SET session_replication_role = replica")
        connection.exec_driver_sql(f"TRUNCATE {', '.join(TABLES)}")
    return engine


def become(connection: Connection, role: str) -> None:
    connection.exec_driver_sql(f"SET SESSION AUTHORIZATION {role}")


@pytest.fixture
def environment(clean_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Engine:
    url = clean_engine.url
    for name, value in {
        "HOST": url.host,
        "PORT": url.port,
        "NAME": url.database,
        "USER": url.username,
        "PASSWORD": url.password,
    }.items():
        if value is not None:
            monkeypatch.setenv(f"TA_DB_{name}", str(value))
    return clean_engine
