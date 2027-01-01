"""FUNC-004, FUNC-012, INT-024, SEC-044 : plan, essai, opportunités, droits, agents et affichage."""

import json
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.conftest import become
from tests.integration.test_agents import point, submission
from tests.integration.test_dashboard import Open, reader
from tests.integration.test_decision_postgres import APPLE, NOW, WORLD, audit, ready
from tests.integration.test_mcp import Agents, agents
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.entrypoints.cli import strategy as cli_strategy
from trading_assistant.market_data.adapters.postgres import PostgresMarketDataStore
from trading_assistant.market_data.application.service import MarketDataService
from trading_assistant.market_data.domain.prices import PriceBar
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.errors import StrategyError
from trading_assistant.strategy.adapters.plan_json import read_plan

__all__ = ["agents", "reader", "ready"]

DAYS = 220
COSTS = json.loads((Path(__file__).parents[1] / "fixtures/strategies.json").read_bytes())
AVERAGES = {
    "name": "Tendance",
    "family": "MOVING_AVERAGES",
    "instruments": [WORLD, APPLE],
    "parameters": {"short": [2, 5], "long": 20},
}
HOLD = {"name": "Garder", "family": "BUY_AND_HOLD", "weights": {WORLD: "1"}}


def plan(*strategies: dict[str, Any]) -> bytes:
    return json.dumps(COSTS | {"strategies": list(strategies or (HOLD, AVERAGES))}).encode()


def prices(engine: Engine, symbol: str, closes: list[float]) -> None:
    last = NOW.date() - timedelta(days=1)
    bars = [
        PriceBar(last - timedelta(days=len(closes) - 1 - n), Decimal(f"{close:.2f}"))
        for n, close in enumerate(closes)
    ]
    with engine.begin() as connection:
        store = PostgresMarketDataStore(connection)
        later = NOW + timedelta(seconds=1)  # ces cours remplacent ceux de `ready`
        service = MarketDataService(store, audit(connection, later), FixedClock(later), "test")
        service.confirm(symbol, "manual", "")
        service.import_manual({symbol: bars})


@pytest.fixture
def priced(ready: Engine) -> Engine:
    """Un indice en hausse, qui repart après un creux, et une action en baisse continue."""
    rising = [100 + n * 0.2 for n in range(DAYS - 30)]
    dip = [rising[-1] - n for n in range(27)]
    prices(ready, WORLD, rising + dip + [dip[-1] + 10, dip[-1] + 20, dip[-1] + 30])
    prices(ready, APPLE, [200 - n * 0.3 for n in range(DAYS)])
    return ready


def record(engine: Engine, content: bytes, *, run: bool = True) -> None:
    with engine.begin() as connection:
        become(connection, "ta_approve")
        service = wiring.strategies(connection, FixedClock(NOW), "test")
        service.record(read_plan(content))
        if run:
            service.backtest()


def test_a_run_is_reproducible_audited_and_tied_to_its_plan(priced: Engine) -> None:
    with pytest.raises(StrategyError, match="aucune stratégie"), priced.begin() as connection:
        wiring.strategies(connection, FixedClock(NOW), "test").backtest()
    unknown = plan(HOLD | {"weights": {"FR0000000000": "1"}})
    with pytest.raises(StrategyError, match="FR0000000000"):
        record(priced, unknown)
    record(priced, plan())
    with priced.begin() as connection:
        become(connection, "ta_approve")
        wiring.strategies(connection, FixedClock(NOW + timedelta(hours=1)), "test").backtest()
    with priced.connect() as connection:
        rows = connection.execute(text("SELECT DISTINCT data_digest, report FROM strategy_run"))
        assert len(rows.all()) == 1  # deux essais, même résultat
        audit(connection, NOW).verify()
        actions = connection.scalars(text("SELECT action FROM audit_log ORDER BY sequence")).all()
        assert actions[-3:] == ["STRATEGY_PLAN_RECORDED", "BACKTEST_RECORDED", "BACKTEST_RECORDED"]


def test_a_recent_change_of_mind_is_an_opportunity(priced: Engine, agents: Agents) -> None:
    before = agents.read.ok("get_signals")
    assert before["strategies"] == []
    assert "backtest" in before["note"]
    assert agents.read.ok("get_backtests")["strategies"] == []
    record(priced, plan())
    found = agents.read.ok("get_signals")
    (trend,) = found["strategies"]  # acheter et garder n'émet aucun signal
    lines = {line["symbol"]: line for line in trend["instruments"]}
    assert lines[WORLD]["is_held"] is True
    assert lines[WORLD]["is_new"] is True
    assert lines[APPLE]["is_held"] is False
    assert lines[APPLE]["is_new"] is False
    # Un plan plus récent, pas encore essayé, ne reprend pas les avis de l'ancien.
    with priced.begin() as connection:
        service = wiring.strategies(connection, FixedClock(NOW + timedelta(hours=1)), "test")
        service.record(read_plan(plan(AVERAGES)))
    assert agents.read.ok("get_signals")["strategies"] == []


