"""INT-014 à INT-016, SEC-013 : import atomique, idempotent, droits, commandes et contrôle guidé."""

import io
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from tests.builders import eur
from tests.conftest import TABLES, become
from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.portfolio.adapters.manual_csv import CsvImportAdapter
from trading_assistant.portfolio.adapters.postgres import PostgresPortfolioStore
from trading_assistant.portfolio.adapters.trade_republic import TradeRepublicReadAdapter
from trading_assistant.portfolio.application.service import ImportResult, PortfolioService
from trading_assistant.portfolio.domain.control import Blocker, ControlBalance
from trading_assistant.portfolio.ports import ReadsTransactions
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.errors import (
    AppError,
    ImportRefusedError,
    LedgerError,
    PortfolioError,
)
from trading_assistant.shared.money import Quantity

FIXTURES = Path(__file__).parents[1] / "fixtures"
EXPORT = (FIXTURES / "export.csv").read_bytes()
HEADER, *ROWS = EXPORT.splitlines(keepends=True)
CLOCK = FixedClock(datetime(2026, 4, 1, tzinfo=UTC))
OFFICIAL = TradeRepublicReadAdapter()
HELD = {
    "ETH": Quantity.of("0.0401"),
    "IE00BK5BQT80": Quantity.of("2"),
    "US0378331005": Quantity.of("3"),
}


def service(connection: Connection) -> PortfolioService:
    audit = AuditLog(PostgresAuditStore(connection), CLOCK)
    return PortfolioService(PostgresPortfolioStore(connection), audit, CLOCK, "test")


def load(engine: Engine, content: bytes, adapter: ReadsTransactions = OFFICIAL) -> ImportResult:
    with engine.begin() as connection:
        become(connection, "ta_worker")
        portfolio = service(connection)
        if connection.scalar(text("SELECT count(*) FROM portfolio")) == 0:
            portfolio.create("principal", OFFICIAL.format_version)
        return portfolio.import_file("principal", adapter, content)


def counts(engine: Engine) -> list[int]:
    with engine.connect() as connection:
        return [connection.scalar(text(f"SELECT count(*) FROM {t}")) or 0 for t in TABLES]


def test_from_import_to_a_controlled_portfolio(clean_engine: Engine) -> None:
    assert load(clean_engine, EXPORT) == ImportResult(False, 10, 10, ())
    with clean_engine.begin() as connection:
        become(connection, "ta_approve")
        portfolio = service(connection)
        view = portfolio.view("principal")
        assert view.blockers == (Blocker.CONTROL_MISSING, Blocker.OPEN_ISSUES)
        assert view.last_import_at == CLOCK.now()
        (issue,) = view.snapshot.issues
        reference = issue.movement.reference

        for cost, message in ((None, "requis"), (eur("-1"), "négatif")):
            with pytest.raises(PortfolioError, match=message):
                portfolio.qualify("principal", reference, cost, "x")
        portfolio.qualify("principal", reference, eur("0"), "récompense")
        with pytest.raises(PortfolioError, match="aucun point"):
            portfolio.qualify("principal", reference, eur("1"), "encore")

        wrong = ControlBalance("DEFAULT", CLOCK.now(), eur("538.30"), HELD)
        assert [d.subject for d in portfolio.record_control("principal", wrong)] == ["EUR"]
        assert Blocker.CONTROL_MISMATCH in portfolio.view("principal").blockers
        good = ControlBalance("DEFAULT", CLOCK.now(), eur("538.31"), HELD)
        assert portfolio.record_control("principal", good) == ()
        pea = ControlBalance("PEA", CLOCK.now(), eur("500"), {})
        assert portfolio.record_control("principal", pea) == ()
        assert portfolio.view("principal").blockers == ()
    with clean_engine.connect() as connection:
        actions = connection.scalars(text("SELECT action FROM audit_log ORDER BY sequence")).all()
        assert actions == [
            "PORTFOLIO_CREATED",
            "TRANSACTIONS_IMPORTED",
            "MOVEMENT_QUALIFIED",
            *["CONTROL_RECORDED"] * 3,
        ]
        AuditLog(PostgresAuditStore(connection), CLOCK).verify()


