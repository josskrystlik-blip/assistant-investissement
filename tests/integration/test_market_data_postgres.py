"""INT-051 à INT-053 : cotations confirmées, cours en ajout seul, quota, commandes."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import Connection, Engine, text

from tests.conftest import become
from tests.integration.test_portfolio_postgres import EXPORT, load
from trading_assistant.audit.adapters.postgres import PostgresAuditStore
from trading_assistant.audit.application.service import AuditLog
from trading_assistant.entrypoints.cli import main as cli
from trading_assistant.entrypoints.cli import market
from trading_assistant.market_data.adapters.postgres import PostgresMarketDataStore
from trading_assistant.market_data.application.service import MarketDataService, UpdateResult
from trading_assistant.market_data.domain.prices import Listing, PriceBar
from trading_assistant.market_data.ports import Candidate, FetchedBars, KnownInstrument
from trading_assistant.shared.clock import FixedClock
from trading_assistant.shared.errors import MarketDataError, QuotaExceededError

APPLE, ETHER, WORLD = "US0378331005", "ETH", "IE00BK5BQT80"
NOW = datetime(2026, 4, 1, 12, tzinfo=UTC)
YESTERDAY = date(2026, 3, 31)


class FakeProvider:
    name = "eodhd"

    def __init__(self, answers: Mapping[str, Sequence[PriceBar] | MarketDataError]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, date, date]] = []

    def search(self, instrument: KnownInstrument) -> Sequence[Candidate]:
        return [
            Candidate(f"{instrument.symbol}.EU", "Nom", "EUR"),
            Candidate(f"{instrument.symbol}.US", "Nom", "USD"),
        ]

    def daily_bars(self, provider_symbol: str, start: date, end: date) -> FetchedBars:
        self.calls.append((provider_symbol, start, end))
        answer = self.answers[provider_symbol]
        if isinstance(answer, MarketDataError):
            raise answer
        return FetchedBars(tuple(answer), is_limited=False)


def service(connection: Connection, now: datetime = NOW) -> MarketDataService:
    clock = FixedClock(now)
    audit = AuditLog(PostgresAuditStore(connection), clock)
    return MarketDataService(PostgresMarketDataStore(connection), audit, clock, "test")


def follow(engine: Engine, *symbols: str) -> None:
    provider = FakeProvider({})
    for symbol in symbols:
        with engine.begin() as connection:
            become(connection, "ta_worker")
            service(connection).search(symbol, provider)
        with engine.begin() as connection:
            become(connection, "ta_approve")
            service(connection).confirm(symbol, "eodhd", f"{symbol}.EU")


def update(engine: Engine, provider: FakeProvider, now: datetime = NOW) -> Sequence[UpdateResult]:
    with engine.begin() as connection:
        become(connection, "ta_worker")
        return service(connection, now).update(provider)


def test_only_a_listing_offered_in_euros_can_be_confirmed(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT)
    follow(clean_engine, APPLE)
    with clean_engine.begin() as connection:
        become(connection, "ta_approve")
        market_data = service(connection)
        for symbol, choice, message in (
            (APPLE, f"{APPLE}.US", "en euros"),
            (APPLE, "AUTRE.EU", "absente"),
            (WORLD, f"{APPLE}.EU", "absente"),
            ("XX", "XX.EU", "inconnu"),
        ):
            with pytest.raises(MarketDataError, match=message):
                market_data.confirm(symbol, "eodhd", choice)
        assert PostgresMarketDataStore(connection).listings() == [
            Listing(APPLE, False, "eodhd", f"{APPLE}.EU")
        ]
    with clean_engine.connect() as connection:
        found = connection.scalars(text("SELECT action FROM audit_log")).all()
    assert found.count("LISTING_CONFIRMED") == 1


def test_prices_are_completed_and_corrections_kept(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT)
    follow(clean_engine, APPLE)
    old = PriceBar(date(2026, 3, 27), Decimal(50), Decimal(49), Decimal(51), Decimal(48), 7)
    known = PriceBar(date(2026, 3, 30), Decimal(52), dividend=Decimal(1))
    first = FakeProvider({f"{APPLE}.EU": [old, known]})
    assert update(clean_engine, first) == [UpdateResult(APPLE, 2, date(2026, 3, 30))]
    assert first.calls == [(f"{APPLE}.EU", YESTERDAY - timedelta(days=400), YESTERDAY)]

    corrected = PriceBar(date(2026, 3, 30), Decimal(53))
    last = PriceBar(YESTERDAY, Decimal(54), split=Decimal(2))
    second = FakeProvider({f"{APPLE}.EU": [old, corrected, last]})
    later = NOW + timedelta(hours=1)
    assert update(clean_engine, second, later) == [UpdateResult(APPLE, 2, YESTERDAY)]
    assert second.calls[0][1] == date(2026, 3, 23)
    with clean_engine.connect() as connection:
        found = PostgresMarketDataStore(connection).series([APPLE, WORLD])
        assert set(found) == {APPLE}
        # Une correction qui ne dit rien du dividende n'efface pas celui déjà connu.
        assert found[APPLE].bars == (old, replace(corrected, dividend=Decimal(1)), last)
        assert found[APPLE].fetched_at == later
        assert connection.scalar(text("SELECT count(*) FROM price_bar")) == 4
    # À jour : aucun appel n'est consommé.
    assert update(clean_engine, FakeProvider({})) == [UpdateResult(APPLE, 0, YESTERDAY)]


def test_old_prices_are_read_again_to_learn_their_dividends(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT)
    follow(clean_engine, APPLE)
    days = [date(2026, 3, 26), date(2026, 3, 27), date(2026, 3, 30)]
    before = [PriceBar(day, Decimal(50)) for day in days]
    update(clean_engine, FakeProvider({f"{APPLE}.EU": before}))
    complete = [before[0], *(replace(bar, dividend=Decimal(0)) for bar in before[1:])]
    again = FakeProvider({f"{APPLE}.EU": complete})
    assert update(clean_engine, again, NOW + timedelta(hours=1))[0].new_bars == 2
    assert again.calls[0][1] == YESTERDAY - timedelta(days=400)
    # Une fois les dividendes connus, seules les dernières séances sont relues.
    last = FakeProvider({f"{APPLE}.EU": complete[1:]})
    assert update(clean_engine, last, NOW + timedelta(hours=2))[0].new_bars == 0
    assert last.calls[0][1] == date(2026, 3, 23)


def test_failures_and_quota_do_not_lose_what_was_received(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT)
    follow(clean_engine, APPLE, ETHER, WORLD)
    bar = PriceBar(date(2026, 3, 30), Decimal(5))
    provider = FakeProvider(
        {
            f"{ETHER}.EU": MarketDataError("panne"),
            f"{WORLD}.EU": [bar],
            f"{APPLE}.EU": QuotaExceededError("quota"),
        }
    )
    assert update(clean_engine, provider) == [
        UpdateResult(ETHER, 0, None, error="panne"),
        UpdateResult(WORLD, 1, bar.day),
        UpdateResult(APPLE, 0, None, error="quota"),
    ]
    # Le lendemain, les moins à jour passent en premier ; après le quota, plus aucun appel.
    again = FakeProvider({f"{ETHER}.EU": QuotaExceededError("quota")})
    assert [result.error for result in update(clean_engine, again)] == ["quota"] * 3
    assert len(again.calls) == 1
    assert update(clean_engine, FakeProvider({symbol: [bar] for symbol in provider.answers}))[
        2
    ] == (UpdateResult(WORLD, 0, bar.day))


def test_changing_the_listing_never_mixes_prices(clean_engine: Engine) -> None:
    load(clean_engine, EXPORT)
    follow(clean_engine, ETHER)
    update(clean_engine, FakeProvider({"ETH.EU": [PriceBar(YESTERDAY, Decimal(3000))]}))
    entered = {ETHER: [PriceBar(YESTERDAY, Decimal(2999))]}
    with clean_engine.begin() as connection, pytest.raises(MarketDataError, match="à la main"):
        service(connection).import_manual(entered)
    with clean_engine.begin() as connection:
        become(connection, "ta_approve")
        assert service(connection).confirm(ETHER, "manual", "").provider_symbol == ETHER
    with clean_engine.begin() as connection:
        become(connection, "ta_worker")
        market_data = service(connection)
        store = PostgresMarketDataStore(connection)
        assert store.series([ETHER])[ETHER].bars == ()
        assert market_data.import_manual(entered) == 1
        assert market_data.import_manual(entered) == 0
        assert store.series([ETHER])[ETHER].bars == tuple(entered[ETHER])
        with pytest.raises(MarketDataError, match="futur"):
            market_data.import_manual({ETHER: [PriceBar(date(2026, 4, 2), Decimal(1))]})


def test_commands(  # noqa: PLR0915
    environment: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    load(environment, EXPORT)
    clock = FixedClock(NOW)
    monkeypatch.setattr(market, "_CLOCK", clock)
    days = [
        date(2026, 1, 5) + timedelta(days=i) for i in range((YESTERDAY - date(2026, 1, 5)).days)
    ]

    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.params["api_token"] == "cle-fictive"  # noqa: S105
        path = request.url.path
        content: list[dict[str, object]] = []
        if path == f"/api/search/{APPLE}":
            row = {"Code": "APC", "Exchange": "XETRA", "Name": "Apple", "Currency": "EUR"}
            content = [row | {"ISIN": APPLE}]
        elif path == "/api/eod/APC.XETRA":
            split = date(2026, 3, 1)
            content = [{"warning": "one year"}]
            content += [{"date": str(d), "close": 200 if d < split else 50} for d in days]
        elif path == "/api/splits/APC.XETRA":
            content = [{"date": "2026-03-01", "split": "4/1"}]
        return httpx.Response(200, text=json.dumps(content))

    def client() -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(answer))

    monkeypatch.setattr(market, "new_client", client)

    def run(*arguments: str) -> tuple[int, str]:
        code = cli.main(arguments)
        captured = capsys.readouterr()
        assert "cle-fictive" not in captured.out + captured.err
        return code, captured.out + captured.err

    assert "clé EODHD absente" in run("prices-update")[1]
    monkeypatch.setenv("TA_EODHD_TOKEN", "cle-fictive")
    assert "Aucune cotation confirmée" in run("prices-update")[1]
    assert "Aucune cotation trouvée" in run("listing-search", ETHER)[1]
    assert run("listing-search", APPLE) == (0, "APC.XETRA | EUR | Apple\n")
    assert "cotation non confirmée" in run("indicators", APPLE)[1]
    assert run("listing-confirm", APPLE, "APC.XETRA")[0] == 0
    code, output = run("prices-update")
    assert (code, "historique raccourci" in output) == (0, True)

    output = run("value", "--portfolio", "principal")[1]
    assert "cours 50" in output
    assert "eodhd:APC.XETRA, FRESH) | valeur 150 EUR" in output
    assert "TOTAL INCOMPLET, sans prix pour : ETH, IE00BK5BQT80" in output
    assert "points à qualifier ouverts" in run("performance", "--portfolio", "principal")[1]
    output = run("indicators", APPLE)[1]
    assert "RSI 14 : 50.0000" in output
    assert "/ historique insuffisant" in output

    for symbol, close in ((ETHER, "2500"), (WORLD, "110")):
        assert run("listing-confirm", symbol, "--manual")[0] == 0
        path = tmp_path / "prix.csv"
        rows = "".join(f"{symbol},{day},{close},EUR,\n" for day in days)
        path.write_text(f"symbol,day,close,currency,split\n{rows}", encoding="utf-8")
        assert run("prices-import", str(path)) == (0, f"{len(days)} cours ajoutés ou corrigés.\n")
    with environment.connect() as connection:
        reference = connection.scalar(
            text("SELECT reference FROM movement WHERE type = 'FREE_RECEIPT'")
        )
    run("qualify", reference or "", "--cost", "0", "--note", "x", "--portfolio", "principal")
    output = run("value", "--portfolio", "principal")[1]
    # 3 x 50 + 2 x 110 + 0,0401 x 2500 + 1038,31 d'espèces
    assert "Total : 1508.56 EUR" in output
    output = run("performance", "--portfolio", "principal")[1]
    assert "TOTAL du 2026-01-04 au 2026-03-31" in output
    # 1000 + 500 d'apports - 12,34 de carte : le reste est un gain de 20,90 €.
    assert "apports nets 1487.66 EUR, gain 20.9 EUR" in output
    assert "ne garantissent rien" in output


def test_a_failed_update_is_visible(
    environment: Engine, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    load(environment, EXPORT)
    follow(environment, APPLE)
    monkeypatch.setenv("TA_EODHD_TOKEN", "cle-fictive")
    refused = httpx.MockTransport(lambda _: httpx.Response(429))
    monkeypatch.setattr(market, "new_client", lambda: httpx.Client(transport=refused))
    assert cli.main(["prices-update"]) == 1
    assert "ÉCHEC" in capsys.readouterr().out
    assert cli.main(["value", "--portfolio", "absent"]) == 1
    assert "inconnu" in capsys.readouterr().err
