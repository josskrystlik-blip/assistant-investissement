"""FUNC-001, SEC-005 et SEC-010 : simulation, déclaration, rapprochement et blocages."""

import re
from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.authenticator import PORT, SignedUser, SoftKey
from tests.builders import eur
from tests.conftest import become
from tests.integration.test_approval_postgres import add_user, state
from tests.integration.test_decision_postgres import (
    APPLE,
    ETHER,
    NOW,
    REQUEST,
    audit,
    propose,
    ready,
    rules,
    set_prices,
)
from tests.integration.test_portfolio_postgres import EXPORT, HELD
from tests.integration.test_portfolio_postgres import service as portfolio_service
from trading_assistant.approval.adapters.postgres import PostgresApprovalStore
from trading_assistant.decision.domain.state import State
from trading_assistant.decision.ports import OrderRequest
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import execution as cli_execution
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.execution.application.service import Declaration, ExecutionService
from trading_assistant.execution.domain.execution import Deviation, Evidence
from trading_assistant.execution.domain.reconciliation import Status
from trading_assistant.portfolio.adapters.trade_republic import TradeRepublicReadAdapter
from trading_assistant.portfolio.domain.control import ControlBalance
from trading_assistant.risk.domain.operation import Mode, Side
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.errors import (
    ApprovalError,
    ExecutionError,
    HaltedError,
)
from trading_assistant.shared.money import Quantity

__all__ = ["ready"]

REAL = replace(REQUEST, mode=Mode.REAL)
MINUTE = timedelta(minutes=1)
SRC = Path(__file__).parents[2] / "src"


def executions(connection: Connection, now: datetime = NOW) -> ExecutionService:
    become(connection, "ta_approve")
    return wiring.executions(connection, FixedClock(now), "test", PORT)


def paper(connection: Connection) -> dict[str, str]:
    valuation = wiring.reporting(connection, FixedClock(NOW), paper=True).valuation("principal")
    held = {p.position.instrument.symbol: str(p.position.quantity) for p in valuation.positions}
    return held | {"cash": str(valuation.cash)}


def approve(engine: Engine, key: SoftKey, request: OrderRequest, now: datetime = NOW) -> str:
    decision = propose(engine, request, now)
    assert rules(decision) == []
    identifier = decision.record.proposal.id
    with engine.begin() as connection:
        SignedUser(connection, key, now).approve(identifier)
    return identifier


@pytest.fixture
def real(ready: Engine) -> tuple[Engine, SoftKey]:
    """Limites confirmées et soldes contrôlés : le mode réel est ouvert."""
    with ready.begin() as connection:
        user = SignedUser(connection)
        user.confirm_profile()
        for account, cash, held in (("DEFAULT", "538.31", HELD), ("PEA", "500", {})):
            control = ControlBalance(account, NOW - 12 * 60 * MINUTE, eur(cash), held)
            assert portfolio_service(connection).record_control("principal", control) == ()
    return ready, user.key


def row(number: int, at: datetime, shares: str, price: str, amount: str) -> bytes:
    kind = "SELL" if shares.startswith("-") else "BUY"
    when = at.strftime("%Y-%m-%dT%H:%M:%S.000Z")
    cells = [when, when[:10], "DEFAULT", "TRADING", kind, "CRYPTO", "Ethereum", "ETH", shares]
    cells += [price, amount, "-1.00", "", "EUR", "", "", "", ""]
    cells += [f"00000000-0000-4000-9000-{number:012d}", "", "", "", ""]
    return (",".join(f'"{cell}"' for cell in cells) + "\n").encode()


def import_rows(engine: Engine, now: datetime, *rows: bytes) -> None:
    with engine.begin() as connection:
        become(connection, "ta_worker")
        service = wiring.audit_log(connection, FixedClock(now))
        portfolio = portfolio_service(connection)
        portfolio._audit, portfolio._clock = service, FixedClock(now)
        portfolio.import_file("principal", TradeRepublicReadAdapter(), EXPORT + b"".join(rows))


def declaration(at: datetime, quantity: str = "0.01", price: str = "2500") -> Declaration:
    return Declaration(Quantity.of(quantity), Decimal(price), eur("1"), at)