def test_nothing_personal_reaches_the_database(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT)
    with clean_engine.connect() as connection:
        stored = "".join(
            str(connection.execute(text(f"SELECT * FROM {table}")).all()) for table in TABLES
        )
    assert "Apple" in stored
    for private in ("Camille", "IBAN-FICTIF", "REF-FICTIVE", "COMMERCE", "5411", "Virement"):
        assert private not in stored


def test_imports_are_idempotent(clean_engine: Engine) -> None:
    load(clean_engine, HEADER + b"".join(ROWS[:4]))
    assert load(clean_engine, EXPORT) == ImportResult(False, 10, 6, ())
    before = counts(clean_engine)
    assert load(clean_engine, EXPORT) == ImportResult(True, 10, 0, ())
    assert counts(clean_engine) == before
    # Mêmes transactions, autre fichier : rien de neuf.
    assert load(clean_engine, HEADER + b"".join(reversed(ROWS))).new_count == 0


def test_a_vanished_transaction_is_reported(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT)
    result = load(clean_engine, HEADER + b"".join(ROWS[:2] + ROWS[3:]))
    assert len(result.missing_references) == 1


@pytest.mark.parametrize(
    ("content", "error"),
    [
        (EXPORT.replace(b'"-200.00"', b'"-201.00"'), ImportRefusedError),
        (EXPORT.replace(b"2026-03-20T", b"2027-03-20T"), ImportRefusedError),
        (EXPORT + ROWS[4].replace(b"0005", b"0011").replace(b"-0.25", b"-9.25"), LedgerError),
        (EXPORT + b"x\n", ImportRefusedError),
    ],
)
def test_a_refused_file_changes_nothing(
    clean_engine: Engine, content: bytes, error: type[AppError]
) -> None:
    load(clean_engine, EXPORT)
    before = counts(clean_engine)
    with pytest.raises(error):
        load(clean_engine, content)
    assert counts(clean_engine) == before


def test_requests_that_make_no_sense(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT)
    with pytest.raises(ImportRefusedError, match="n'accepte que"):
        load(clean_engine, (FIXTURES / "manuel.csv").read_bytes(), CsvImportAdapter())
    with clean_engine.connect() as connection:
        portfolio = service(connection)
        with pytest.raises(PortfolioError, match="existe déjà"):
            portfolio.create("principal", "x")
        with pytest.raises(PortfolioError, match="invalide"):
            portfolio.create("", "x")
        with pytest.raises(PortfolioError, match="inconnu"):
            portfolio.view("autre")
        future = ControlBalance("DEFAULT", datetime(2027, 1, 1, tzinfo=UTC), eur("0"), {})
        with pytest.raises(PortfolioError, match="futur"):
            portfolio.record_control("principal", future)
        absent = ControlBalance("JUNIOR", CLOCK.now(), eur("0"), {})
        with pytest.raises(PortfolioError, match="aucun mouvement"):
            portfolio.record_control("principal", absent)


def test_an_unconfirmed_effect_takes_no_cost(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT.replace(b'"TRANSFER_IN"', b'"INCONNU"'))
    with clean_engine.begin() as connection:
        become(connection, "ta_approve")
        portfolio = service(connection)
        reference = portfolio.view("principal").snapshot.issues[1].movement.reference
        with pytest.raises(PortfolioError, match="sans coût"):
            portfolio.qualify("principal", reference, eur("1"), "x")
        portfolio.qualify("principal", reference, None, "vérifié")
        assert len(portfolio.view("principal").snapshot.issues) == 1


def test_an_instrument_never_changes_class(clean_engine: Engine) -> None:
    load(clean_engine, HEADER + ROWS[0] + ROWS[1])
    with clean_engine.begin() as connection:
        become(connection, "ta_worker")
        portfolio = service(connection)
        portfolio.create("autre", OFFICIAL.format_version)
        with pytest.raises(ImportRefusedError, match="contradictoire"):
            portfolio.import_file(
                "autre", OFFICIAL, HEADER + ROWS[1].replace(b'"FUND"', b'"STOCK"')
            )


