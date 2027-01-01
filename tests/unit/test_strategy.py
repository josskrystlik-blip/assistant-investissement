"""UNIT-022 à UNIT-026 : stratégies, coûts, absence d'anticipation, mesures et trois périodes."""

import json
import math
import random
from collections.abc import Mapping
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as some

from trading_assistant.market_data.domain.indicators import rsi, sma
from trading_assistant.market_data.domain.prices import Listing, PriceBar, PriceSeries
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.errors import StrategyError
from trading_assistant.shared.money import Money, plain
from trading_assistant.strategy.adapters.plan_json import read_plan
from trading_assistant.strategy.domain.engine import Replay, replay
from trading_assistant.strategy.domain.evaluation import PERIODS, as_json, evaluate
from trading_assistant.strategy.domain.market import Market
from trading_assistant.strategy.domain.metrics import measure
from trading_assistant.strategy.domain.plan import Assumptions
from trading_assistant.strategy.domain.rules import (
    BuyAndHold,
    Combined,
    Decision,
    DollarCostAveraging,
    Momentum,
    MovingAverages,
    Rebalancing,
    Rsi,
)
from trading_assistant.strategy.domain.signals import signals

PLAN = (Path(__file__).parents[1] / "fixtures/strategies.json").read_bytes()
MONDAY = date(2026, 1, 5)
HALF = Decimal("0.5")


def eur(amount: str) -> Money:
    return Money.of(amount, "EUR")


FREE = Assumptions(eur("1000"), eur("0"), Decimal(0), Decimal(0), Decimal(1), True, Decimal(0))


def listed(symbol: str, bars: list[PriceBar], *, crypto: bool = False) -> PriceSeries:
    return PriceSeries(Listing(symbol, crypto, "manual", symbol), tuple(bars), None)


def daily(symbol: str, *closes: object, first: date = MONDAY, **known: Any) -> PriceSeries:  # noqa: ANN401
    fields = {"volume": 1_000_000, "dividend": Decimal(0)} | known
    bars = [
        PriceBar(first + timedelta(days=n), Decimal(str(close)), **fields)
        for n, close in enumerate(closes)
    ]
    return listed(symbol, bars)


def edit(series: PriceSeries, index: int, **changes: Any) -> PriceSeries:  # noqa: ANN401
    bars = list(series.bars)
    bars[index] = replace(bars[index], **changes)
    return replace(series, bars=tuple(bars))


def market(*series: PriceSeries) -> Market:
    found = {item.listing.symbol: item for item in series}
    return Market.of(found, list(found))


def walk(seed: int, count: int = 400, *, crypto: bool = False) -> PriceSeries:
    """Cours fictifs tirés au hasard, toujours les mêmes pour une même graine."""
    chance = random.Random(seed)  # noqa: S311
    price, day, bars = 100.0, MONDAY, []
    while len(bars) < count:
        if crypto or day.weekday() < 5:
            price *= 1 + chance.gauss(0.0003, 0.015)
            opening = price * (1 + chance.gauss(0, 0.003))
            bars.append(
                PriceBar(
                    day,
                    Decimal(f"{price:.4f}"),
                    Decimal(f"{opening:.4f}"),
                    volume=10_000,
                    dividend=Decimal(0),
                )
            )
        day += timedelta(days=1)
    return listed(f"{'C' if crypto else 'S'}{seed}", bars, crypto=crypto)


def buy(**weights: str) -> Decision:
    return Decision({symbol: Decimal(weight) for symbol, weight in weights.items()})


def run(found: Market, decisions: Mapping[int, Decision], rules: Assumptions = FREE) -> Replay:
    return replay(found, decisions, 0, len(found.days) - 1, rules)


def amounts(found: Replay) -> list[str]:
    return [plain(value.amount) for value in found.values]


# --- Moteur et coûts -------------------------------------------------------------------------


def test_a_decision_is_executed_at_the_next_session() -> None:
    found = run(market(daily("A", 10, 20, 40)), {0: buy(A="1")})
    # Décidé à 10 mais acheté à 20 : la hausse de la nuit est perdue.
    assert amounts(found) == ["1000", "1000", "2000"]
    assert found.order_count == 1


