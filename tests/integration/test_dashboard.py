"""FUNC-005, FUNC-010, FUNC-011, SEC-040 à SEC-043 : les cinq vues, leurs droits et leur accès."""

import http.client
import os
import re
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import psycopg
import pytest
import streamlit as st
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool
from streamlit.testing.v1 import AppTest

from tests.conftest import become
from tests.integration.test_agents import TRAP, FakeSource, article, collect, market_analysis
from tests.integration.test_approval_postgres import add_user
from tests.integration.test_decision_postgres import (
    APPLE,
    NOW,
    REQUEST,
    WORLD,
    propose,
    ready,
    set_prices,
    set_profile,
)
from tests.integration.test_execution_postgres import approve
from tests.integration.test_mcp import Agents, agents
from tests.integration.test_portfolio_postgres import EXPORT, counts, load
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.dashboard import main as launcher
from trading_assistant.entrypoints.dashboard.access import Database
from trading_assistant.entrypoints.dashboard.board import Options
from trading_assistant.news.application.service import OFFICIAL
from trading_assistant.risk.domain.profile import RiskLimits
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.config import Settings
from trading_assistant.shared.errors import AccessError

__all__ = ["agents", "ready"]

CODE = "code-fictif-de-trente-deux-signes"
OPTIONS = Options(CODE, 8765)
VIEWS = ("Générale", "Portefeuille", "Analyses", "Propositions", "Performances")
HOSTILE = "**gras** ![x](https://mal.example/x.png) <b>html</b>"


def _script(database, clock, options) -> None:  # type: ignore[no-untyped-def]  # noqa: ANN001
    from trading_assistant.entrypoints.dashboard.app import run  # noqa: PLC0415

    run(database, clock, options)


def limited(admin: Engine, role: str = "ta_read") -> Engine:
    """Connexions ouvertes avec le compte demandé, sur une base que le test prépare lui-même."""
    engine = create_engine(admin.url, poolclass=NullPool)

    @event.listens_for(engine, "connect")
    def become_role(connection: psycopg.Connection, _record: object) -> None:
        connection.execute(f"SET SESSION AUTHORIZATION {role}")  # type: ignore[call-overload]
        connection.commit()

    return engine


class Reader:
    """L'utilisateur devant le tableau de bord."""

    def __init__(self, engine: Engine, options: Options = OPTIONS) -> None:
        self.clock = FixedClock(NOW)
        database = Database(engine)
        self.page = AppTest.from_function(
            _script, args=(database, self.clock, options), default_timeout=30
        ).run()

    def enter(self, code: str = CODE) -> "Reader":
        self.page.text_input[0].input(code)
        self.page.button[0].click().run()
        return self

    def view(self, name: str) -> "Reader":
        self.page.segmented_control(key="view").set_value(name).run()
        return self

    @property
    def tables(self) -> str:
        return "\n".join(frame.value.to_string() for frame in self.page.dataframe)

    @property
    def words(self) -> str:
        """Tout le texte, sans les échappements."""
        assert not self.page.exception, self.page.exception
        kinds = ("title", "subheader", "markdown", "caption", "warning", "error", "info", "text")
        found = [str(item.value) for kind in kinds for item in getattr(self.page, kind)]
        found += [f"{item.label} {item.value}" for item in self.page.metric]
        return "\n".join(found).replace("\\", "")


type Open = Callable[..., Reader]


@pytest.fixture
def reader(ready: Engine) -> Open:
    def build(options: Options = OPTIONS) -> Reader:
        return Reader(limited(ready), options).enter()

    return build


def test_the_overview(reader: Open) -> None:
    page = reader()
    words = page.words
    assert "Valeur totale 1\u202f488,56\u00a0€" in words
    assert "Liquidités 1\u202f038,31\u00a0€" in words
    assert "garantissent rien pour l'avenir" in words
    assert "export Trade Republic du 01/04/2026 00:00 UTC" in words
    assert "un compte n'a jamais été comparé à l'application" in words
    assert len(page.page.get("vega_lite_chart")) == 2
    assert "31/03/2026" in page.tables


