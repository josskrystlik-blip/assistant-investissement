import hashlib
import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from trading_assistant.shared.canonical import canonical_json, sha256_hex
from trading_assistant.shared.clock import FixedClock, SystemClock, iso_utc
from trading_assistant.shared.config import Settings
from trading_assistant.shared.errors import InvalidValueError

texts = st.text(st.characters(exclude_categories=["Cs"], exclude_characters="\x00"))
values = st.recursive(
    st.none() | st.booleans() | st.integers(-(2**53) + 1, 2**53 - 1) | texts,
    lambda children: st.lists(children) | st.dictionaries(texts, children),
    max_leaves=20,
)


@given(values)
def test_canonical_json_is_valid_and_stable(value: object) -> None:
    text = canonical_json(value)  # type: ignore[arg-type]
    assert json.loads(text) == value
    assert canonical_json(json.loads(text)) == text


def test_rfc8785_vectors() -> None:
    # Ordre des clés de la RFC 8785, section 3.2.3 : unités UTF-16, pas points de code.
    value = {"€": 1, "\r": 2, "\ufb33": 3, "1": 4, "😀": 5, "\x80": 6, "ö": 7}
    assert list(json.loads(canonical_json(value)).values()) == [2, 4, 6, 7, 1, 5, 3]
    assert canonical_json('€$\x0f\nA\'B"\\\\"/') == '"€$\\u000f\\nA\'B\\"\\\\\\\\\\"/"'
    assert sha256_hex({"b": 1, "a": []}) == hashlib.sha256(b'{"a":[],"b":1}').hexdigest()


@pytest.mark.parametrize("bad", [1.0, 2**53, "\ud800", "a\x00", {1: "a"}, b"x", {"a": {1.5}}])
def test_ambiguous_values_have_no_digest(bad: object) -> None:
    with pytest.raises(InvalidValueError):
        sha256_hex(bad)  # type: ignore[arg-type]


def test_clock_is_always_utc() -> None:
    assert SystemClock().now().tzinfo is UTC
    paris = timezone(timedelta(hours=1))
    assert iso_utc(datetime(2027, 1, 1, 0, 30, tzinfo=paris)) == "2026-12-31T23:30:00.000000Z"
    with pytest.raises(InvalidValueError):
        FixedClock(datetime(2027, 1, 1)).now()  # noqa: DTZ001


def test_password_comes_from_a_file_and_stays_hidden(tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.write_text("valeur-fictive\n", encoding="utf-8")
    settings = Settings(db_user="ta_read", db_password_file=secret)
    assert settings.database_url().password == "valeur-fictive"  # noqa: S105
    assert "valeur-fictive" not in repr(settings) + str(settings.database_url())


def test_the_price_key_comes_from_a_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "cle"
    path.write_text("cle-fictive\n", encoding="utf-8")
    monkeypatch.setenv("TA_DB_USER", "x")
    monkeypatch.setenv("TA_EODHD_TOKEN_FILE", str(path))
    key = Settings().eodhd_key()
    assert key is not None
    assert key.get_secret_value() == "cle-fictive"
    assert "cle-fictive" not in repr(Settings())
