"""SEC-051 à SEC-053 : toute la surface exposée est énumérée, rien n'échappe aux contrôles."""

import json
from typing import Any

import pytest
from fastapi.routing import APIRoute
from sqlalchemy import Engine, text

from tests.conftest import TABLES
from tests.integration.test_console import Browser, browser
from tests.integration.test_decision_postgres import ready
from tests.integration.test_mcp import Agent, Agents, agents
from trading_assistant.entrypoints.cli.health import SCHEMA_VERSION

__all__ = ["agents", "browser", "ready"]

SERVICES = ("ta_read", "ta_propose", "ta_approve", "ta_worker")
# Accessibles sans session : se connecter, et enregistrer une clé avec un code d'invitation.
PUBLIC = {
    "/login",
    "/enroll",
    "/api/login/start",
    "/api/login",
    "/api/keys/authorise/start",
    "/api/keys/authorise",
    "/api/keys/start",
    "/api/keys",
}
HOSTILE = (
    "'; DROP TABLE proposal; --",
    '" OR 1=1 --',
    "$(touch /tmp/x)",
    "../../run/secrets/ta_admin",
    "{{7*7}}",
    "%s%n\u202e",
    "x" * 5000,
)


def _routes(found: Browser) -> list[APIRoute]:
    return [route for route in found.http.app.routes if isinstance(route, APIRoute)]  # type: ignore[attr-defined]


def test_every_console_route_but_the_listed_ones_needs_a_session(browser: Browser) -> None:
    routes = _routes(browser)
    assert {route.path for route in routes} > PUBLIC
    for route in routes:
        names = {item.call.__name__ for item in route.dependant.dependencies if item.call}  # type: ignore[attr-defined]
        assert ("session" in names) is (route.path not in PUBLIC), route.path
        # Aucune route ne modifie par simple lecture, ni ne lit par écriture.
        assert route.methods == ({"POST"} if route.path.startswith("/api/") else {"GET"})


def test_no_route_answers_another_site(browser: Browser) -> None:
    for route in _routes(browser):
        path = route.path.replace("{", "").replace("}", "")
        if "POST" in (route.methods or ()):
            answer = browser.post(path, Origin="https://exemple.fr")
        else:
            answer = browser.http.get(path, headers={"Host": "exemple.fr"})
        assert answer.status_code == 403, path


def _strings(schema: dict[str, Any]) -> list[str]:
    return [
        name
        for name, found in schema.get("properties", {}).items()
        if '"type": "string"' in json.dumps(found)
    ]


def _count(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: connection.scalar(text(f"SELECT count(*) FROM {table}")) or 0 for table in TABLES
        }


def test_hostile_text_in_any_tool_changes_nothing(agents: Agents) -> None:
    """Aucun outil ne transmet un texte à la base comme une commande, ni ne montre d'erreur SQL."""
    before = _count(agents.admin)
    tried = 0
    servers: tuple[Agent, ...] = (agents.read, agents.approval)
    for server in servers:
        for tool in server.tools():
            names = _strings(tool.input_schema)
            for hostile in HOSTILE if names else ():
                done, _, shown = server.call(tool.name, **dict.fromkeys(names, hostile))
                tried += 1
                assert "DATABASE" not in shown
                assert "Traceback" not in shown
                assert "SELECT" not in shown
                assert not (done and "propose" in tool.name)
    assert tried > 50
    assert _count(agents.admin) == before


def test_every_table_is_protected(clean_engine: Engine) -> None:
    """Une table ajoutée sans protection ferait échouer cet essai."""
    with clean_engine.connect() as connection:
        found = connection.scalars(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        ).all()
        assert set(found) == {*TABLES, "alembic_version"}
        version = connection.scalar(text("SELECT version_num FROM alembic_version"))
        # BEFORE (2) + DELETE (8) + UPDATE (16) + TRUNCATE (32), par instruction, et actif.
        protected = connection.scalars(
            text(
                "SELECT tgrelid::regclass::text FROM pg_trigger"
                " WHERE tgtype = 58 AND tgenabled = 'O'"
            )
        ).all()
    assert set(protected) == set(TABLES)
    assert version == SCHEMA_VERSION


def test_services_hold_no_power_beyond_read_and_insert(clean_engine: Engine) -> None:
    with clean_engine.connect() as connection:
        rights = connection.scalars(
            text(
                "SELECT DISTINCT privilege_type FROM information_schema.role_table_grants"
                " WHERE grantee = ANY(:services)"
            ),
            {"services": list(SERVICES)},
        ).all()
        assert set(rights) == {"SELECT", "INSERT"}
        public = connection.scalar(
            text(
                "SELECT count(*) FROM information_schema.role_table_grants"
                " WHERE grantee = 'PUBLIC' AND table_schema = 'public'"
            )
        )
        powers = connection.scalar(
            text(
                "SELECT count(*) FROM pg_roles WHERE rolname LIKE 'ta\\_%' AND (rolsuper OR"
                " rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication)"
            )
        )
        members = connection.scalar(
            text(
                "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid = m.member"
                " WHERE r.rolname LIKE 'ta\\_%'"
            )
        )
        elevated = connection.scalar(
            text(
                "SELECT count(*) FROM pg_proc"
                " WHERE prosecdef AND pronamespace = 'public'::regnamespace"
            )
        )
    assert (public, powers, members, elevated) == (0, 0, 0, 0)


@pytest.mark.parametrize("role", SERVICES)
def test_services_cannot_run_programs_or_read_files(clean_engine: Engine, role: str) -> None:
    for statement in (
        "COPY audit_log TO PROGRAM 'cat'",
        "COPY portfolio FROM '/etc/passwd'",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT lo_import('/etc/passwd')",
        "CREATE EXTENSION dblink",
    ):
        with clean_engine.connect() as connection:
            connection.exec_driver_sql(f"SET SESSION AUTHORIZATION {role}")
            with pytest.raises(Exception, match="permission denied"):
                connection.exec_driver_sql(statement)