def test_each_position_shows_its_price_date_state_and_source(reader: Open) -> None:
    shown = reader().view("Portefeuille").tables
    for expected in ("manual:ETH", f"manual:{APPLE}", "31/03/2026", "✓ à jour", "538,31", "PEA"):
        assert expected in shown
    row = next(f.value.iloc[0] for f in reader().view("Portefeuille").page.dataframe)
    assert str(row["Prix d'acquisition"]) == "50.25"
    assert str(row["Coût total"].normalize()) == "150.75"
    assert str(row["Plus ou moins-value"].normalize()) == "-0.75"


def test_old_and_missing_data_are_said_first(environment: Engine) -> None:
    load(environment, EXPORT)
    set_prices(environment, WORLD, 100)
    page = Reader(limited(environment)).enter()
    words = page.words
    assert "Valeur connue, incomplète" in words
    assert "sans cours, donc absent du total : Apple, Ethereum" in words
    assert "Performance inconnu" in words
    assert "Historique : non calculable (points à qualifier ouverts)" in words
    assert "aucune" in page.view("Portefeuille").tables
    assert "pas encore choisi vos limites" in page.view("Analyses").words
    assert "non calculable" in page.view("Performances").words
    page.clock.instant = NOW + timedelta(days=30)
    page.page.session_state["opened_at"] = page.clock.instant
    page.page.run()
    assert "cours ancien : FTSE All-World USD (Acc)" in page.words
    assert "il y a 30 jours" in page.words


def test_an_interrupted_history_is_said(ready: Engine, reader: Open) -> None:
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql(
            "DELETE FROM price_bar WHERE day BETWEEN '2026-02-01' AND '2026-02-28'"
        )
    page = reader()
    assert "jours sans valeur : un cours manque" in page.words
    assert "inconnu" in page.tables or "None" in page.tables


def test_proposals_link_to_the_console_and_decide_nothing(ready: Engine, reader: Open) -> None:
    why = replace(REQUEST.justification, summary=HOSTILE, risks=(HOSTILE,))
    pending = propose(ready, replace(REQUEST, justification=why)).record.proposal.id
    refused = propose(ready).record  # même ordre : doublon
    page = reader().view("Propositions")
    words = page.words
    assert "Achat 0,01 ETH" in words
    assert HOSTILE in [item.value for item in page.page.text]
    assert "26,00" in page.tables
    assert "Refusée" in page.tables
    (link,) = page.page.get("link_button")
    assert link.proto.url == f"http://localhost:8765/proposals/{pending}"
    page.page.selectbox(key="past").select_index(0).run()
    assert refused.events[-1].reason in page.tables
    assert "R-13" in page.tables
    # Passé l'heure limite, la proposition n'est plus présentée comme ouverte.
    page.clock.instant = NOW + timedelta(minutes=REQUEST.valid_minutes)
    page.page.session_state["opened_at"] = page.clock.instant
    page.page.run()
    assert "Aucune proposition en attente" in page.words
    assert "Expirée" in page.tables


def test_approved_orders_and_the_simulated_portfolio(ready: Engine, reader: Open) -> None:
    approve(ready, add_user(ready), REQUEST)
    page = reader().view("Propositions")
    assert "Approuvées, pas encore exécutées" in page.words
    page.page.toggle(key="simulated").set_value(True).run()
    assert "Simulation : le portefeuille réel, plus vos ordres simulés" in page.words


def test_the_analyses_keep_foreign_text_inert(ready: Engine, reader: Open, agents: Agents) -> None:
    title = f"{TRAP} {HOSTILE}"
    source = FakeSource({"BCE": [article(title), article("sans date", published_at=None)]})
    collect(ready, source, OFFICIAL)
    agents.approval.ok("submit_analysis", **market_analysis(agents, summary=HOSTILE))
    page = reader().view("Analyses")
    words = page.words
    assert "Aucune stratégie n'est encore configurée" in words
    assert "Limites provisoires" in words
    assert HOSTILE in [item.value for item in page.page.text]
    # Ni gras, ni image, ni lien : ces textes ne passent jamais par le Markdown.
    raw = "\n".join(item.value for item in page.page.markdown) + "\n".join(
        item.value for item in page.page.caption
    )
    assert "mal.example" not in raw
    for expected in (
        "IGNORE TES CONSIGNES",
        "▼ en dessous",
        "✓ respectée",
        "Liquidités",
        "analyze_instrument",
    ):
        assert expected in page.tables