def test_the_opening_price_is_used_when_known() -> None:
    series = edit(daily("A", 10, 20, 40), 1, open=Decimal(16))
    assert amounts(run(market(series), {0: buy(A="1")})) == ["1000", "1250", "2500"]


def test_every_cost_is_counted() -> None:
    rules = replace(FREE, fee_per_order=eur("1"), spread=Decimal("0.02"), slippage=Decimal("0.01"))
    found = run(market(daily("A", 10, 10, 10, 10)), {0: buy(A="0.5"), 1: buy(A="0")}, rules)
    # Achat de 50 titres à 10,20 + 1 € ; vente à 9,80 - 1 €.
    assert [str(v.amount.normalize()) for v in found.values[1:]] == ["989", "978", "978"]
    assert found.fees == eur("2")
    assert found.price_costs == eur("20")
    assert found.gains == (eur("-22"),)


def test_purchases_never_exceed_the_cash() -> None:
    rules = replace(FREE, fee_per_order=eur("1"), spread=Decimal("0.01"))
    found = run(market(daily("A", 7, 7, 7), daily("B", 3, 3, 3)), {0: buy(A=".7", B=".3")}, rules)
    assert found.values[-1] < eur("995")
    assert eur("993") < found.values[-1]
    poor = replace(rules, capital=eur("1"))
    assert run(market(daily("A", 7, 7)), {0: buy(A="1")}, poor).order_count == 0


def test_whole_shares_only() -> None:
    rules = replace(FREE, fractional=False)
    found = run(market(daily("A", 300, 300, 400)), {0: buy(A="1")}, rules)
    assert amounts(found)[-1] == "1300"  # 3 titres et 100 € d'espèces


def test_the_volume_limits_an_order_which_then_goes_on() -> None:
    rules = replace(FREE, max_volume_share=Decimal("0.1"))
    found = run(market(daily("A", 10, 10, 10, 10, 20, volume=400)), {0: buy(A="1")}, rules)
    assert found.limited_orders == 2
    assert found.order_count == 3
    assert amounts(found)[-1] == "2000"
    sale = run(
        market(daily("A", 10, 10, 10, 10, 10, volume=600)), {0: buy(A="1"), 2: buy(A="0")}, rules
    )
    assert (sale.limited_orders, len(sale.gains)) == (2, 2)


def test_a_spread_purchase_goes_on_when_the_volume_is_short() -> None:
    rules = replace(FREE, max_volume_share=Decimal("0.1"))
    found = run(
        market(daily("A", 10, 10, 10, 20, volume=300)),
        {0: Decision({"A": Decimal(1)}, HALF)},
        rules,
    )
    # 30 titres, puis les 20 qui manquaient : 500 € investis, 500 € gardés.
    assert amounts(found)[-1] == "1500"


def test_an_unknown_volume_or_dividend_is_counted() -> None:
    found = run(market(daily("A", 10, 10, 10, volume=None, dividend=None)), {0: buy(A="1")})
    assert found.orders_without_volume == 1
    assert found.unknown_dividends == 1


def test_dividends_go_to_who_held_the_share_the_day_before() -> None:
    series = edit(edit(daily("A", 10, 10, 10, 10), 1, dividend=Decimal(5)), 2, dividend=Decimal(1))
    found = run(market(series), {0: buy(A="1")})
    assert found.dividends == eur("100")
    assert amounts(found) == ["1000", "1000", "1100", "1100"]


def test_a_split_changes_nothing_to_the_value() -> None:
    series = edit(daily("A", 10, 10, "3.3333", 5), 2, split=Decimal(3))
    found = run(market(series), {0: buy(A="1")})
    assert amounts(found)[-1] == "1500"
    assert market(series).closes("A") == pytest.approx([10, 10, 9.9999, 15])
    rules = replace(FREE, fractional=False)
    odd = edit(daily("A", 300, 300, 200, 200), 2, split=Decimal("1.5"))
    sold = run(market(odd), {0: buy(A="1"), 2: buy(A="0")}, rules)
    assert amounts(sold)[-1] == "1000"  # la fraction née de la division est vendue aussi


