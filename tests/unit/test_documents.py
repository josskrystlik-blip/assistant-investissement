"""DOC-002 : ce que les documents affirment se vérifie dans le code."""

import argparse
import re
from pathlib import Path

import pytest
import yaml
from fastapi.routing import APIRoute
from sqlalchemy import create_engine

from trading_assistant.entrypoints.cli.main import _parser
from trading_assistant.entrypoints.console.app import create_app
from trading_assistant.shared.clock import SystemClock

ROOT = Path(__file__).parents[2]
DOCS = ROOT / "docs"
PAGES = [*ROOT.glob("*.md"), *DOCS.rglob("*.md"), *(ROOT / "assistant").rglob("*.md")]
REQUIRED = """README.md CLAUDE.md CHANGELOG.md docs/ARCHITECTURE.md docs/ARCHITECTURE_DECISIONS.md
docs/SECURITY.md docs/TRADING_RULES.md docs/API.md docs/MCP_TOOLS.md docs/TEST_STRATEGY.md
docs/DEPLOYMENT.md docs/OPERATIONS.md docs/REQUIREMENTS_TRACEABILITY.md docs/DATA_MODEL.md
docs/EXISTING_PROJECT_AUDIT.md docs/COMPONENT_SELECTION.md docs/THIRD_PARTY_DEPENDENCIES.md
docs/SECURITY_INITIAL_ASSESSMENT.md docs/TRADING_PLATFORM_INTEGRATION.md""".split()
TESTS = {path.name for path in (ROOT / "tests").rglob("test_*.py")}
LOTS = 11


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def rows(content: str, prefix: str) -> dict[str, list[str]]:
    """Lignes de tableau dont la première cellule commence par ce préfixe."""
    found: dict[str, list[str]] = {}
    for line in content.splitlines():
        cells = [cell.strip() for cell in line.strip("| ").split(" | ")]
        if line.startswith(f"| {prefix}"):
            assert cells[0] not in found, cells[0]
            found[cells[0]] = cells
    return found


def commands() -> set[str]:
    actions = _parser()._actions
    (found,) = [a for a in actions if isinstance(a, argparse._SubParsersAction)]
    return set(found.choices)


def test_every_requested_document_exists() -> None:
    assert [name for name in REQUIRED if len(read(name)) < 200] == []


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.name)
def test_links_lead_somewhere(page: Path) -> None:
    for target in re.findall(r"\]\(([^)#\s]+)[^)]*\)", page.read_text(encoding="utf-8")):
        if "://" not in target:
            assert (page.parent / target).exists(), target


def test_commands_in_the_documents_exist() -> None:
    services = yaml.safe_load(read("compose.yaml"))["services"]
    known = commands()
    seen = 0
    for page in PAGES:
        for service, word in re.findall(
            r"docker compose run --rm(?: -T)? ([a-z-]+)(?: ([a-z]+(?:-[a-z]+)*))?",
            page.read_text(encoding="utf-8"),
        ):
            assert service in services, (page.name, service)
            if services[service].get("entrypoint") == ["ta"]:
                assert word in known, (page.name, word)
                seen += 1
    assert seen > 30


def test_every_route_and_command_is_documented() -> None:
    page = read("docs/API.md")
    app = create_app(create_engine("postgresql+psycopg://x@127.0.0.1:1/x"), SystemClock(), 8765)
    for route in app.routes:
        if isinstance(route, APIRoute):
            (method,) = route.methods or ()
            assert f"`{method} {route.path}`" in page, route.path
    for command in commands():
        assert f"`{command}`" in page, command


def test_local_addresses_in_the_documents_exist() -> None:
    app = create_app(create_engine("postgresql+psycopg://x@127.0.0.1:1/x"), SystemClock(), 8765)
    pages = {
        route.path
        for route in app.routes
        if isinstance(route, APIRoute) and "GET" in (route.methods or ()) and "{" not in route.path
    }
    found = {
        (port, path or "/")
        for page in PAGES
        for port, path in re.findall(
            r"http://localhost:(\d+)(/[a-z/-]*)?", page.read_text(encoding="utf-8")
        )
    }
    assert found == {("8765", path) for path in pages} | {("8766", "/")}


def test_every_requirement_has_its_proof() -> None:
    found = rows(read("docs/REQUIREMENTS_TRACEABILITY.md"), "REQ-")
    assert list(found) == [f"REQ-{number:03}" for number in range(1, 72)]
    for name, cells in found.items():
        status = cells[7]
        assert status in {"Vérifiée", "Implémentée", "Hors périmètre"}, name
        cited = set(re.findall(r"test_\w+\.py", cells[5]))
        assert cited <= TESTS, name
        if status == "Vérifiée":
            assert cited or re.search(r"`make \w+`|`ci\.yml`", cells[5]), name


def test_every_threat_has_its_proof() -> None:
    page = read("docs/SECURITY.md")
    found = rows(page, "T-")
    assert list(found) == [f"T-{number:02}" for number in range(1, 18)]
    for name, cells in found.items():
        cited = set(re.findall(r"test_\w+\.py", cells[3]))
        assert cited <= TESTS, name
        assert cited or "`ci.yml`" in cells[3], name
    assert rows(page, "RA-")


@pytest.mark.parametrize("lot", range(1, LOTS + 1))
def test_every_lot_has_its_report(lot: int) -> None:
    content = read(f"docs/reports/L{lot}.md")
    for number in range(1, 9):
        assert re.search(rf"^(?:## )?{number}\. ", content, re.MULTILINE), number


def test_the_version_is_the_same_everywhere() -> None:
    (version,) = re.findall(r'^version = "(.+)"$', read("pyproject.toml"), re.MULTILINE)
    assert f"## {version} " in read("CHANGELOG.md")
    assert f"version {version}" in read("site/index.html")
