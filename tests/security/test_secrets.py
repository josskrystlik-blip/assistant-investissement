"""SEC-031, SEC-032 et CI-002 : aucun secret journalisé, aucun accès à Trade Republic."""

import io
import json
import re
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
import structlog

from trading_assistant.shared.config import Settings
from trading_assistant.shared.logging import MASK, configure_logging

ROOT = Path(__file__).parents[2]
FORBIDDEN_PACKAGES = re.compile(r"(^|[-_])(pytr|finatic|traderepublic|trade-republic)")


@pytest.fixture
def output() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    configure_logging(stream)
    yield stream
    structlog.reset_defaults()


def test_sensitive_values_are_masked(output: io.StringIO) -> None:
    structlog.get_logger().info(
        "import de FR7612345678901234567890123",
        pin="1234",
        counterparty_iban="x-iban",
        nested={"api_key": "x-cle", "list": [{"db_password": "x-mdp"}]},
        text="compte DE89 3704 0044 0532 0130 00",
        url="postgresql://ta:x-url@db/x",
        call="GET https://x.test/eod?from=1&api_token=x-jeton&fmt=json",
        shipping="visible",
        opinion="visible",
        count=3,
        cause=ValueError("FR7612345678901234567890123"),
    )
    line = json.loads(output.getvalue())
    for secret in ("1234", "x-iban", "x-cle", "x-mdp", "FR76", "DE89", "0532", "x-url", "x-jeton"):
        assert secret not in output.getvalue()
    assert line["pin"] == MASK
    assert line["count"] == 3
    assert line["shipping"] == line["opinion"] == "visible"


def test_exceptions_are_masked_too(output: io.StringIO) -> None:
    try:
        raise ValueError("compte FR7612345678901234567890123")
    except ValueError:
        structlog.get_logger().exception("échec")
    assert "ValueError" in output.getvalue()
    assert "FR76" not in output.getvalue()


def test_no_trade_republic_credential_in_the_settings() -> None:
    allowed = {"db_host", "db_port", "db_name", "db_user", "db_password", "db_password_file"} | {
        "eodhd_token",
        "eodhd_token_file",
        "console_bind",
        "console_port",
        "dashboard_bind",
        "dashboard_port",
        "dashboard_code_file",
        "benchmark",
    }
    assert set(Settings.model_fields) == allowed


def test_forbidden_packages_are_absent() -> None:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    names = [package["name"] for package in lock["package"]]
    assert "sqlalchemy" in names
    assert [name for name in names if FORBIDDEN_PACKAGES.search(name)] == []


def test_the_code_never_names_a_trade_republic_address() -> None:
    sources = [*(ROOT / "src").rglob("*.py"), ROOT / "compose.yaml"]
    assert [p.name for p in sources if "traderepublic.com" in p.read_text(encoding="utf-8")] == []