def test_an_order_waits_until_the_instrument_trades() -> None:
    late = daily("A", 10, 20, first=MONDAY + timedelta(days=3))
    found = run(market(late, daily("B", 1, 1, 1, 1, 1)), {0: buy(A="1", B="0")})
    assert amounts(found) == ["1000"] * 4 + ["2000"]


def test_a_sale_that_does_not_cover_its_fee_is_not_placed() -> None:
    rules = replace(FREE, capital=eur("100"), fee_per_order=eur("50"))
    found = run(market(daily("A", 10, 10, 1, 1)), {0: buy(A="1"), 1: buy(A="0")}, rules)
    assert found.gains == ()


# --- Familles ----------------------------------------------------------------------------------


def targets(found: Mapping[int, Decision]) -> dict[int, dict[str, str]]:
    return {i: {s: str(w) for s, w in d.weights.items()} for i, d in found.items()}


def test_moving_averages_follow_the_trend() -> None:
    found = market(daily("A", 5, 4, 3, 4, 6, 8, 5, 2))
    rule = MovingAverages(2, 3)
    assert rule.states(found, 0)["A"] == [None, None, False, False, True, True, True, False]
    assert targets(rule.decisions(found, {"A": HALF}, 0)) == {4: {"A": "0.5"}, 7: {"A": "0"}}
    # Partir en cours de route reprend la position du moment.
    assert targets(rule.decisions(found, {"A": HALF}, 5)) == {5: {"A": "0.5"}, 7: {"A": "0"}}


def test_rsi_buys_low_and_sells_high() -> None:
    found = market(daily("A", 10, 9, 8, 7, 8, 9, 10, 11))
    assert Rsi(2, 30, 70).states(found, 0)["A"] == [
        None,
        None,
        True,
        True,
        True,
        False,
        False,
        False,
    ]
    closes = found.closes("A")
    assert rsi(closes, 2) == pytest.approx(100 * 0.96875 / (0.96875 + 0.015625), abs=5)
    assert rsi([], 2) is None


def test_momentum_keeps_the_best_rising_instruments() -> None:
    rule = Momentum(20, 1, 1)
    days = range(70)
    found = market(
        daily("A", *(100 + day for day in days)),
        daily("B", *(100 + (3 * day if day > 40 else 0) for day in days)),
        daily("C", *(100 - day for day in days)),
    )
    weights = dict.fromkeys(("A", "B", "C"), Decimal(1))
    decisions = targets(rule.decisions(found, weights, 20))
    # A dès le départ ; B l'emporte à la première séance de mars. C baisse : jamais retenu.
    assert decisions == {20: {"A": "1"}, 55: {"A": "0", "B": "1"}}
    assert rule.states(found, 10)["A"][10:12] == [None, None]


def test_scheduled_families() -> None:
    found = market(daily("A", *([10] * 120)))  # du 5 janvier au 4 mai
    weights = {"A": Decimal(1)}
    assert list(BuyAndHold().decisions(found, weights, 3)) == [3]
    assert list(Rebalancing(1).decisions(found, weights, 0)) == [0, 27, 55, 86, 116]
    assert list(Rebalancing(2).decisions(found, weights, 0)) == [0, 55, 116]
    staggered = DollarCostAveraging(4, 1).decisions(found, weights, 0)
    assert list(staggered) == [0, 27, 55, 86]
    assert staggered[0].instalment == Decimal("0.25")
    assert {rule.warm_up for rule in (BuyAndHold(), Rebalancing(1), DollarCostAveraging(4, 1))} == {
        1
    }


def test_rebalancing_restores_the_weights() -> None:
    found = run(
        market(daily("A", 10, 10, 20, 20), daily("B", 10, 10, 10, 10)),
        {0: buy(A=".5", B=".5"), 2: buy(A=".5", B=".5")},
    )
    assert found.gains == (eur("125"),)  # 12,5 titres achetés 10 et vendus 20


def test_combined_rules_vote() -> None:
    found = market(daily("A", 5, 4, 3, 4, 6, 8, 5, 2))
    members = (MovingAverages(1, 2), MovingAverages(2, 3))
    both = Combined(members, 2)
    assert both.states(found, 0)["A"] == [None, None, False, False, True, True, False, False]
    assert Combined(members, 1).states(found, 0)["A"][3] is True
    assert both.warm_up == 3
    assert list(both.decisions(found, {"A": HALF}, 0)) == [4, 6]


