"""Console : accès, sessions, en-têtes et parcours complet, avec les droits réels de ta_approve."""

import io
import json
import re
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.pool import NullPool

from tests.authenticator import NOW, ORIGIN, PORT, SoftKey
from tests.integration.test_decision_postgres import LIMITS, REQUEST, propose, ready, set_profile
from trading_assistant.entrypoints import wiring
from trading_assistant.entrypoints.console import main as console_main
from trading_assistant.entrypoints.console.app import create_app
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.logging import configure_logging

__all__ = ["ready"]


class Browser:
    def __init__(self, engine: Engine, admin: Engine) -> None:
        self.admin = admin
        self.clock = FixedClock(NOW)
        self.key = SoftKey()
        self.codes: list[str] = []
        self.http = TestClient(
            create_app(engine, self.clock, PORT), base_url=ORIGIN, follow_redirects=False
        )

    def post(self, path: str, body: dict[str, Any] | None = None, **headers: str) -> Response:
        return self.http.post(path, json=body or {}, headers={"Origin": ORIGIN} | headers)

    def invite(self) -> str:
        with self.admin.begin() as connection:
            code = wiring.key_administration(connection, self.clock, "test").invite()
        self.codes.append(code)
        return code

    def signed(self, started: Response) -> dict[str, str]:
        found = started.json()
        return {"challenge": found["challenge"], "response": self.key.sign(found["options"])}

    def enrol(self) -> None:
        code = {"code": self.invite()}
        assert self.post("/api/keys/authorise/start", code).json() == {}
        found = self.post("/api/keys/start", code).json()
        body = {
            "challenge": found["challenge"],
            "response": self.key.create(found["options"]),
            "label": "Portable <b>",
        }
        assert self.post("/api/keys", code | body).status_code == 200

    def login(self) -> Response:
        return self.post("/api/login", self.signed(self.post("/api/login/start")))

    def sign_button(self, page: str) -> Response:
        """Fait ce que fait app.js : lit le bouton de la page, puis signe."""
        found = re.search(r'data-sign="(.*?)" data-target="(.*?)" data-seen="(.*?)"', page)
        assert found is not None
        body = {"purpose": found[1], "target": found[2], "seen": found[3]}
        started = self.post("/api/signatures/start", body)
        return self.post(f"/api/signatures/{found[1]}", self.signed(started))


@pytest.fixture
def browser(ready: Engine) -> Iterator[Browser]:
    logs = io.StringIO()
    configure_logging(logs)
    engine = create_engine(ready.url, poolclass=NullPool)

    @event.listens_for(engine, "connect")
    def limited(connection: psycopg.Connection, _record: object) -> None:
        connection.execute("SET SESSION AUTHORIZATION ta_approve")
        connection.commit()

    found = Browser(engine, ready)
    yield found
    engine.dispose()
    for secret in ("clientDataJSON", "SQL", *found.codes):
        assert secret not in logs.getvalue()


@pytest.fixture
def user(browser: Browser) -> Browser:
    browser.enrol()
    assert browser.login().status_code == 200
    return browser


def test_nothing_is_shown_or_done_without_a_session(browser: Browser) -> None:
    for path in ("/", "/profile", "/proposals/x"):
        answer = browser.http.get(path)
        assert (answer.status_code, answer.headers["location"]) == (303, "/login")
    for path in (
        "/api/signatures/start",
        "/api/signatures/APPROVE",
        "/api/proposals/reject",
        "/api/proposals/cancel",
        "/api/halt",
        "/api/logout",
    ):
        body = {"purpose": "APPROVE", "challenge": "x", "response": "x", "id": "x", "reason": "x"}
        assert browser.post(path, body).status_code in {401, 422}
    assert browser.post("/api/halt", {"reason": "x"}).status_code == 401
    assert browser.http.get("/login").status_code == 200
    assert browser.http.get("/enroll").status_code == 200
    for path in ("/docs", "/redoc", "/openapi.json", "/static/../app.py", "/static/x"):
        assert browser.http.get(path).status_code == 404


def test_other_sites_are_kept_out(user: Browser) -> None:
    get, post = user.http.get, user.http.post
    for host in ("127.0.0.1:8765", "localhost", "exemple.fr", "localhost:9999"):
        assert get("/login", headers={"Host": host}).status_code == 403
    for origin in ("null", "http://localhost:9999", "https://exemple.fr", ""):
        assert user.post("/api/halt", {"reason": "x"}, Origin=origin).status_code == 403
    assert post("/api/halt", json={"reason": "x"}).status_code == 403
    simple = {"Origin": ORIGIN, "Content-Type": "text/plain"}
    assert post("/api/halt", content='{"reason": "x"}', headers=simple).status_code == 403
    assert user.post("/api/halt", {"reason": "x" * 70_000}).status_code == 403
    chunks = {"Origin": ORIGIN, "Content-Type": "application/json"}
    assert post("/api/halt", content=iter([b"{}"]), headers=chunks).status_code == 403
    assert user.http.put("/api/halt", headers={"Origin": ORIGIN}).status_code == 403
    for body in ({}, {"reason": 1}, {"reason": "x", "plus": "y"}, {"reason": "x" * 201}):
        assert user.post("/api/halt", body).status_code == 422
    assert "Arrêt d'urgence actif" not in get("/").text


def test_every_answer_carries_the_protections(user: Browser) -> None:
    for path in ("/", "/login", "/static/app.js", "/x"):
        headers = user.http.get(path).headers
        assert "script-src 'self'" in headers["content-security-policy"]
        assert "frame-ancestors 'none'" in headers["content-security-policy"]
        assert headers["cache-control"] == "no-store"
        assert headers["x-content-type-options"] == "nosniff"
    cookie = user.login().headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    for name in ("home", "proposal", "profile", "login", "enroll"):
        page = (console_main.__file__).replace("main.py", f"templates/{name}.html")
        with open(page, encoding="utf-8") as file:
            content = file.read()
        assert "|safe" not in content
        assert not re.search(r"\son\w+=|style=|<script", content)