def test_agents_read_a_run_without_any_amount(priced: Engine, agents: Agents) -> None:
    record(priced, plan())
    found = agents.read.ok("get_backtests")
    assert "10000" not in json.dumps(found)
    assert found["run_count"] == 1
    assert "survivant" in " ".join(found["warnings"])
    assert [p["name"] for p in found["strategies"][1]["periods"]] == [
        "TRAIN",
        "VALIDATION",
        "TEST",
    ]
    cited = found["strategies"][0]["periods"][2]["total_return_percent"]
    body = submission(
        agent="strategy_analyst",
        scope="STRATEGY",
        symbol=None,
        summary=f"« Garder » a rendu {cited} % sur l'essai final.".replace("-", ""),
        data_points=[
            point(
                agents,
                "get_backtests",
                ["strategies", "Garder", "periods", "TEST", "total_return_percent"],
                cited,
            )
        ],
    )
    answer = agents.approval.ok("submit_analysis", **body)
    assert answer["accepted"], answer["problems"]


def test_a_doubtful_price_is_said(ready: Engine, agents: Agents) -> None:
    prices(ready, APPLE, [100.0] * 150 + [30.0] * 70)
    record(ready, plan(HOLD | {"weights": {APPLE: "1"}}))
    warnings = " ".join(agents.read.ok("get_backtests")["warnings"])
    assert f"Cours douteux, variation de plus de moitié en un jour : {APPLE}" in warnings


def test_the_dashboard_shows_trials_and_opportunities(priced: Engine, reader: Open) -> None:
    empty = reader().view("Performances")
    assert "Aucune stratégie essayée" in empty.words
    assert "Aucune stratégie essayée" in empty.view("Analyses").words
    record(priced, plan())
    page = reader().view("Analyses")
    assert "▲ détenir" in page.tables
    assert "pas un conseil" in page.words
    page.view("Performances")
    words = page.words
    assert "ce n'est pas votre portefeuille" in words
    assert "Biais du survivant" in words
    assert "ordres au volume inconnu" in words
    assert "choisi parmi 2" in words
    for expected in ("Essai final", "Entraînement", "Moyennes mobiles", "sans objet"):
        assert expected in page.tables
    page.page.selectbox(key="strategy").set_value("Tendance").run()
    assert not page.page.exception


def test_without_a_recent_change_nothing_is_pushed(ready: Engine, reader: Open) -> None:
    prices(ready, WORLD, [100 + n * 0.2 for n in range(DAYS)])
    record(ready, plan(AVERAGES | {"instruments": [WORLD]}))
    page = reader().view("Analyses")
    assert "Aucun changement d'avis depuis cinq séances" in page.words
    page.view("Performances")  # sans stratégie de comparaison
    assert not page.page.exception


def test_a_listing_changed_since_the_run_gives_no_opinion(priced: Engine, agents: Agents) -> None:
    record(priced, plan())
    with priced.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql("DELETE FROM price_bar WHERE close < 200 AND close > 130")
        connection.exec_driver_sql("UPDATE listing SET provider_symbol = 'x'")
    (trend,) = agents.read.ok("get_signals")["strategies"]
    assert {line["is_held"] for line in trend["instruments"]} == {None}


@pytest.mark.parametrize("role", ["ta_read", "ta_propose", "ta_worker"])
@pytest.mark.parametrize("table", ["strategy_plan", "strategy_run"])
def test_neither_agents_nor_the_internet_account_choose(
    clean_engine: Engine, role: str, table: str
) -> None:
    with clean_engine.connect() as connection:
        become(connection, role)
        with pytest.raises(DBAPIError, match="permission denied"):
            connection.exec_driver_sql(f"INSERT INTO {table} DEFAULT VALUES")


@pytest.mark.parametrize("statement", ["DELETE FROM", "TRUNCATE"])
def test_a_run_cannot_be_erased(clean_engine: Engine, statement: str) -> None:
    with clean_engine.connect() as connection:
        become(connection, "ta_admin")
        with pytest.raises(DBAPIError, match="ajout seul"):
            connection.exec_driver_sql(f"{statement} strategy_run")


def test_commands(
    priced: Engine,
    environment: Engine,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert priced is environment
    monkeypatch.setattr(cli_strategy, "_CLOCK", FixedClock(NOW))
    assert cli.main(["backtest"]) == 1
    assert "aucune stratégie enregistrée" in capsys.readouterr().err
    file = tmp_path / "plan.json"
    only_trained = HOLD | {"name": "Chute", "weights": {APPLE: "1"}}
    file.write_bytes(plan(HOLD, AVERAGES, only_trained))
    assert cli.main(["strategy-set", str(file)]) == 0
    assert cli.main(["strategy-show"]) == 0
    assert '"Tendance"' in capsys.readouterr().out
    assert cli.main(["backtest"]) == 0
    shown = capsys.readouterr().out
    for expected in (
        "Garder (BUY_AND_HOLD) | sans réglage",
        "choisi parmi 2",
        "essai final",
        "ATTENTION",
        "ne garantissent rien",
    ):
        assert expected in shown