def test_a_simulation_changes_only_the_paper_portfolio(ready: Engine) -> None:
    key = add_user(ready)
    identifier = approve(ready, key, REQUEST)
    with ready.begin() as connection:
        service = executions(connection)
        found = service.simulate(identifier)
        assert found is not None
        assert (found.evidence, found.price) == (Evidence.SIMULATED, Decimal(2500))
        assert state(connection, identifier) is State.EXECUTED
        assert service.execution(identifier) == found
        with pytest.raises(ExecutionError, match="plus valable"):
            service.simulate(identifier)
        assert paper(connection)["ETH"] == "0.0501"
        assert paper(connection)["cash"] == "1012.31 EUR"
        real = portfolio_service(connection).view("principal").snapshot
        assert {p.instrument.symbol: str(p.quantity) for p in real.positions}["ETH"] == "0.0401"
        assert service.follow_up("principal").items == ()
        audit(connection, NOW).verify()
    # Les règles tiennent compte de l'achat simulé, mais seulement en simulation.
    measured = {r.rule: r.measured for r in propose(ready).verdict.results}
    assert measured["R-05"] == "986.31 EUR"
    with ready.begin() as connection:
        service = executions(connection, NOW + MINUTE)
        with pytest.raises(ExecutionError, match="raison"):
            service.reset_simulation("principal", " ")
        service.reset_simulation("principal", "nouvel essai")
        assert paper(connection)["ETH"] == "0.0401"


def test_a_limit_out_of_reach_fails(ready: Engine) -> None:
    key = add_user(ready)
    request = replace(REQUEST, limit_price="2400")
    identifier = approve(ready, key, request)
    with ready.begin() as connection:
        assert executions(connection).simulate(identifier) is None
        assert state(connection, identifier) is State.FAILED


def test_a_simulated_sale_that_reality_contradicts(ready: Engine) -> None:
    key = add_user(ready)
    sale = replace(REQUEST, side=Side.SELL, quantity="0.04", max_amount="100")
    identifier = approve(ready, key, sale)
    with ready.begin() as connection:
        executions(connection).simulate(identifier)
        assert paper(connection)["ETH"] == "0.0001"
    assert rules(propose(ready, sale)) == ["R-09"]
    import_rows(ready, NOW + MINUTE, row(1, NOW, "-0.02", "2500", "50"))
    with ready.begin() as connection:
        with pytest.raises(ExecutionError, match="paper-reset"):
            paper(connection)
        executions(connection, NOW + MINUTE).reset_simulation("principal", "x")
        assert paper(connection)["ETH"] == "0.0201"


def test_nothing_runs_without_a_valid_signature(ready: Engine) -> None:
    key = add_user(ready)
    waiting = propose(ready).record.proposal.id
    with ready.connect() as connection:
        with pytest.raises(ExecutionError, match="pas approuvée"):
            executions(connection).simulate(waiting)
        with pytest.raises(ApprovalError, match="sans approbation"):
            wiring.approvals(connection, FixedClock(NOW), "x", PORT).verify(waiting)
        user = SignedUser(connection, key)
        user.approve(waiting)
        with pytest.raises(ExecutionError, match="pas de ce mode"):
            executions(connection).order_sheet(waiting)
        end = NOW + timedelta(minutes=REQUEST.valid_minutes)
        with pytest.raises(ExecutionError, match="plus valable"):
            executions(connection, end).simulate(waiting)
        connection.commit()
        user.approvals.halt("doute")
        with pytest.raises(HaltedError):
            executions(connection).simulate(waiting)
        connection.rollback()
        # Signature altérée par un administrateur : l'approbation ne vaut plus rien.
        connection.exec_driver_sql("RESET SESSION AUTHORIZATION")
        connection.exec_driver_sql("SET session_replication_role = replica")
        connection.exec_driver_sql(
            "UPDATE signature"
            " SET response = replace(response, 'signature\": \"', 'signature\": \"A')"
        )
        with pytest.raises(ApprovalError, match="signature refusée"):
            executions(connection).simulate(waiting)