def test_sessions_end(user: Browser) -> None:
    def is_open() -> bool:
        return user.http.get("/").status_code == 200

    assert is_open()
    user.clock.instant += timedelta(minutes=15)
    assert not is_open()
    user.login()
    for _ in range(5):
        user.clock.instant += timedelta(minutes=11)
        assert is_open()
    user.clock.instant += timedelta(minutes=5)  # une heure, malgré l'activité
    assert not is_open()
    user.login()
    old = user.http.cookies["ta_session"]
    assert user.post("/api/logout").status_code == 200
    user.http.cookies.set("ta_session", old, domain="localhost.local")
    assert not is_open()
    user.http.cookies.clear()
    user.login()
    with user.admin.begin() as connection:
        keys = wiring.key_administration(connection, user.clock, "test")
        approvals = wiring.approvals(connection, user.clock, "test", PORT)
        keys.revoke(approvals.active_keys()[0].id, "perdue")
    assert not is_open()


def test_the_user_approves_what_the_page_shows(user: Browser, ready: Engine) -> None:
    attack = "<script>alert(1)</script>"
    why = replace(REQUEST.justification, summary=attack)
    identifier = propose(ready, replace(REQUEST, justification=why)).record.proposal.id
    assert f"/proposals/{identifier}" in user.http.get("/").text
    page = user.http.get(f"/proposals/{identifier}").text
    assert attack not in page
    assert "&lt;script&gt;" in page
    for expected in ("Ethereum", "0,01", "26 €", "2500 €", "Simulation", "R-02"):
        assert expected in page
    assert user.sign_button(page).status_code == 200
    page = user.http.get(f"/proposals/{identifier}").text
    assert "Exécutée" in page
    assert "Simulé le" in page
    assert "data-sign" not in page
    body = {"id": identifier, "reason": "finalement non"}
    assert user.post("/api/proposals/cancel", body).status_code == 409
    page = user.http.get("/follow-up").text
    assert "1 ordre simulé" in page
    assert "0,0501" in page
    assert "1012,31 €" in page


def test_refusals_are_explained(user: Browser, ready: Engine) -> None:
    identifier = propose(ready).record.proposal.id
    start = {"purpose": "APPROVE", "target": identifier, "seen": "0" * 64}
    answer = user.post("/api/signatures/start", start)
    assert (answer.status_code, "a changé" in answer.json()["error"]) == (409, True)
    for purpose in ("LOGIN", "REGISTER", "ADD_KEY", "x"):
        assert user.post("/api/signatures/start", {"purpose": purpose}).status_code == 404
        signed = {"challenge": "x", "response": "x"}
        assert user.post(f"/api/signatures/{purpose}", signed).status_code == 404
    set_profile(ready, replace(LIMITS, max_validity=timedelta(minutes=1)))
    page = user.http.get(f"/proposals/{identifier}").text
    assert "refusent maintenant" in page
    assert "data-sign" not in page
    body = {"id": identifier, "reason": "non"}
    assert user.post("/api/proposals/reject", body).status_code == 200
    answer = user.http.get("/proposals/x")
    assert (answer.status_code, "identifiant" in answer.text) == (409, True)
    with user.admin.begin() as connection:
        connection.exec_driver_sql("REVOKE INSERT ON halt_event FROM ta_approve")
    try:
        answer = user.post("/api/halt", {"reason": "x"})
        assert (answer.status_code, "permission" in answer.text) == (500, False)
    finally:
        with user.admin.begin() as connection:
            connection.exec_driver_sql("GRANT INSERT ON halt_event TO ta_approve")


def test_limits_stop_and_resume(user: Browser, ready: Engine) -> None:
    page = user.http.get("/profile").text
    assert "provisoire" in page
    assert user.sign_button(page).status_code == 200
    page = user.http.get("/profile").text
    assert "confirmée par votre signature" in page
    assert "data-sign" not in page
    propose(ready)
    assert user.post("/api/halt", {"reason": "doute"}).status_code == 200
    page = user.http.get("/").text
    assert "Arrêt d'urgence actif" in page
    assert "Aucune proposition n'attend" in page
    assert user.sign_button(page).status_code == 200
    assert "Arrêt d'urgence actif" not in user.http.get("/").text
    set_profile(ready, replace(LIMITS, min_cash=None))
    assert "Il reste des limites à régler" in user.http.get("/profile").text


def test_a_second_key_is_authorised_by_the_first(user: Browser) -> None:
    code = {"code": user.invite()}
    assert user.post("/api/keys/start", code).status_code == 409
    answer = user.signed(user.post("/api/keys/authorise/start", code))
    assert user.post("/api/keys/authorise", answer).status_code == 200
    found = user.post("/api/keys/start", code).json()
    options = json.loads(found["options"])
    assert len(options["excludeCredentials"]) == 1
    assert options["authenticatorSelection"]["userVerification"] == "required"
    body = {"response": SoftKey().create(found["options"]), "label": "Téléphone"}
    assert user.post("/api/keys", code | body | {"challenge": found["challenge"]}).is_success
    page = user.http.get("/").text
    assert "Téléphone" in page
    assert "Portable &lt;b&gt;" in page


@pytest.mark.usefixtures("environment")
def test_the_console_listens_on_this_machine_only(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(console_main.uvicorn, "run", lambda _app, **options: calls.append(options))
    console_main.main()
    assert (calls[0]["host"], calls[0]["port"]) == ("127.0.0.1", 8765)
    assert calls[0]["access_log"] is False
