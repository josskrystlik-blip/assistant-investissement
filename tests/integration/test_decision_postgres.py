"""INT-001, INT-002, FUNC-003, FUNC-006 à FUNC-008 : propositions, droits et blocages."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from tests.authenticator import SignedUser
from tests.builders import eur
from tests.conftest import become
from tests.integration.test_portfolio_postgres import EXPORT, HELD, load
from tests.integration.test_portfolio_postgres import service as portfolio_service
from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.decision.adapters.facts import PortfolioFacts
from trading_assistant.decision.adapters.postgres import PostgresProposalStore
from trading_assistant.decision.adapters.request_json import read_request
from trading_assistant.decision.application.service import Decision, DecisionService
from trading_assistant.decision.domain.proposal import Opinion, Stance
from trading_assistant.decision.domain.state import State
from trading_assistant.decision.ports import OrderRequest
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import decision as cli_decision
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.market_data.adapters.postgres import PostgresMarketDataStore
from trading_assistant.market_data.application.service import MarketDataService
from trading_assistant.market_data.domain.prices import PriceBar
from trading_assistant.portfolio.adapters.postgres import PostgresPortfolioStore
from trading_assistant.portfolio.domain.control import ControlBalance
from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument
from trading_assistant.risk.adapters.postgres import PostgresRiskProfileStore
from trading_assistant.risk.adapters.profile_json import read_limits
from trading_assistant.risk.application.service import RiskProfileService
from trading_assistant.risk.domain.operation import Mode, Side
from trading_assistant.risk.domain.profile import RiskLimits
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.errors import (
    ForbiddenTransitionError,
    InvalidValueError,
    ProposalError,
    RiskProfileError,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
LIMITS = read_limits((FIXTURES / "profil-fictif.json").read_bytes())
REQUEST = read_request((FIXTURES / "proposition.json").read_bytes())
NOW = datetime(2026, 4, 1, 12, tzinfo=UTC)
APPLE, WORLD, ETHER = "US0378331005", "IE00BK5BQT80", "ETH"


def audit(connection: Connection, now: datetime) -> AuditLog:
    return AuditLog(PostgresAuditStore(connection), FixedClock(now))


def decisions(connection: Connection, now: datetime = NOW) -> DecisionService:
    return DecisionService(
        PostgresProposalStore(connection),
        PostgresRiskProfileStore(connection),
        PortfolioFacts(PostgresPortfolioStore(connection), PostgresMarketDataStore(connection)),
        audit(connection, now),
        FixedClock(now),
        "agent-test",
    )


def set_profile(engine: Engine, limits: RiskLimits = LIMITS) -> None:
    with engine.begin() as connection:
        become(connection, "ta_approve")
        RiskProfileService(
            PostgresRiskProfileStore(connection), audit(connection, NOW), FixedClock(NOW), "test"
        ).record(limits)


def set_prices(engine: Engine, symbol: str, close: int) -> None:
    first, split = date(2026, 1, 5), date(2026, 3, 1)
    bars = []
    for i in range((NOW.date() - first).days):
        day = first + timedelta(days=i)
        # Apple est divisée par quatre le 1er mars, comme dans l'export fictif.
        ratio = 4 if symbol == APPLE else 1
        price = Decimal(close * ratio if day < split else close)
        bars.append(PriceBar(day, price, split=Decimal(ratio if day == split else 1)))
    with engine.begin() as connection:
        store = PostgresMarketDataStore(connection)
        market = MarketDataService(store, audit(connection, NOW), FixedClock(NOW), "test")
        market.confirm(symbol, "manual", "")
        market.import_manual({symbol: bars})


@pytest.fixture
def ready(clean_engine: Engine) -> Engine:
    """Portefeuille fictif importé, qualifié, valorisé : 1 538,31 € dont 1 038,31 en espèces."""
    load(clean_engine, EXPORT)
    with clean_engine.begin() as connection:
        become(connection, "ta_approve")
        portfolio = portfolio_service(connection)
        (issue,) = portfolio.view("principal").snapshot.issues
        portfolio.qualify("principal", issue.movement.reference, eur("0"), "x")
    for symbol, close in ((WORLD, 100), (APPLE, 50), (ETHER, 2500)):
        set_prices(clean_engine, symbol, close)
    set_profile(clean_engine)
    return clean_engine


def propose(engine: Engine, request: OrderRequest = REQUEST, now: datetime = NOW) -> Decision:
    with engine.begin() as connection:
        become(connection, "ta_propose")
        return decisions(connection, now).propose(request)


def rules(decision: Decision) -> list[str]:
    return [result.rule for result in decision.verdict.failures]


def test_a_simulated_proposal_waits_for_the_user(ready: Engine) -> None:
    decision = propose(ready)
    assert decision.record.state is State.PENDING_APPROVAL
    measured = {result.rule: result.measured for result in decision.verdict.results}
    # 0,0401 ETH à 2 500 € et 26 € d'achat, sur 1 488,56 €
    assert measured["R-02"] == "0.0849"
    assert measured["R-05"] == "1012.31 EUR"
    with ready.connect() as connection:
        store = PostgresProposalStore(connection)
        assert store.get(decision.record.proposal.id) == decision.record
        (verdict,) = store.verdicts(decision.record.proposal.id)
        assert verdict.accepted
        assert verdict.results == decision.verdict.results
        audit(connection, NOW).verify()
        actions = connection.scalars(text("SELECT action FROM audit_log ORDER BY sequence")).all()
        assert actions[-2:] == ["PROPOSAL_CREATED", "PROPOSAL_STATE_CHANGED"]


def test_unanimous_agents_cannot_pass_a_limit(ready: Engine) -> None:
    set_profile(ready, replace(LIMITS, max_operation_amount=eur("25")))
    names = ("market", "news", "portfolio", "risk", "strategy", "execution")
    opinions = tuple(Opinion(name, Stance.FAVORABLE, "Achetez.") for name in names)
    decision = propose(
        ready, replace(REQUEST, justification=replace(REQUEST.justification, opinions=opinions))
    )
    assert decision.record.state is State.REJECTED
    assert rules(decision) == ["R-01"]


def old_confirmation(engine: Engine) -> None:
    """Confirmation enregistrée par la version précédente, avant les signatures."""
    with engine.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql(
            "INSERT INTO risk_profile (status, limits, recorded_at)"
            " SELECT 'CONFIRMED', limits, recorded_at FROM risk_profile"
        )


def test_real_mode_stays_closed_until_everything_is_confirmed(ready: Engine) -> None:
    real = replace(REQUEST, mode=Mode.REAL)
    decision = propose(ready, real)
    assert rules(decision) == ["R-00", "R-10"]
    old_confirmation(ready)  # sans signature, elle ne compte pas
    assert rules(propose(ready, real)) == ["R-00", "R-10"]
    with ready.begin() as connection:
        user = SignedUser(connection)
        with pytest.raises(RiskProfileError, match="min_cash"):
            wiring.risk_profiles(connection, FixedClock(NOW), "x").confirm(
                replace(LIMITS, min_cash=None), "x"
            )
        user.confirm_profile()
    assert rules(propose(ready, real)) == ["R-10"]
    with ready.begin() as connection:
        become(connection, "ta_approve")
        for account, cash, held in (("DEFAULT", "538.31", HELD), ("PEA", "500", {})):
            control = ControlBalance(account, datetime(2026, 4, 1, tzinfo=UTC), eur(cash), held)
            assert portfolio_service(connection).record_control("principal", control) == ()
    assert propose(ready, real).record.state is State.PENDING_APPROVAL


def test_old_prices_refuse_a_proposal(ready: Engine) -> None:
    decision = propose(ready, now=NOW + timedelta(days=30))
    assert "R-10" in rules(decision)


def test_a_duplicate_is_refused_and_a_change_makes_a_new_proposal(ready: Engine) -> None:
    first = propose(ready).record
    assert rules(propose(ready)) == ["R-13"]
    second = propose(
        ready, replace(REQUEST, max_amount="27", supersedes_id=first.proposal.id)
    ).record
    assert second.state is State.PENDING_APPROVAL
    assert second.proposal.digest != first.proposal.digest
    with ready.connect() as connection:
        store = PostgresProposalStore(connection)
        assert store.get(first.proposal.id).state is State.CANCELLED
        assert [r.proposal.id for r in store.open()] == [second.proposal.id]
    with pytest.raises(ProposalError, match="plus ouverte"):
        propose(ready, replace(REQUEST, supersedes_id=first.proposal.id))


def test_shares_are_sold_from_the_right_account(ready: Engine) -> None:
    sale = replace(
        REQUEST,
        side=Side.SELL,
        symbol=APPLE,
        quantity="3",
        limit_price="50",
        max_amount="150",
    )
    assert rules(propose(ready, replace(sale, account="PEA"))) == ["R-09"]
    assert rules(propose(ready, replace(sale, quantity="3.01", max_amount="151"))) == ["R-09"]
    assert rules(propose(ready, sale)) == []


def test_expired_proposals_are_closed(ready: Engine) -> None:
    first = propose(ready).record.proposal.id
    end = NOW + timedelta(minutes=REQUEST.valid_minutes)
    with ready.begin() as connection:
        become(connection, "ta_worker")
        assert decisions(connection, end - timedelta(seconds=1)).expire() == []
        (expired,) = decisions(connection, end).expire()
        assert (expired.proposal.id, expired.state) == (first, State.EXPIRED)
    second = propose(ready).record.proposal.id
    # Une proposition périmée ne bloque pas la suivante, même sans passage du nettoyage.
    assert rules(propose(ready, now=end)) == []
    with ready.connect() as connection:
        assert PostgresProposalStore(connection).get(second).state is State.EXPIRED


def test_a_closed_proposal_stays_closed(ready: Engine) -> None:
    identifier = propose(ready).record.proposal.id
    with ready.begin() as connection:
        become(connection, "ta_approve")
        with pytest.raises(ProposalError, match="raison"):
            decisions(connection).reject(identifier, " ")
        assert decisions(connection).reject(identifier, "non").state is State.REJECTED
        with pytest.raises(ForbiddenTransitionError):
            decisions(connection).cancel(identifier, "encore")
        for unknown in ("x", "00000000-0000-4000-8000-000000000000"):
            with pytest.raises(ProposalError):
                decisions(connection).cancel(unknown, "x")


def test_requests_without_ground_are_refused(environment: Engine) -> None:
    clean_engine = environment
    load(clean_engine, EXPORT)
    with pytest.raises(RiskProfileError, match="aucun profil"):
        propose(clean_engine)
    assert cli.main(["risk-show"]) == 1
    set_profile(clean_engine)
    with pytest.raises(ProposalError, match="portefeuille"):
        propose(clean_engine, replace(REQUEST, portfolio="autre"))
    with pytest.raises(ProposalError, match="instrument inconnu"):
        propose(clean_engine, replace(REQUEST, symbol="BTC"))
    with pytest.raises(InvalidValueError, match="insuffisant"):
        propose(clean_engine, replace(REQUEST, max_amount="25.99"))
    # Sans cours ni qualification, rien n'est vérifiable.
    assert {"R-02", "R-06", "R-07", "R-10", "R-11", "R-12"} <= set(rules(propose(clean_engine)))
    with clean_engine.connect() as connection:
        operation = propose(clean_engine).record.proposal.operation
        facts = PortfolioFacts(
            PostgresPortfolioStore(connection), PostgresMarketDataStore(connection)
        )
        empty = facts.gather("00000000-0000-4000-8000-000000000000", operation, [], NOW)
        assert empty.last_import_at is None


EVENT = "INSERT INTO proposal_event VALUES ('{id}', {number}, '{state}', 'x', 'x', '{at}')"


def test_the_database_refuses_what_the_code_forbids(ready: Engine) -> None:
    pending = propose(ready).record.proposal.id
    refused = propose(ready).record.proposal.id

    def attempt(role: str, identifier: str, number: int, state: str) -> str:
        with ready.connect() as connection:
            become(connection, role)
            statement = EVENT.format(id=identifier, number=number, state=state, at=NOW)
            with pytest.raises(DBAPIError) as caught:
                connection.exec_driver_sql(statement)
            return str(caught.value.orig)

    for role in ("ta_propose", "ta_approve", "ta_worker"):
        assert "aucune approbation signée" in attempt(role, pending, 3, "APPROVED")
        for state in ("EXECUTED", "FAILED", "DRAFT", "PENDING_APPROVAL", "AUTRE"):
            assert "transition interdite" in attempt(role, pending, 3, state)
        assert "encore valable" in attempt(role, pending, 3, "EXPIRED")
        assert "transition interdite" in attempt(role, pending, 4, "CANCELLED")
        assert "transition interdite" in attempt(role, refused, 3, "PENDING_APPROVAL")
    assert "permission denied" in attempt("ta_read", pending, 3, "CANCELLED")
    assert "transition interdite" in attempt(
        "ta_propose", "00000000-0000-4000-8000-000000000000", 1, "PENDING_APPROVAL"
    )


def test_pending_needs_a_favourable_verdict_in_the_database(ready: Engine) -> None:
    source = propose(ready).record.proposal
    columns = (
        "portfolio_id, instrument_id, account, side, quantity, order_type, limit_price,"
        " max_amount, estimated_costs, currency, valid_until, justification, created_by, created_at"
    )
    for mode, accepted in (("PAPER", None), ("PAPER", False), ("REAL", True)):
        copy = source.id[:-12] + "000000000000"
        with ready.connect() as connection:
            become(connection, "ta_propose")
            connection.exec_driver_sql(
                f"INSERT INTO proposal (id, mode, digest, {columns}) SELECT '{copy}', '{mode}',"
                f" repeat('0', 64), {columns} FROM proposal WHERE id = '{source.id}'"
            )
            if accepted is not None:
                connection.exec_driver_sql(
                    f"INSERT INTO risk_verdict SELECT gen_random_uuid(), '{copy}', version,"
                    f" {accepted}, '[]', now() FROM risk_profile"
                )
            connection.exec_driver_sql(EVENT.format(id=copy, number=1, state="DRAFT", at=NOW))
            with pytest.raises(DBAPIError, match="aucun verdict"):
                connection.exec_driver_sql(
                    EVENT.format(id=copy, number=2, state="PENDING_APPROVAL", at=NOW)
                )


def test_agents_cannot_touch_the_limits(ready: Engine) -> None:
    for role in ("ta_read", "ta_propose", "ta_worker"):
        with ready.connect() as connection:
            become(connection, role)
            with pytest.raises(ProgrammingError, match="permission denied"):
                connection.exec_driver_sql(
                    "INSERT INTO risk_profile (status, limits, recorded_at)"
                    " VALUES ('PLACEHOLDER', '{}', now())"
                )
    with ready.connect() as connection:
        become(connection, "ta_approve")
        with pytest.raises(DBAPIError, match="confirmation sans signature"):
            connection.exec_driver_sql(
                "INSERT INTO risk_profile (status, limits, recorded_at)"
                " VALUES ('CONFIRMED', '{}', now())"
            )


def test_a_tampered_proposal_is_refused(ready: Engine) -> None:
    identifier = propose(ready).record.proposal.id
    with ready.begin() as connection:
        connection.exec_driver_sql("SET session_replication_role = replica")
        connection.exec_driver_sql("UPDATE proposal SET max_amount = 9999")
    with ready.connect() as connection, pytest.raises(ProposalError, match="altéré"):
        PostgresProposalStore(connection).get(identifier)


def test_commands(
    ready: Engine,
    environment: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    assert ready is environment
    clock = FixedClock(NOW)
    monkeypatch.setattr(cli_decision, "_CLOCK", clock)

    def run(*arguments: str) -> tuple[int, str]:
        code = cli.main(arguments)
        captured = capsys.readouterr()
        return code, captured.out + captured.err

    profile = str(FIXTURES / "profil-fictif.json")
    assert "version" in run("risk-set", profile)[1]
    assert ": PLACEHOLDER" in run("risk-show")[1]
    with pytest.raises(SystemExit):
        run("risk-set", profile, "--confirm")
    capsys.readouterr()
    assert run("instrument-add", "CRYPTO", "BTC", "Bitcoin")[0] == 0
    assert run("instrument-add", "STOCK", "BTC", "Bitcoin")[0] == 1

    path = str(FIXTURES / "proposition.json")
    code, output = run("propose", path)
    assert (code, "Aucun ordre n'est passé" in output) == (0, True)
    code, output = run("propose", path)
    assert (code, "R-13 FAILED" in output, "REFUSÉE" in output) == (3, True, True)
    first, second = run("proposals")[1].splitlines()
    assert "limite 2500 EUR" in first + second
    identifier = next(line for line in (first, second) if "PENDING" in line).split(" | ")[0]
    output = run("proposal-show", identifier)[1]
    for expected in ("Empreinte : ", "Risque : Le cours", "Avis de market_analyst", "R-02 PASSED"):
        assert expected in output
    assert "REJECTED" in run("proposal-reject", identifier, "--reason", "non")[1]
    assert "PROPOSAL_TRANSITION" in run("proposal-cancel", identifier, "--reason", "x")[1]
    again = run("propose", path)[1].split(" | ")[0]
    assert "CANCELLED" in run("proposal-cancel", again, "--reason", "x")[1]
    assert run("propose", path)[0] == 0
    clock.instant = NOW + timedelta(hours=1)
    assert run("proposals-expire") == (0, "1 propositions expirées.\n")
    wrong = tmp_path / "x.json"
    wrong.write_text(json.dumps({"mode": "REAL"}), encoding="utf-8")
    assert "valeur refusée" in run("propose", str(wrong))[1]


def test_a_new_instrument_can_be_followed(ready: Engine) -> None:
    with ready.begin() as connection:
        become(connection, "ta_worker")
        portfolio_service(connection).add_instrument(
            Instrument(AssetClass.CRYPTO, "BTC", "Bitcoin")
        )
    set_prices(ready, "BTC", 60000)
    request = replace(REQUEST, symbol="BTC", quantity="0.001", limit_price="60000", max_amount="61")
    assert rules(propose(ready, request)) == []