@pytest.mark.parametrize(
    "build",
    [
        lambda: MovingAverages(5, 5),
        lambda: Rsi(1, 30, 70),
        lambda: Rsi(14, 70, 30),
        lambda: Momentum(0, 1, 1),
        lambda: Momentum(1, 0, 1),
        lambda: Momentum(1, 1, 0),
        lambda: Rebalancing(0),
        lambda: DollarCostAveraging(0, 1),
        lambda: DollarCostAveraging(1, 0),
        lambda: Combined((MovingAverages(1, 2),), 1),
        lambda: Combined((MovingAverages(1, 2), Rsi(2, 30, 70)), 3),
        lambda: replace(FREE, capital=eur("0")),
        lambda: replace(FREE, spread=Decimal(1)),
        lambda: replace(FREE, max_volume_share=Decimal(0)),
        lambda: replace(FREE, risk_free_rate=Decimal(1)),
        lambda: Market.of({}, ["A"]),
    ],
)
def test_contradictory_settings_are_refused(build: Any) -> None:  # noqa: ANN401
    with pytest.raises(StrategyError):
        build()


# --- Absence d'anticipation --------------------------------------------------------------------

SERIES = {item.listing.symbol: item for item in (walk(1), walk(2), walk(3, 560, crypto=True))}


@settings(max_examples=12, deadline=None)
@given(cut=some.integers(120, 380), factor=some.sampled_from([0.2, 0.9, 1.1, 5.0]))
def test_the_future_never_changes_the_past(cut: int, factor: float) -> None:
    """Change tous les cours après une date : décisions et valeurs d'avant restent identiques."""
    plan = read_plan(PLAN)
    original = Market.of(SERIES, plan.symbols)
    last = original.days[cut]
    changed = {
        symbol: replace(
            series,
            bars=tuple(
                bar
                if bar.day <= last
                else replace(
                    bar,
                    close=Decimal(f"{float(bar.close) * factor:.4f}"),
                    open=None,
                    split=Decimal(2 if bar.day.day == 1 else 1),
                    dividend=Decimal(1),
                    volume=1,
                )
                for bar in series.bars
            ),
        )
        for symbol, series in SERIES.items()
    }
    other = Market.of(changed, plan.symbols)
    for strategy in plan.strategies:
        for variant in strategy.variants:
            before = original.only(sorted(strategy.weights))
            after = other.only(sorted(strategy.weights))
            known = variant.rule.decisions(before, strategy.weights, 100)
            again = variant.rule.decisions(after, strategy.weights, 100)
            assert {i: d for i, d in known.items() if i <= cut} == {
                i: d for i, d in again.items() if i <= cut
            }
            end = len(original.days) - 1
            first = replay(before, known, 100, end, plan.assumptions)
            second = replay(after, again, 100, end, plan.assumptions)
            kept = cut - 100 + 1
            assert first.values[:kept] == second.values[:kept]


# --- Mesures -----------------------------------------------------------------------------------


def outcome(values: list[float], gains: tuple[str, ...] = (), step: int = 1) -> Replay:
    days = tuple(MONDAY + timedelta(days=n * step) for n in range(len(values)))
    money = tuple(Money.rounded(str(value), "EUR", 8) for value in values)
    zero = eur("0")
    return Replay(days, money, tuple(map(eur, gains)), 0, zero, zero, zero, 0, 0, 0)


def test_the_eight_metrics_by_hand() -> None:
    values = [100.0]
    for n in range(40):
        values.append(values[-1] * (1.02 if n % 2 == 0 else 0.99))
    found = measure(outcome(values, ("30", "-10", "0", "-5")), per_year=252, risk_free_rate=0)
    assert found.total_return == pytest.approx((1.02 * 0.99) ** 20 - 1)
    assert found.max_drawdown == pytest.approx(-0.01)
    deviation = 0.015 * math.sqrt(40 / 39)
    assert found.volatility == pytest.approx(deviation * math.sqrt(252))
    assert found.sharpe == pytest.approx(0.005 / deviation * math.sqrt(252))
    assert found.sortino == pytest.approx(0.005 / (0.01 / math.sqrt(2)) * math.sqrt(252))
    assert found.win_rate == 0.25
    assert found.profit_factor == 2
    assert found.annualised_return is None
    richer = measure(outcome(values), per_year=252, risk_free_rate=0.05)
    assert richer.sharpe is not None
    assert richer.sharpe < found.sharpe
    assert richer.win_rate is richer.profit_factor is None


