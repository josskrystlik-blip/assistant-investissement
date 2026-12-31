"""UNIT-010, INT-010 à INT-013, SEC-011 et SEC-012 : lecture stricte et minimisation."""

from pathlib import Path

import pytest

from tests.builders import eur
from trading_assistant.portfolio.adapters.manual_csv import CsvImportAdapter
from trading_assistant.portfolio.adapters.trade_republic import COLUMNS, TradeRepublicReadAdapter
from trading_assistant.portfolio.domain.instrument import AssetClass
from trading_assistant.portfolio.domain.ledger import rebuild
from trading_assistant.portfolio.ports import Capability, Origin, ReadsTransactions
from trading_assistant.shared import strict_csv
from trading_assistant.shared.errors import ImportRefusedError

FIXTURES = Path(__file__).parents[1] / "fixtures"
EXPORT = (FIXTURES / "export.csv").read_bytes()
MANUAL = (FIXTURES / "manuel.csv").read_bytes()
OFFICIAL = TradeRepublicReadAdapter()
FALLBACK = CsvImportAdapter()


def test_the_official_export_is_rebuilt() -> None:
    snapshot = rebuild(OFFICIAL.read_transactions(EXPORT))
    assert [
        (p.instrument.asset_class, p.instrument.symbol, str(p.quantity), p.cost)
        for p in snapshot.positions
    ] == [
        (AssetClass.CRYPTO, "ETH", "0.0401", None),
        (AssetClass.FUND, "IE00BK5BQT80", "2", eur("201")),
        (AssetClass.STOCK, "US0378331005", "3", eur("150.75")),
    ]
    assert [(c.account, str(c.balance)) for c in snapshot.cash] == [
        ("DEFAULT", "538.31 EUR"),
        ("PEA", "500 EUR"),
    ]


def test_personal_data_is_dropped_on_reading() -> None:
    text = repr(OFFICIAL.read_transactions(EXPORT))
    for private in ("Camille", "IBAN-FICTIF", "REF-FICTIVE", "COMMERCE", "5411", "Virement"):
        assert private in EXPORT.decode()
        assert private not in text


def test_the_fallback_format() -> None:
    snapshot = rebuild(FALLBACK.read_transactions(MANUAL))
    assert [(p.instrument.symbol, str(p.quantity), p.cost) for p in snapshot.positions] == [
        ("ETH", "0.25", eur("450")),
        ("IE00BK5BQT80", "2", eur("201")),
    ]
    assert str(snapshot.cash[0].balance) == "799 EUR"
    assert snapshot.issues == ()


def line(**cells: str) -> bytes:
    """Une seule ligne d'export valable, modifiée par `cells`."""
    values = {
        "datetime": "2026-01-06T10:00:00Z",
        "account_type": "DEFAULT",
        "category": "TRADING",
        "type": "BUY",
        "asset_class": "STOCK",
        "name": "Apple",
        "symbol": "US0378331005",
        "shares": "1",
        "amount": "-10",
        "currency": "EUR",
        "transaction_id": "secret-7f3a",
    } | cells
    row = ",".join(f'"{values.get(column, "")}"' for column in COLUMNS)
    return (",".join(COLUMNS) + "\n" + row + "\n").encode()


def test_the_reference_line_is_valid() -> None:
    assert len(OFFICIAL.read_transactions(line())) == 1
    assert len(OFFICIAL.read_transactions(b"\xef\xbb\xbf" + line())) == 1


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("shares", "1,5"),
        ("shares", "1e3"),
        ("shares", "=1+1"),
        ("shares", "NaN"),
        ("shares", "0.1234567890123456789"),
        ("amount", "-10.00 €"),
        ("amount", "10"),
        ("price", "-1"),
        ("fx_rate", "abc"),
        ("datetime", "06/01/2026 10:00"),
        ("datetime", "2026-01-06T10:00:00"),
        ("datetime", ""),
        ("asset_class", "NFT"),
        ("symbol", "US0378331006"),
        ("symbol", ""),
        ("currency", "euro"),
        ("category", "AUTRE"),
        ("category", ""),
        ("type", ""),
        ("account_type", ""),
        ("transaction_id", ""),
        ("transaction_id", "a b"),
    ],
)
def test_a_bad_value_refuses_the_file_without_quoting_it(column: str, value: str) -> None:
    with pytest.raises(ImportRefusedError, match="ligne 2") as caught:
        OFFICIAL.read_transactions(line(**{column: value}))
    if value:
        assert value not in str(caught.value).removeprefix("ligne 2")
    assert "secret-7f3a" not in str(caught.value)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "colonnes"),
        (line().replace(b",", b";"), "colonnes"),
        (line().replace(b"mcc_code", b"nouveau"), "colonnes"),
        (line().splitlines()[0], "aucune transaction"),
        (line() + line().splitlines()[1], "deux fois"),
        (line() + b"a,b\n", "nombre de colonnes"),
        (line() + b'"a"b,\n', "CSV invalide"),
        (b"\xff\xfe", "UTF-8"),
        (b"x" * (strict_csv.MAX_BYTES + 1), "volumineux"),
    ],
)
def test_a_bad_file_is_refused(content: bytes, message: str) -> None:
    with pytest.raises(ImportRefusedError, match=message):
        OFFICIAL.read_transactions(content)


def test_too_many_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(strict_csv, "MAX_ROWS", 2)
    with pytest.raises(ImportRefusedError, match="trop de lignes"):
        OFFICIAL.read_transactions(EXPORT)


@pytest.mark.parametrize(
    ("before", "after", "message"),
    [
        (b"DEPOSIT", b"VIREMENT", "inconnue"),
        (b",1000,", b",-1000,", "signe"),
        (b"DEPOSIT", b"WITHDRAWAL", "signe"),
        (b"EUR,900", b"EUR,-900", "co"),
    ],
)
def test_the_fallback_format_is_strict_too(before: bytes, after: bytes, message: str) -> None:
    with pytest.raises(ImportRefusedError, match=message):
        FALLBACK.read_transactions(MANUAL.replace(before, after))


@pytest.mark.parametrize(
    ("adapter", "origin"), [(OFFICIAL, Origin.OFFICIAL), (FALLBACK, Origin.MANUAL)]
)
def test_adapters_do_only_what_they_declare(adapter: ReadsTransactions, origin: Origin) -> None:
    detail = adapter.capabilities()
    assert set(detail) == {Capability.READ_TRANSACTIONS}
    assert detail[Capability.READ_TRANSACTIONS].origin is origin
    public = {name for name in dir(adapter) if not name.startswith("_")}
    assert public == {"capabilities", "format_version", "read_transactions"}


def test_no_execution_capability_exists() -> None:
    assert [capability.value for capability in Capability] == [
        "READ_TRANSACTIONS",
        "SIMULATE_EXECUTION",
    ]