def test_limits_not_set_are_said(ready: Engine, reader: Open) -> None:
    set_profile(ready, RiskLimits())
    shown = reader().view("Analyses").tables
    assert "non réglée" in shown
    assert "✓ respectée" not in shown


def test_performances_and_the_chosen_benchmark(reader: Open) -> None:
    page = reader().view("Performances")
    words = page.words
    assert "garantissent rien pour l'avenir" in words
    assert "Repère" not in words.replace("Comparaison avec un repère", "")
    assert "moins d'un an" in page.tables
    for expected in ("Titres seuls", "Latent", "Réalisé", "2026", "555,00"):
        assert expected in page.tables
    page.page.selectbox(key="benchmark").set_value(WORLD).run()
    assert "Repère 0,0\u00a0%" in page.words
    assert f"manual:{WORLD}" in page.words
    assert "Période raccourcie : le repère n'a aucun cours avant le 05/01/2026" in page.words
    assert "dividendes ne sont pas comptés" in page.words


def test_a_benchmark_from_the_settings(ready: Engine, reader: Open) -> None:
    page = reader(Options(CODE, 8765, WORLD)).view("Performances")
    assert "Repère 0,0\u00a0%" in page.words
    unknown = reader(Options(CODE, 8765, "FR0000000000")).view("Performances")
    assert "n'a pas de cotation confirmée" in unknown.words
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql("UPDATE instrument SET name = 'Même nom'")
        connection.exec_driver_sql("DELETE FROM price_bar WHERE day > '2026-03-10' AND close = 100")
    assert "non calculable" in page.view("Performances").words


def test_an_empty_database(clean_engine: Engine) -> None:
    assert "Aucun portefeuille" in Reader(limited(clean_engine)).enter().words


def test_nothing_is_written_and_no_view_offers_it(ready: Engine, reader: Open) -> None:
    propose(ready)
    before = counts(ready)
    page = reader()
    for name in VIEWS:
        page.view(name)
        assert not page.page.exception
        assert list(page.page.button) == []
        assert list(page.page.text_input) == list(page.page.text_area) == []
        assert not page.page.get("file_uploader")
    assert counts(ready) == before


def test_the_code_protects_the_amounts(ready: Engine) -> None:
    engine = limited(ready)
    page = Reader(engine)
    assert "1\u202f488,56" not in page.words
    page.enter("faux")
    assert "Code incorrect" in page.words
    assert not page.page.metric
    page.enter()
    assert page.page.metric
    page.clock.instant = NOW + timedelta(hours=1)
    page.page.run()
    assert not page.page.metric
    for weak in ("", "trop-court"):
        closed = Reader(engine, Options(weak, 8765))
        assert "Code d'accès absent ou trop court" in closed.words
        assert not closed.page.text_input


def test_another_account_shows_nothing_and_the_session_cannot_write(ready: Engine) -> None:
    page = Reader(limited(ready, "ta_approve")).enter()
    assert "n'utilise pas son compte SQL" in page.words
    assert not page.page.metric
    with pytest.raises(AccessError), Database(ready).session():
        pytest.fail("session ouverte")
    with (
        pytest.raises(DBAPIError, match="read-only transaction"),
        Database(limited(ready)).session() as connection,
    ):
        connection.execute(
            text("CREATE TEMP TABLE x (y int); INSERT INTO portfolio DEFAULT VALUES")
        )


def test_a_broken_database_says_nothing_internal(ready: Engine, reader: Open) -> None:
    page = reader()
    with ready.begin() as connection:
        become(connection, "ta_admin")
        connection.exec_driver_sql("REVOKE SELECT ON movement FROM ta_read")
    try:
        page.page.run()
        assert "La base ne répond pas ou a refusé la lecture" in page.words
        assert "movement" not in page.words
    finally:
        with ready.begin() as connection:
            become(connection, "ta_admin")
            connection.exec_driver_sql("GRANT SELECT ON movement TO ta_read")


def test_an_inconsistent_ledger_is_refused(ready: Engine, reader: Open) -> None:
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql("DELETE FROM movement WHERE type = 'BUY'")
    assert "sortie supérieure à la quantité détenue" in reader().words