def test_an_old_price_simulates_nothing(ready: Engine) -> None:
    key = add_user(ready)
    identifier = approve(ready, key, REQUEST)
    set_prices(ready, ETHER, 9999)  # saut invraisemblable corrigé après coup
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql("DELETE FROM price_bar WHERE day > '2026-03-01'")
    with ready.connect() as connection:
        with pytest.raises(ExecutionError, match="cours absent, ancien"):
            executions(connection).simulate(identifier)
        assert state(connection, identifier) is State.APPROVED


def test_a_real_order_from_sheet_to_export(real: tuple[Engine, SoftKey]) -> None:
    engine, key = real
    identifier = approve(engine, key, REAL)
    placed = NOW + 5 * MINUTE
    with engine.begin() as connection:
        service = executions(connection, placed)
        assert service.order_sheet(identifier).proposal.id == identifier
        with pytest.raises(ExecutionError, match="pas de ce mode"):
            service.simulate(identifier)
        assert service.follow_up("principal").items[0].status is Status.TO_PLACE
        for wrong in (NOW - MINUTE, placed + MINUTE):
            with pytest.raises(ExecutionError, match="heure"):
                service.declare(identifier, declaration(wrong))
        service.declare(identifier, declaration(NOW, price="2501"))
        with pytest.raises(ExecutionError, match="déjà enregistré"):
            service.declare(identifier, declaration(NOW))
        assert state(connection, identifier) is State.EXECUTED
        (item,) = service.follow_up("principal").items
        assert (item.status, item.deviations) == (
            Status.DECLARED,
            (Deviation.PRICE, Deviation.AMOUNT),
        )
        assert service.reconcile("principal") == 0
    # L'ordre passé compte dans le risque avant même le prochain export.
    decision = propose(engine, REAL, placed)
    assert rules(decision) == ["R-13"]
    assert {r.rule: r.measured for r in decision.verdict.results}["R-05"] == "986.31 EUR"

    import_rows(engine, placed, row(1, NOW + MINUTE, "0.01", "2499", "-24.99"))
    with engine.begin() as connection:
        service = executions(connection, placed)
        assert service.reconcile("principal") == 1
        assert service.reconcile("principal") == 0
        (item,) = service.follow_up("principal").items
        assert (item.status, item.deviations) == (Status.RECONCILED, ())
        assert item.outcome is not None
        assert item.outcome.gross == eur("24.99")
        audit(connection, NOW).verify()
    assert "R-13" not in rules(propose(engine, REAL, placed))


def test_an_order_never_approved_cannot_be_declared(real: tuple[Engine, SoftKey]) -> None:
    engine, key = real
    approve(engine, key, REAL)
    other = replace(REAL, symbol=APPLE, quantity="0.1", limit_price="50", max_amount="6")
    waiting = propose(engine, other)
    assert waiting.record.state is State.PENDING_APPROVAL
    with engine.connect() as connection:
        service = executions(connection)
        with pytest.raises(ExecutionError, match="jamais été approuvée"):
            service.declare(waiting.record.proposal.id, declaration(NOW))
        with pytest.raises(ExecutionError, match="jamais été approuvée"):
            service.link(waiting.record.proposal.id, ["x"])


def test_an_undeclared_order_is_found_in_the_export(real: tuple[Engine, SoftKey]) -> None:
    engine, key = real
    identifier = approve(engine, key, REAL)
    import_rows(engine, NOW + 9 * MINUTE, row(1, NOW + MINUTE, "0.01", "2500", "-25"))
    with engine.begin() as connection:
        service = executions(connection, NOW + 9 * MINUTE)
        assert service.reconcile("principal") == 1
        assert state(connection, identifier) is State.EXECUTED
        found = service.execution(identifier)
        assert found is not None
        assert found.evidence is Evidence.RECONCILED
        with pytest.raises(ExecutionError, match="aucune déclaration"):
            service.close(identifier, "x")