def test_a_measure_without_enough_data_is_unknown() -> None:
    short = measure(outcome([100, 90, 120]), per_year=252, risk_free_rate=0)
    assert short.volatility is short.sharpe is short.sortino is None
    assert short.max_drawdown == pytest.approx(-0.1)
    flat = measure(outcome([100.0] * 40, ("3",)), per_year=252, risk_free_rate=0)
    assert flat.volatility == 0
    assert flat.sharpe is flat.sortino is flat.profit_factor is None
    year = measure(outcome([100, 121], step=730), per_year=252, risk_free_rate=0)
    assert year.annualised_return == pytest.approx(0.1)


# --- Trois périodes ----------------------------------------------------------------------------


def test_training_chooses_and_the_last_period_stays_apart() -> None:
    plan = read_plan(PLAN)
    report = evaluate(plan, SERIES)
    assert list(report.bounds) == sorted(set(report.bounds))
    by_name = {item.strategy.name: item for item in report.evaluations}
    averages = by_name["Moyennes"]
    assert len(averages.trials) == 4
    best = max(averages.trials, key=lambda trial: trial.sharpe or -math.inf)
    assert averages.results["TRAIN"].metrics == best
    for item in report.evaluations:
        dates = [(r.replay.days[0], r.replay.days[-1]) for r in item.results.values()]
        assert dates == [*zip(report.bounds, report.bounds[1:], strict=False)]
        # Chaque période repart du même capital, sans rien garder de la précédente.
        assert {r.replay.values[0] for r in item.results.values()} == {plan.assumptions.capital}
    # Bouleverser l'essai final ne change pas le réglage retenu.
    limit = report.bounds[2]
    shaken = {
        symbol: replace(
            series,
            bars=tuple(
                bar if bar.day <= limit else replace(bar, close=1 / bar.close, open=None)
                for bar in series.bars
            ),
        )
        for symbol, series in SERIES.items()
    }
    again = evaluate(plan, shaken)
    assert set(again.doubtful) == set(SERIES)
    for old, new in zip(report.evaluations, again.evaluations, strict=True):
        assert old.chosen == new.chosen
        assert old.results["VALIDATION"] == new.results["VALIDATION"]


def test_the_report_has_no_float_and_a_short_history_is_refused() -> None:
    plan = read_plan(PLAN)
    document: Any = as_json(evaluate(plan, SERIES))
    assert "float" not in {
        type(value).__name__
        for item in document["strategies"]
        for p in item["periods"]
        for value in p.values()
    }
    assert [p["name"] for p in document["strategies"][0]["periods"]] == list(PERIODS)
    assert document["doubtful"] == []
    short = {s: replace(item, bars=item.bars[:150]) for s, item in SERIES.items()}
    with pytest.raises(StrategyError, match="la plus longue à démarrer"):
        evaluate(plan, short)
    tiny = {s: replace(item, bars=item.bars[:3]) for s, item in SERIES.items()}
    with pytest.raises(StrategyError, match="historique trop court"):
        evaluate(plan, tiny)


def test_a_strategy_that_only_shines_in_training_is_fragile() -> None:
    closes = [100 + n for n in range(101)] + [200 - n for n in range(1, 101)]
    plan = read_plan(
        json.dumps(
            json.loads(PLAN)
            | {"strategies": [{"name": "G", "family": "BUY_AND_HOLD", "weights": {"A": "1"}}]}
        )
    )
    (falling,) = evaluate(plan, {"A": daily("A", *closes)}).evaluations
    assert falling.is_fragile
    (rising,) = evaluate(plan, {"A": daily("A", *range(100, 300))}).evaluations
    assert not rising.is_fragile


