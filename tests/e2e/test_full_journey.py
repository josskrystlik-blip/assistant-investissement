"""E2E-001 : le parcours demandé en neuf étapes, par les commandes et la console réelles.

L'étape 3, la détection d'une opportunité, viendra avec les agents (lot L8) et les stratégies
(lot L10). Ici, l'opportunité est écrite à la main dans un fichier de proposition.
"""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine

from tests.builders import eur
from tests.integration.test_console import Browser, browser, user
from tests.integration.test_decision_postgres import NOW, ready
from tests.integration.test_execution_postgres import (
    EXPORT,
    REAL,
    approve,
    import_rows,
    row,
)
from tests.integration.test_portfolio_postgres import HELD
from tests.integration.test_portfolio_postgres import service as portfolio_service
from trading_assistant.entrypoints.cli import decision as cli_decision
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.entrypoints.cli import market as cli_market
from trading_assistant.portfolio.domain.control import ControlBalance
from trading_assistant.shared.clock import FixedClock

__all__ = ["browser", "ready", "user"]
FIXTURES = Path(__file__).parents[1] / "fixtures"
WHERE = ("--portfolio", "principal")


@pytest.mark.parametrize("mode", ["PAPER", "REAL"])
def test_nine_steps(  # noqa: PLR0915, PLR0917, PLR0913
    mode: str,
    user: Browser,
    environment: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    assert environment is user.admin
    clock = FixedClock(NOW)
    for module in (cli, cli_decision, cli_market):
        monkeypatch.setattr(module, "_CLOCK", clock)

    def run(*arguments: str) -> tuple[int, str]:
        capsys.readouterr()
        code = cli.main(arguments)
        return code, capsys.readouterr().out

    # 1. Import : le fichier est déjà là, le redéposer ne change rien.
    assert "déjà importé" in run("import", str(FIXTURES / "export.csv"), *WHERE)[1]
    held = [f"--position={symbol}={quantity}" for symbol, quantity in HELD.items()]
    assert run("control", "--cash", "538.31", *held, *WHERE)[0] == 0
    assert run("control", "--account", "PEA", "--cash", "500", *WHERE)[0] == 0
    # 2. Analyse des positions.
    assert "Ethereum" in run("value", *WHERE)[1]
    assert run("indicators", "ETH")[0] == 0
    # Les limites sont confirmées par signature, une fois pour toutes.
    assert user.sign_button(user.http.get("/profile").text).status_code == 200
    # 3 et 4. Opportunité, ici saisie à la main, puis proposition. 5. Contrôle du risque.
    request = json.loads((FIXTURES / "proposition.json").read_bytes()) | {"mode": mode}
    path = tmp_path / "proposition.json"
    path.write_text(json.dumps(request), encoding="utf-8")
    code, output = run("propose", str(path))
    assert (code, "R-13 PASSED" in output) == (0, True)
    identifier = output.split(" | ")[0]
    # 6. Validation humaine.
    address = f"/proposals/{identifier}"
    assert "Trade Republic</h2>" not in user.http.get(address).text
    assert user.sign_button(user.http.get(address).text).status_code == 200
    page = user.http.get(address).text

    if mode == "PAPER":
        # 7. Simulation. 8. Rien à rapprocher. 9. Le portefeuille simulé change, pas le réel.
        assert "Simulé le" in page
        page = user.http.get("/follow-up").text
        assert "Aucun ordre réel approuvé" in page
        assert "0,0501" in page
        assert "Ethereum | 0.0401" in run("value", *WHERE)[1]
        return

    # 7. L'utilisateur passe l'ordre lui-même, d'après la fiche, puis le déclare.
    assert "À passer vous-même dans Trade Republic" in page
    for expected in ("<code>ETH</code>", "2500 €", "0,01", "26 €"):
        assert expected in page
    clock.instant = user.clock.instant = NOW + timedelta(minutes=10)
    body = {"id": identifier, "quantity": "0,01", "price": "2 500"}
    body |= {"costs": "1", "executed_at": "2026-04-01T12:05:00.000Z"}
    assert user.post("/api/executions/declare", body).status_code == 409
    body["price"] = "2499,5"
    wrong = body | {"executed_at": "hier"}
    assert user.post("/api/executions/declare", wrong).status_code == 409
    assert user.post("/api/executions/declare", body).status_code == 200
    page = user.http.get(address).text
    assert "Déclaré, à vérifier" in page
    assert "Exécutée" in page
    assert "Déclaration erronée" in page
    # 8 et 9. Nouvel export : l'ordre est retrouvé et le portefeuille à jour.
    export = tmp_path / "export.csv"
    bought = NOW + timedelta(minutes=5)
    export.write_bytes(EXPORT + row(1, bought, "0.01", "2499.5", "-25.00"))
    assert "1 nouvelles" in run("import", str(export), *WHERE)[1]
    page = user.http.get("/follow-up").text
    assert "Vérifié dans l&#39;export" in page or "Vérifié dans l'export" in page
    assert "Écarts" not in page
    assert "Ethereum | 0.0501" in run("value", *WHERE)[1]
    assert run("audit-verify")[0] == 0


def test_linking_and_closing_from_the_console(user: Browser) -> None:
    engine, key = user.admin, user.key
    with engine.begin() as connection:
        for account, cash, held in (("DEFAULT", "538.31", HELD), ("PEA", "500", {})):
            control = ControlBalance(account, NOW - timedelta(hours=12), eur(cash), held)
            portfolio_service(connection).record_control("principal", control)
    assert user.sign_button(user.http.get("/profile").text).status_code == 200
    closed = approve(engine, key, REAL)
    order = {"id": closed, "quantity": "0,01", "price": "2500", "costs": "1"}
    order["executed_at"] = NOW.isoformat()
    assert user.post("/api/executions/declare", order).status_code == 200
    reason = {"id": closed, "reason": "erreur"}
    assert user.post("/api/executions/close", reason).status_code == 200
    assert "Clos par vous" in user.http.get("/follow-up").text

    linked = approve(engine, key, REAL)
    user.clock.instant = later = NOW + timedelta(minutes=9)
    import_rows(engine, later, row(1, NOW, "0.004", "2500", "-10"))
    page = user.http.get(f"/proposals/{linked}").text
    reference = page.split('name="references" value="')[1].split('"')[0]
    body = {"id": linked, "references": [reference]}
    assert user.post("/api/executions/link", body).status_code == 200
    assert "quantité inférieure" in user.http.get(f"/proposals/{linked}").text


def test_the_console_refuses_unknown_orders(user: Browser) -> None:
    unknown = "00000000-0000-4000-8000-000000000000"
    for path, body in {
        "simulate": {"id": unknown},
        "link": {"id": unknown, "references": ["x"]},
        "close": {"id": unknown, "reason": "x"},
    }.items():
        assert user.post(f"/api/executions/{path}", body).status_code == 409
        user.http.cookies.clear()
        assert user.post(f"/api/executions/{path}", body).status_code == 401
        user.login()
    assert user.post("/api/executions/link", {"id": unknown, "references": []}).status_code == 422