WRITERS = {
    **dict.fromkeys(TABLES[1:5], ("ta_worker",)),
    **dict.fromkeys(TABLES[5:8], ("ta_approve",)),
    "source_snapshot": ("ta_worker",),
    "listing_candidate": ("ta_worker",),
    "listing": ("ta_approve",),
    "price_bar": ("ta_worker",),
    "risk_profile": ("ta_approve",),
    "proposal": ("ta_propose",),
    "risk_verdict": (
        "ta_propose",
        "ta_approve",
    ),
    "proposal_event": (
        "ta_propose",
        "ta_approve",
        "ta_worker",
    ),
    "enrolment": (),
    "challenge": ("ta_approve",),
    "credential": ("ta_approve",),
    "credential_revocation": (),
    "signature": ("ta_approve",),
    "approval": ("ta_approve",),
    "execution": ("ta_approve",),
    "reconciliation": ("ta_approve",),
    "execution_closure": ("ta_approve",),
    "simulation_reset": ("ta_approve",),
    "halt_event": (
        "ta_propose",
        "ta_approve",
        "ta_worker",
    ),
    **dict.fromkeys(("news_fetch", "news_item", "news_mention"), ("ta_worker",)),
    **dict.fromkeys(("analysis", "analysis_reading", "analysis_news"), ("ta_propose",)),
    **dict.fromkeys(("strategy_plan", "strategy_run"), ("ta_approve",)),
}


@pytest.mark.parametrize("table", TABLES[1:])
def test_history_is_append_only_and_agents_only_read(clean_engine: Engine, table: str) -> None:
    for role in ("ta_read", "ta_propose", "ta_approve", "ta_worker"):
        for statement in (f"DELETE FROM {table}", f"TRUNCATE {table}"):
            with clean_engine.connect() as connection:
                become(connection, role)
                with pytest.raises(ProgrammingError, match="permission denied"):
                    connection.exec_driver_sql(statement)
    with clean_engine.connect() as connection:
        rights = {
            role: connection.scalar(
                text(f"SELECT has_table_privilege('{role}', '{table}', 'INSERT')")
            )
            for role in ("ta_read", "ta_propose", "ta_approve", "ta_worker")
        }
        updates = connection.scalar(
            text(
                "SELECT bool_or(has_any_column_privilege(r, :table, 'UPDATE')) FROM"
                " unnest(ARRAY['ta_read', 'ta_propose', 'ta_approve', 'ta_worker']) r"
            ),
            {"table": table},
        )
        assert rights == {role: role in WRITERS[table] for role in rights}
        assert updates is False
        become(connection, "ta_admin")
        with pytest.raises(DBAPIError, match="ajout seul"):
            connection.exec_driver_sql(f"DELETE FROM {table}")


