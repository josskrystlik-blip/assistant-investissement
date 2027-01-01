"""UNIT-020, UNIT-021 et INT-020 : cours, indicateurs, fournisseur, fichier manuel."""

import json
import logging
import math
from datetime import date, timedelta
from decimal import Decimal

import httpx
import pytest
from pydantic import SecretStr

from trading_assistant.market_data.adapters.eodhd import EodhdProvider, new_client
from trading_assistant.market_data.adapters.price_csv import read_prices
from trading_assistant.market_data.domain import indicators
from trading_assistant.market_data.domain.co_movement import measure
from trading_assistant.market_data.domain.prices import (
    Listing,
    PriceBar,
    PriceSeries,
    changed_bars,
)
from trading_assistant.market_data.ports import Candidate, KnownInstrument
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import (
    ImportRefusedError,
    InvalidValueError,
    MarketDataError,
    QuotaExceededError,
)

TODAY = date(2026, 6, 15)
STOCK = Listing("US0378331005", False, "eodhd", "APC.XETRA")
CRYPTO = Listing("ETH", True, "eodhd", "ETH-EUR.CC")
KEY = "cle-fictive"


def bars(*closes: str, last: date = TODAY) -> tuple[PriceBar, ...]:
    first = last - timedelta(days=len(closes) - 1)
    return tuple(
        PriceBar(first + timedelta(days=i), Decimal(close)) for i, close in enumerate(closes)
    )


def series(items: tuple[PriceBar, ...], listing: Listing = STOCK) -> PriceSeries:
    return PriceSeries(listing, items, None)


def of_floats(values: list[float], listing: Listing = STOCK) -> PriceSeries:
    return series(bars(*(f"{value:.6f}" for value in values)), listing)


@pytest.mark.parametrize(
    ("items", "listing", "state"),
    [
        ((), STOCK, DataState.MISSING),
        (bars("1", last=TODAY - timedelta(days=5)), STOCK, DataState.FRESH),
        (bars("1", last=TODAY - timedelta(days=6)), STOCK, DataState.STALE),
        (bars("1", last=TODAY - timedelta(days=2)), CRYPTO, DataState.FRESH),
        (bars("1", last=TODAY - timedelta(days=3)), CRYPTO, DataState.STALE),
        (bars("10", "15"), STOCK, DataState.FRESH),
        (bars("10", "15.01"), STOCK, DataState.UNCERTAIN),
        (bars("10", "4.99"), STOCK, DataState.UNCERTAIN),
        (bars("10", "1", *["1"] * 8), STOCK, DataState.UNCERTAIN),
        (bars("10", "1", *["1"] * 9), STOCK, DataState.FRESH),
        ((PriceBar(TODAY, Decimal(5), high=Decimal(4)),), STOCK, DataState.UNCERTAIN),
        ((PriceBar(TODAY, Decimal(5), low=Decimal(6)),), STOCK, DataState.UNCERTAIN),
    ],
)
def test_the_state_of_the_data(
    items: tuple[PriceBar, ...], listing: Listing, state: DataState
) -> None:
    assert series(items, listing).state(TODAY) is state


def test_a_split_is_neither_a_jump_nor_a_fall() -> None:
    before, after = bars("100", "100", "10.5")[1:]
    split = PriceBar(after.day, after.close, split=Decimal(10))
    found = series((before, split))
    assert found.state(TODAY) is DataState.FRESH
    assert found.adjusted_closes() == [10.0, 10.5]
    assert split.as_json() != after.as_json()


def test_only_new_or_corrected_bars_are_kept() -> None:
    known = bars("1", "2", "3")
    corrected = PriceBar(known[1].day, Decimal("2.5"))
    fresh = PriceBar(TODAY + timedelta(days=1), Decimal(4))
    assert changed_bars(known, (known[0], corrected, known[2], fresh)) == (corrected, fresh)