def test_partial_fills_after_expiry_are_linked_by_hand(real: tuple[Engine, SoftKey]) -> None:
    engine, key = real
    identifier = approve(engine, key, REAL)
    end = NOW + timedelta(minutes=REAL.valid_minutes)
    import_rows(
        engine,
        end + 9 * MINUTE,
        row(1, NOW + MINUTE, "0.004", "2500", "-10"),
        row(2, end + MINUTE, "0.006", "2500", "-15"),
        row(3, NOW + MINUTE, "-0.002", "2500", "5"),
    )
    with engine.begin() as connection:
        become(connection, "ta_approve")
        wiring.decisions(connection, FixedClock(end), "test").expire()
        service = executions(connection, end + 9 * MINUTE)
        assert service.reconcile("principal") == 0
        report = service.follow_up("principal")
        (item,) = report.items
        assert (item.status, len(item.candidates), len(report.outside)) == (
            Status.NOT_PLACED,
            2,
            3,
        )
        references = [m.reference for m in item.candidates]
        sale = next(m.reference for m in report.outside if m.type == "SELL")
        for wrong in ([], ["x"], [sale], [references[0], sale]):
            with pytest.raises(ExecutionError, match="sans rapport"):
                service.link(identifier, wrong)
        service.link(identifier, references)
        (item,) = service.follow_up("principal").items
        # Deux exécutions, donc deux fois 1 € de frais : 27 € pour un plafond de 26 €.
        assert (item.status, item.deviations) == (
            Status.RECONCILED,
            (Deviation.AMOUNT, Deviation.LATE),
        )
        assert state(connection, identifier) is State.EXPIRED  # l'état n'est pas réécrit
        with pytest.raises(ExecutionError, match="déjà rapprochée"):
            service.link(identifier, references)


def test_a_wrong_declaration_is_closed(real: tuple[Engine, SoftKey]) -> None:
    engine, key = real
    identifier = approve(engine, key, REAL)
    with engine.begin() as connection:
        user = SignedUser(connection, key)
        user.approvals.halt("doute")
        service = executions(connection)
        service.declare(identifier, declaration(NOW))  # passé juste avant l'arrêt
        assert state(connection, identifier) is State.CANCELLED
        with pytest.raises(ExecutionError, match="raison"):
            service.close(identifier, " ")
        user.resume()
    assert "R-13" in rules(propose(engine, REAL))
    import_rows(engine, NOW + 9 * MINUTE, row(1, NOW, "0.02", "2500", "-50"))
    with engine.begin() as connection:
        service = executions(connection, NOW + 9 * MINUTE)
        (item,) = service.follow_up("principal").items
        assert item.status is Status.MISSING
        service.close(identifier, "erreur de saisie")
        with pytest.raises(ExecutionError, match="aucune déclaration"):
            service.close(identifier, "x")
        with pytest.raises(ExecutionError, match="clos"):
            service.link(identifier, [m.reference for m in item.candidates])
        assert service.follow_up("principal").items[0].status is Status.CLOSED
        with pytest.raises(ExecutionError, match="portefeuille inconnu"):
            service.follow_up("autre")
    assert "R-13" not in rules(propose(engine, REAL))