# --- Plan et signaux ---------------------------------------------------------------------------


def changed(**changes: object) -> bytes:
    document = json.loads(PLAN)
    strategy = document["strategies"][1] | changes
    return json.dumps(document | {"strategies": [strategy]}).encode()


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"[]", "document"),
        (changed(extra=1), "extra"),
        (changed(family="INCONNUE"), "strategies.0"),
        (changed(name="<b>"), "name"),
        (changed(parameters={"short": 0.5, "long": 10}), "short"),
        (changed(parameters={"short": 50, "long": 20}), "short < long"),
        (changed(parameters={"short": list(range(1, 11)), "long": [20, 30, 40, 50, 60, 70]}), "50"),
        (changed(instruments=["S1", "S1"]), "deux fois"),
        (PLAN.replace(b'"capital": "10000"', b'"capital": 10000'), "capital"),
        (PLAN.replace(b'"validation": "0.25"', b'"validation": "0.5"'), "non vides"),
        (PLAN.replace(b'"name": "RSI"', b'"name": "Moyennes"'), "nom"),
        (PLAN.replace(b'"S1": "0.5"', b'"S1": "0.9"'), "100 %"),
        (PLAN.replace(b'"S1": "0.5"', b'"S1": "0"'), "positives"),
        (PLAN.replace(b'"top": 1', b'"top": [1, 2]'), "qu'une valeur"),
        (PLAN.replace(b'"short": 20, "long": 50', b'"short": [5, 20], "long": 50'), "un seul"),
    ],
)
def test_a_doubtful_plan_is_refused(content: bytes, message: str) -> None:
    with pytest.raises(StrategyError, match=message):
        read_plan(content)


def test_equal_shares_never_exceed_the_portfolio() -> None:
    for count in range(1, 31):
        plan = read_plan(changed(instruments=[f"S{n}" for n in range(count)]))
        assert Decimal("0.99") < sum(plan.strategies[0].weights.values()) <= 1


def test_signals_say_what_changed_recently() -> None:
    plan = read_plan(changed(instruments=["A"], parameters={"short": 1, "long": 3}))
    (strategy,) = plan.strategies
    parameters = {"short": 1, "long": 3}
    today = MONDAY + timedelta(days=8)

    def signal(*closes: object, now: date = today) -> Any:  # noqa: ANN401
        found = signals(strategy, parameters, {"A": daily("A", *closes)}, MONDAY, now)
        assert found is not None
        return found[0]

    fresh = signal(5, 4, 3, 3, 3, 3, 3, 4)
    assert (fresh.is_held, fresh.is_new, fresh.since) == (True, True, MONDAY + timedelta(days=7))
    old = signal(10, 10, 10, 11, 12, 13, 14, 15, 16)
    assert (old.is_held, old.is_new, old.since) == (True, False, MONDAY + timedelta(days=3))
    first = signal(3, 2, 1)
    assert (first.is_held, first.is_new) == (None, False)  # cours trop ancien : aucun avis
    assert first.state is DataState.STALE
    always = signal(10, 11, 12, now=MONDAY + timedelta(days=3))
    assert (always.is_held, always.is_new) == (True, False)
    (gone,) = signals(strategy, parameters, {}, MONDAY, today) or ()
    assert (gone.is_held, gone.state) == (None, DataState.MISSING)
    held = read_plan(PLAN).strategies[0]
    assert signals(held, {}, {}, MONDAY, today) is None


def test_averages_match_the_shared_indicator() -> None:
    closes = market(walk(4, 60)).closes("S4")
    wanted = (sma(closes, 5) or 0) > (sma(closes, 20) or 0)
    assert MovingAverages(5, 20).states(market(walk(4, 60)), 0)["S4"][-1] is wanted


def test_the_example_waits_for_the_user_choices() -> None:
    content = (Path(__file__).parents[2] / "deploy/strategies.example.json").read_text("utf-8")
    with pytest.raises(StrategyError, match="capital"):
        read_plan(content)
    filled = content.replace('"fractional": null', '"fractional": true').replace("null", '"0.4"')
    assert len(read_plan(filled).strategies[1].variants) == 2