def test_impossible_bars() -> None:
    for values in ({"close": Decimal(0)}, {"split": Decimal(-1)}, {"volume": -1}):
        with pytest.raises(InvalidValueError):
            PriceBar(**({"day": TODAY, "close": Decimal(1)} | values))  # type: ignore[arg-type]
    with pytest.raises(InvalidValueError):
        PriceBar(TODAY, Decimal("NaN"))
    with pytest.raises(InvalidValueError):
        PriceBar(TODAY, Decimal(1), dividend=Decimal(-1))


# Clôtures de l'exemple de RSI de J. Welles Wilder repris par StockCharts, RSI attendu : 70,53.
WILDER = """44.34 44.09 44.15 43.61 44.33 44.83 45.10 45.42 45.84 46.08 45.89 46.03 45.61 46.28
46.28 46.00 46.03 46.41 46.22 45.64"""


def test_rsi_against_a_published_example() -> None:
    closes = [float(value) for value in WILDER.split()]
    first = indicators.rsi(closes[:15])
    last = indicators.rsi(closes)
    assert first == pytest.approx(70.46, abs=0.01)
    assert last == pytest.approx(57.92, abs=0.02)
    assert indicators.rsi(closes[:14]) is None
    assert indicators.rsi([1.0] * 20) == 50
    assert indicators.rsi([float(i) for i in range(1, 20)]) == 100


def test_averages_and_macd_against_their_definition() -> None:
    line = [float(value) for value in range(1, 101)]
    assert indicators.sma(line, 20) == 90.5
    assert indicators.ema([1, 2, 3, 7], 3) == [2, 4.5]
    # Sur une droite, une moyenne exponentielle retarde de (période - 1) / 2.
    result = indicators.macd(line)
    assert result is not None
    assert result.line == pytest.approx(7)
    assert result.signal == pytest.approx(7)
    assert result.histogram == pytest.approx(0)
    assert indicators.macd(line[:33]) is None
    assert indicators.macd(line[:34]) is not None


def test_volatility_against_its_definition() -> None:
    closes = [100 * math.exp(0.01 * (i % 2)) for i in range(31)]
    expected = 0.01 * math.sqrt(30 / 29) * math.sqrt(252)
    assert indicators.annual_volatility(closes, 252) == pytest.approx(expected)
    assert indicators.annual_volatility(closes[1:], 252) is None


def test_a_short_history_gives_nothing_rather_than_a_guess() -> None:
    empty = indicators.compute(series(()))
    assert empty == indicators.Indicators(0, *[None] * 10)
    long = indicators.compute(of_floats([10 + i % 7 for i in range(250)], CRYPTO))
    assert (long.support, long.resistance, long.bar_count) == (10, 16, 250)
    assert long.average_volume is None
    assert None not in (long.sma_200, long.rsi_14, long.macd, long.annual_volatility)


def provider(*answers: httpx.Response | Exception) -> tuple[EodhdProvider, list[httpx.Request]]:
    requests: list[httpx.Request] = []
    remaining = list(answers)

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        result = remaining.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    client = httpx.Client(transport=httpx.MockTransport(answer))
    return EodhdProvider(client, SecretStr(KEY)), requests


def reply(content: object) -> httpx.Response:
    return httpx.Response(200, text=json.dumps(content))


ROW = {"date": "2026-06-10", "open": 0, "high": 201.5, "low": 199, "close": 200.1, "volume": 12}
JUNE = (date(2026, 6, 1), date(2026, 6, 14))


def test_provider_prices_are_exact_and_carry_their_splits() -> None:
    rows = [ROW | {"date": "2026-06-12", "close": 20.01, "high": 21, "low": 19}, ROW]
    # La division tombe un jour sans cotation : elle vaut pour la séance suivante.
    found, requests = provider(reply(rows), reply([{"date": "2026-06-11", "split": "10.0/1.0"}]))
    result = found.daily_bars("APC.XETRA", *JUNE)
    assert result.is_limited is False
    assert result.bars == (
        PriceBar(date(2026, 6, 10), Decimal("200.1"), None, Decimal("201.5"), Decimal(199), 12),
        PriceBar(
            date(2026, 6, 12),
            Decimal("20.01"),
            None,
            Decimal(21),
            Decimal(19),
            12,
            Decimal(10),
        ),
    )
    assert requests[0].url.host == "eodhd.com"
    assert requests[0].url.path == "/api/eod/APC.XETRA"
    assert requests[0].url.params["from"] == "2026-06-01"
    assert requests[1].url.path == "/api/splits/APC.XETRA"