@pytest.mark.usefixtures("environment")
def test_commands(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def run(*arguments: str) -> tuple[int, str]:
        code = cli.main([*arguments, "--portfolio", "principal"])
        return code, capsys.readouterr().out

    monkeypatch.setattr(cli.sys, "stdin", io.TextIOWrapper(io.BytesIO(HEADER + ROWS[0])))
    assert run("import", "-", "--create")[0] == 0
    code, output = run("import", str(FIXTURES / "export.csv"))
    assert (code, output.splitlines()[0]) == (0, "10 transactions lues, 9 nouvelles.")
    assert "déjà importé" in run("import", str(FIXTURES / "export.csv"))[1]
    partial = tmp_path / "partiel.csv"
    partial.write_bytes(HEADER + b"".join(ROWS[:2] + ROWS[3:]))
    assert "absentes" in run("import", str(partial))[1]

    output = run("show")[1]
    assert "ETH | Ethereum | 0.0401 | coût inconnu" in output
    assert "État : CONTROL_MISSING, OPEN_ISSUES" in output
    found = re.search(r"([0-9a-f]{16}) \| COST_UNKNOWN", output)
    assert found is not None
    assert run("qualify", found[1], "--cost", "0", "--note", "staking")[0] == 0

    held = [f"--position={symbol}={quantity}" for symbol, quantity in HELD.items()]
    assert run("control", "--cash", "538.31", *held) == (0, "Aucun écart.\n")
    code, output = run("control", "--cash", "1", *held, "--as-of", "2026-04-01T00:00:00+02:00")
    assert code == 3
    assert "EUR : 1 EUR / 538.31 EUR" in output
    assert run("control", "--cash", "1", held[0], held[0])[0] == 2
    assert run("control", "--account", "PEA", "--cash", "500")[0] == 0
    assert run("control", "--cash", "538.31", *held)[0] == 0
    assert run("show")[1].endswith("État : contrôlé\n")


@pytest.mark.usefixtures("environment")
def test_command_errors_are_clean(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def failure(*arguments: str) -> str:
        assert cli.main([*arguments, "--portfolio", "principal"]) == 1
        code = json.loads(capsys.readouterr().err)["code"]
        assert isinstance(code, str)
        return code

    assert failure("show") == "PORTFOLIO_REQUEST"
    assert failure("import", "/absent.csv") == "FILE_UNREADABLE"
    for option in ("--position=ETH", "--position=ETH=-1", "--cash=1,5", "--as-of=hier"):
        with pytest.raises(SystemExit):
            cli.main(["control", "--portfolio", "x", "--cash", "1", option])
    monkeypatch.setenv("TA_DB_NAME", "postgres")
    capsys.readouterr()
    assert failure("show") == "DATABASE"


@pytest.mark.usefixtures("environment")
def test_guided_review(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def run(*arguments: str, answers: tuple[str, ...] = ()) -> tuple[int, str]:
        typed = io.TextIOWrapper(io.BytesIO("".join(f"{a}\n" for a in answers).encode()))
        monkeypatch.setattr("sys.stdin", typed)
        code = cli.main([*arguments, "--portfolio", "principal"])
        assert typed.read() == "", "réponses non lues"
        return code, capsys.readouterr().out

    for _ in range(2):  # créé une fois, puis réutilisé
        code, _output = run("import", str(FIXTURES / "export.csv"), "--create-if-missing")
        assert code == 0

    later = ("",)  # « plus tard »
    default = ("538,31 €", "0,0401", "2", "3", "")
    # Interrompu : ni la réponse définitive, ni le contrôle ne sont gardés.
    code, output = run("review", answers=("0", "oui", "538,31"))
    assert (code, "aucune réponse n'est enregistrée" in output) == (3, True)
    assert "État : CONTROL_MISSING, OPEN_ISSUES" in run("show")[1]

    # Rien n'est soufflé avant la réponse.
    code, output = run("review", answers=(*later, *later, *later))
    assert code == 3
    assert "538.31" not in output
    assert "500" not in output

    # Une valeur ambiguë ou négative est redemandée ; « non » n'enregistre pas la réponse.
    wrong = ("1.538,31", "538,31", "-1", "0,0401", "2", "3", "xx", "1", "")
    code, output = run("review", answers=("-1", "0", "non", *wrong, "500", ""))
    assert code == 3
    assert output.count("Nombre illisible") == 3
    assert "XX : 1 / 0" in output
    assert "État : CONTROL_MISMATCH, OPEN_ISSUES" in output

    code, output = run("review", answers=("0", "oui", *default, "500", ""))
    assert code == 0, output
    assert "État : contrôlé" in output
    assert "rien à faire" in run("review")[1]


@pytest.mark.usefixtures("environment")
def test_guided_review_of_an_unknown_type(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def review(*answers: str) -> tuple[int, str]:
        typed = io.TextIOWrapper(io.BytesIO("".join(f"{a}\n" for a in answers).encode()))
        monkeypatch.setattr("sys.stdin", typed)
        code = cli.main(["review", "--portfolio", "principal"])
        return code, capsys.readouterr().out

    unknown = tmp_path / "inconnu.csv"
    assert b"CUSTOMER_INBOUND" in ROWS[0]
    unknown.write_bytes(HEADER + ROWS[0].replace(b"CUSTOMER_INBOUND", b"TYPE_INCONNU"))
    assert cli.main(["import", str(unknown), "--create", "--portfolio", "principal"]) == 0
    code, output = review("", "")
    assert "Type inconnu" in output
    assert (code, output.splitlines()[-1]) == (3, "État : CONTROL_MISSING, OPEN_ISSUES")
    assert review("oui", "")[1].endswith("État : CONTROL_MISSING\n")