def test_the_database_refuses_invented_executions(real: tuple[Engine, SoftKey]) -> None:
    engine, key = real
    simulated, placed = approve(engine, key, REQUEST), approve(engine, key, REAL)
    waiting = propose(
        engine, replace(REQUEST, symbol=APPLE, quantity="0.1", limit_price="50")
    ).record.proposal.id

    def attempt(role: str, *statements: str) -> str:
        with engine.connect() as connection:
            become(connection, role)
            for statement in statements[:-1]:
                connection.exec_driver_sql(statement)
            with pytest.raises(DBAPIError) as caught:
                connection.exec_driver_sql(statements[-1])
            return str(caught.value.orig)

    def execution(identifier: str, evidence: str, quantity: str = "0.01", at: str = "") -> str:
        when = at or str(NOW)
        return (
            f"INSERT INTO execution VALUES ('{identifier}', '{evidence}', {quantity}, 2500, 1,"
            f" '{when}', '{when}', 'x')"
        )

    def event(identifier: str, name: str) -> str:
        return (
            f"INSERT INTO proposal_event SELECT '{identifier}', max(sequence) + 1, '{name}', 'x',"
            f" 'x', '{NOW}' FROM proposal_event WHERE proposal_id = '{identifier}'"
        )

    for role in ("ta_read", "ta_propose", "ta_worker"):
        assert "permission denied" in attempt(role, execution(simulated, "SIMULATED"))
    for identifier, evidence in ((simulated, "DECLARED"), (placed, "SIMULATED")):
        assert "preuve ou date" in attempt("ta_approve", execution(identifier, evidence))
    assert "preuve ou date" in attempt("ta_approve", execution(waiting, "SIMULATED"))
    early = str(NOW - MINUTE)
    assert "preuve ou date" in attempt("ta_approve", execution(placed, "DECLARED", at=early))
    for statement in (
        execution(simulated, "SIMULATED", "0.02"),
        execution(simulated, "SIMULATED", at=str(NOW + timedelta(days=1))),
    ):
        assert "simulation différente" in attempt("ta_approve", statement)
    once = execution(simulated, "SIMULATED")
    assert "duplicate key" in attempt("ta_approve", once, once)
    assert "aucune exécution enregistrée" in attempt("ta_approve", event(placed, "EXECUTED"))
    assert "seul un ordre simulé" in attempt("ta_approve", event(placed, "FAILED"))
    assert "sans rapport" in attempt(
        "ta_approve",
        execution(placed, "DECLARED"),
        f"INSERT INTO reconciliation SELECT portfolio_id, reference, '{placed}', 'x', '{NOW}'"
        " FROM movement WHERE type = 'BUY' LIMIT 1",
    )


def test_the_code_cannot_send_an_order() -> None:
    """SEC-005 : aucun nom de capacité réelle, et le module d'exécution ignore le réseau."""
    source = "".join(path.read_text(encoding="utf-8") for path in SRC.rglob("*.py"))
    assert not re.search(r"ExecutesOrders|place_order|submit_order|send_order|OrderAdapter", source)


def test_commands(
    ready: Engine,
    environment: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert ready is environment
    key = add_user(ready)
    clock = FixedClock(NOW)
    monkeypatch.setattr(cli_execution, "_CLOCK", clock)

    def run(*arguments: str) -> tuple[int, str]:
        code = cli.main(arguments)
        return code, capsys.readouterr().out

    where = ("--portfolio", "principal")
    good = approve(ready, key, REQUEST)
    assert run("simulate", good) == (0, "Simulé : 0.01 à 2500 EUR. Rien de réel.\n")
    failed = approve(ready, key, replace(REQUEST, limit_price="2400"))
    assert run("simulate", failed)[0] == 3
    output = run("paper-show", *where)[1]
    assert "PORTEFEUILLE SIMULÉ" in output
    assert "ETH | Ethereum | 0.0501 | valeur 125.25 EUR" in output
    clock.instant += MINUTE
    assert run("paper-reset", *where, "--reason", "essai")[0] == 0
    assert "0.0401" in run("paper-show", *where)[1]
    assert run("reconcile", *where) == (0, "0 ordres rapprochés de l'export.\n")

    with ready.begin() as connection:
        SignedUser(connection, key).confirm_profile()
        for account, cash, held in (("DEFAULT", "538.31", HELD), ("PEA", "500", {})):
            control = ControlBalance(account, NOW - 12 * 60 * MINUTE, eur(cash), held)
            portfolio_service(connection).record_control("principal", control)
    approve(ready, key, REAL)
    import_rows(ready, NOW + 9 * MINUTE, row(1, NOW + MINUTE, "0.02", "2500", "-50"))
    output = run("follow-up", *where)[1]
    assert "| TO_PLACE | BUY 0.01 ETH" in output
    assert "possible : " in output
    clock.instant = NOW + 9 * MINUTE
    with ready.begin() as connection:
        service = executions(connection, clock.instant)
        (item,) = service.follow_up("principal").items
        service.link(item.expected.proposal.id, [item.candidates[0].reference])
        assert PostgresApprovalStore(connection).approvals()
    assert "RECONCILED | BUY 0.01 ETH | écarts : QUANTITY_ABOVE" in run("follow-up", *where)[1]
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.execute(text("DELETE FROM price_bar"))
    assert "TOTAL INCOMPLET" in run("paper-show", *where)[1]