def row(day: int, close: float, adjusted: float | None) -> dict[str, object]:
    return ROW | {"date": f"2026-06-{day:02}", "close": close, "adjusted_close": adjusted}


@pytest.mark.parametrize(
    ("rows", "split", "dividend"),
    [
        # 2 € détachés le 2 juin sur un cours de 100 € : avant, le cours ajusté perd 2 %.
        ([row(1, 100, 98), row(2, 99, 99)], "1/1", Decimal(2)),
        ([row(1, 100, 100), row(2, 99, 99)], "1/1", Decimal(0)),
        ([row(1, 33.333, 33.3331), row(2, 30, 30)], "1/1", Decimal(0)),  # simple arrondi
        # Division par dix le même jour : 0,20 € par nouveau titre.
        ([row(1, 100, 9.8), row(2, 9.9, 9.9)], "10/1", Decimal("0.2")),
        ([row(1, 100, None), row(2, 99, 99)], "1/1", None),
        ([row(1, 100, 110), row(2, 99, 99)], "1/1", None),  # incohérent : rien n'est deviné
    ],
)
def test_dividends_come_from_the_adjusted_close(
    rows: list[object], split: str, dividend: Decimal | None
) -> None:
    found, _ = provider(reply(rows), reply([{"date": "2026-06-02", "split": split}]))
    first, second = found.daily_bars("X.F", *JUNE).bars
    assert first.dividend is None  # rien à quoi le comparer
    assert second.dividend == dividend


def test_a_shortened_history_is_reported() -> None:
    found, _ = provider(reply([ROW, {"warning": "one year"}]), reply([]))
    assert found.daily_bars("X.F", *JUNE).is_limited is True
    found, requests = provider(reply([]))
    assert found.daily_bars("X.F", *JUNE).bars == ()
    assert len(requests) == 1