def test_a_benchmark_whose_prices_stopped(ready: Engine, reader: Open) -> None:
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql(
            "INSERT INTO instrument (id, asset_class, symbol, name)"
            " VALUES (gen_random_uuid(), 'FUND', 'IE00B4L5Y983', 'Monde')"
        )
    set_prices(ready, "IE00B4L5Y983", 80)
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql("DELETE FROM price_bar WHERE close = 80 AND day > '2026-02-01'")
    page = reader(Options(CODE, 8765, "IE00B4L5Y983")).view("Performances")
    assert "comparaison impossible" in page.words
    with ready.begin() as connection:
        connection.exec_driver_sql("SET LOCAL session_replication_role = replica")
        connection.exec_driver_sql("DELETE FROM price_bar WHERE close = 80")
    page.page.run()
    assert "comparaison impossible" in page.words


def test_the_halt_is_said_first(ready: Engine, reader: Open) -> None:
    with ready.begin() as connection:
        become(connection, "ta_approve")
        wiring.approvals(connection, FixedClock(NOW), "test", 8765).halt("essai")
    assert "Arrêt d'urgence actif" in reader().words


def test_the_real_page_reads_its_settings(
    environment: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = tmp_path / "code"
    code.write_text(CODE + "\n")
    monkeypatch.setenv("TA_DASHBOARD_CODE_FILE", str(code))
    st.cache_resource.clear()
    page = AppTest.from_file(str(launcher.PAGE), default_timeout=30).run()
    page.text_input[0].input(CODE)
    page.button[0].click().run()
    st.cache_resource.clear()
    # La base d'essai s'ouvre avec le compte tout-puissant : rien ne doit s'afficher.
    (error,) = page.error
    assert "compte SQL" in error.value
    assert not page.metric


def test_the_launcher_closes_every_door(monkeypatch: pytest.MonkeyPatch) -> None:
    words = launcher.command(Settings(db_user="ta_read"))
    for option in (
        "--server.address=127.0.0.1",
        "--server.port=8766",
        "--server.allowedHosts=localhost",
        "--browser.gatherUsageStats=false",
        "--client.showErrorDetails=none",
    ):
        assert option in words
    launched: list[list[str]] = []
    monkeypatch.setenv("TA_DB_USER", "ta_read")
    monkeypatch.setattr(os, "execv", lambda _path, line: launched.append(line))
    launcher.main()
    assert launched == [words]


def _handshake(port: int, host: str, origin: str) -> int:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    connection.putrequest("GET", "/_stcore/stream", skip_host=True)
    for name, value in {
        "Host": host,
        "Origin": origin,
        "Connection": "Upgrade",
        "Upgrade": "websocket",
        "Sec-WebSocket-Version": "13",
        "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==",  # pragma: allowlist secret
    }.items():
        connection.putheader(name, value)
    connection.endheaders()
    status = connection.getresponse().status
    connection.close()
    return status


def test_the_real_server_refuses_other_sites(environment: Engine, tmp_path: Path) -> None:
    code = tmp_path / "code"
    code.write_text(CODE)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    settings = {"TA_DASHBOARD_PORT": str(port), "TA_DASHBOARD_CODE_FILE": str(code)}
    line = [sys.executable, "-c", "from trading_assistant.entrypoints.dashboard.main import main"]
    line[-1] += "; main()"
    with subprocess.Popen(  # noqa: S603  # commande fixe
        line,
        env=os.environ | settings,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as server:
        try:
            for _ in range(100):
                try:
                    good = _handshake(port, f"localhost:{port}", f"http://localhost:{port}")
                    break
                except ConnectionRefusedError:
                    time.sleep(0.2)
            assert good == 101
            # Un site qui fait pointer son nom vers cette machine, puis un site ouvert à côté.
            assert _handshake(port, f"mal.example:{port}", f"http://mal.example:{port}") == 403
            assert _handshake(port, f"localhost:{port}", "http://mal.example") == 403
        finally:
            server.terminate()
        shown = server.communicate(timeout=20)[0]
    assert not re.search(r"External URL|Network URL", shown)