def test_search_keeps_the_exact_instrument_only() -> None:
    apple = {"Code": "APC", "Exchange": "XETRA", "Name": "Apple", "Currency": "EUR"}
    found, _ = provider(
        reply([apple | {"ISIN": STOCK.symbol}, apple | {"ISIN": "US5949181045"}, apple])
    )
    assert found.search(KnownInstrument(STOCK.symbol, False)) == [
        Candidate("APC.XETRA", "Apple", "EUR")
    ]
    pair = {"Code": "ETH-EUR", "Exchange": "CC", "Name": "Ethereum", "Currency": "?"}
    found, requests = provider(reply([pair, pair | {"Code": "ETH-USD"}, pair | {"Exchange": "X"}]))
    assert found.search(KnownInstrument("ETH", True)) == [
        Candidate("ETH-EUR.CC", "Ethereum", "EUR")
    ]
    assert requests[0].url.path == "/api/search/ETH-EUR"


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (httpx.Response(401), "clé refusée"),
        (httpx.Response(403), "abonnement"),
        (httpx.Response(404), "inconnu"),
        (httpx.Response(302, headers={"location": "https://x.test"}), "302"),
        (httpx.Response(429), "dépassé"),
        (httpx.Response(402), "dépassé"),
        (httpx.ConnectError(f"https://eodhd.com?api_token={KEY}"), "injoignable"),
        (httpx.Response(200, text="<html>"), "illisible"),
        (httpx.Response(200, text='{"a": 1}'), "inattendue"),
        (httpx.Response(200, content=b"x" * (10 * 1024 * 1024 + 1)), "volumineuse"),
    ],
)
def test_provider_failures_never_show_the_key(
    answer: httpx.Response | Exception, message: str
) -> None:
    found, _ = provider(answer)
    with pytest.raises(MarketDataError, match=message) as caught:
        found.daily_bars("X.F", *JUNE)
    assert KEY not in repr(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ or caught.value.__context__ is None
    assert isinstance(caught.value, QuotaExceededError) is (message == "dépassé")


@pytest.mark.parametrize(
    ("rows", "splits"),
    [
        ([ROW | {"close": 0}], []),
        ([ROW | {"close": None}], []),
        ([ROW | {"close": "200"}], []),
        ([ROW | {"date": "hier"}], []),
        ([ROW, ROW], []),
        ([ROW | {"date": "2025-01-01"}], []),
        ([ROW], [{"date": "2026-06-01", "split": "10/0"}]),
        ([ROW], [{"date": "2026-06-01", "split": "dix"}]),
    ],
)
def test_a_doubtful_answer_is_refused(rows: list[object], splits: list[object]) -> None:
    found, _ = provider(reply(rows), reply(splits))
    with pytest.raises(MarketDataError):
        found.daily_bars("X.F", *JUNE)


def test_provider_setup() -> None:
    logging.getLogger("httpx").setLevel(logging.INFO)
    with new_client() as client:
        assert not logging.getLogger("httpx").isEnabledFor(logging.INFO)
        assert client.follow_redirects is False
        with pytest.raises(MarketDataError, match="absente"):
            EodhdProvider(client, SecretStr(""))


HEADER = "symbol,day,close,currency,split\n"


def test_manual_prices() -> None:
    content = HEADER + "ETH,2026-06-02,3000.5,EUR,\nETH,2026-06-01,2900,EUR,2\n"
    assert read_prices(content.encode()) == {
        "ETH": [
            PriceBar(date(2026, 6, 1), Decimal(2900), split=Decimal(2)),
            PriceBar(date(2026, 6, 2), Decimal("3000.5")),
        ]
    }


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ("", "aucun cours"),
        ("ETH,2026-06-01,1,USD,", "euro"),
        ("ETH,2026-06-01,,EUR,", "manquant"),
        ("ETH,2026-06-01,0,EUR,", "non positif"),
        ("ETH,01/06/2026,1,EUR,", "day"),
        (",2026-06-01,1,EUR,", "vide"),
        ("ETH,2026-06-01,1,EUR,\nETH,2026-06-01,2,EUR,", "même jour"),
    ],
)
def test_bad_manual_prices(rows: str, message: str) -> None:
    with pytest.raises(ImportRefusedError, match=message):
        read_prices((HEADER + rows).encode())


def test_correlations_and_past_losses() -> None:
    up = [str(100 + i % 5) for i in range(70)]
    down = [str(200 - 2 * (i % 5)) for i in range(70)]
    falling = PriceSeries(STOCK, bars(*down), None)
    rising = PriceSeries(CRYPTO, bars(*up), None)
    found = measure({"A": falling, "B": rising}, {"A": 0.5, "B": 0.25})
    assert found is not None
    assert (found.day_count, found.last_day) == (70, TODAY)
    correlation = found.correlations["A", "B"]
    assert correlation is not None
    assert correlation < -0.99
    assert found.worst_losses[1] == pytest.approx(_worst(down, up))
    flat = PriceSeries(STOCK, bars(*["5"] * 70), None)
    still = measure({"A": flat, "B": rising}, {"A": 1, "B": 0})
    assert still is not None
    assert (still.correlations["A", "B"], still.worst_losses[20]) == (None, 0)


def _worst(first: list[str], second: list[str]) -> float:
    days = range(1, len(first))
    return min(
        0.5 * (float(first[i]) / float(first[i - 1]) - 1)
        + 0.25 * (float(second[i]) / float(second[i - 1]) - 1)
        for i in days
    )


def test_a_short_common_history_gives_no_loss() -> None:
    series = PriceSeries(STOCK, bars(*["5"] * 60), None)
    assert measure({"A": series}, {"A": 1}) is None
    assert measure({}, {"A": 1}) is None
    assert measure({}, {}) is None
