"""INT-023 : notre moteur face à `bt`, outil indépendant, sur les cas que les deux savent traiter.

Les deux suivent la même règle ici : décision à la clôture, ordre au cours de clôture suivant. `bt`
ignore les divisions, le volume et les dividendes ; ceux-ci sont vérifiés à la main ailleurs.
"""

import warnings
from collections.abc import Mapping
from dataclasses import replace
from decimal import Decimal

import pandas as pd
import pytest

from tests.unit.test_strategy import FREE, market, walk
from trading_assistant.market_data.domain.prices import PriceSeries
from trading_assistant.shared.money import Money
from trading_assistant.strategy.domain.engine import replay
from trading_assistant.strategy.domain.metrics import measure
from trading_assistant.strategy.domain.rules import (
    BuyAndHold,
    Decision,
    Momentum,
    MovingAverages,
    Rebalancing,
    Rsi,
    Rule,
)

with warnings.catch_warnings():
    warnings.simplefilter("ignore")  # avertissements de bt et de ses dépendances, pas des nôtres
    import bt


def closing_only(series: PriceSeries) -> PriceSeries:
    return replace(series, bars=tuple(replace(bar, open=None, volume=None) for bar in series.bars))


SERIES = tuple(closing_only(walk(seed, 500)) for seed in (11, 12))
START = 60


def reference(decisions: Mapping[int, Decision], fee: float, drift: float) -> "bt.backtest.Result":
    """Le même enchaînement de parts visées, rejoué par `bt`."""
    days = pd.DatetimeIndex([bar.day for bar in SERIES[0].bars])
    prices = pd.DataFrame(
        {s.listing.symbol: [float(bar.close) for bar in s.bars] for s in SERIES}, index=days
    )
    rows, current = {}, {}
    for index, decision in decisions.items():
        current |= {symbol: float(weight) for symbol, weight in decision.weights.items()}
        if index + 1 < len(days):
            rows[days[index + 1]] = dict(current)
    weights = pd.DataFrame.from_dict(rows, orient="index", columns=list(prices)).fillna(0.0)
    strategy = bt.Strategy("s", [bt.algos.WeighTarget(weights), bt.algos.Rebalance()])
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return bt.run(
            bt.Backtest(
                strategy,
                prices.iloc[START:],
                initial_capital=10_000,
                commissions=lambda quantity, price: fee + abs(quantity) * price * drift,
                integer_positions=False,
                progress_bar=False,
            )
        )


CASES: tuple[tuple[Rule, tuple[str, ...]], ...] = (
    (BuyAndHold(), ("0.5", "0.3")),
    (BuyAndHold(), ("0.6", "0.4")),
    (Rebalancing(1), ("0.6", "0.3")),
    (Rebalancing(3), ("0.5", "0.4")),
    # Un seul instrument : `bt` rééquilibre tout à chaque signal, nous seulement ce qui change.
    (MovingAverages(10, 30), ("0.9",)),
    (Rsi(14, 35, 65), ("0.9",)),
    (Momentum(40, 1, 1), ("0.9",)),
)


@pytest.mark.parametrize(("fee", "drift"), [("0", "0"), ("1", "0.002")])
@pytest.mark.parametrize(("rule", "shares"), CASES)
def test_our_engine_agrees_with_bt(
    rule: Rule, shares: tuple[str, ...], fee: str, drift: str
) -> None:
    found = market(*SERIES[: len(shares)])
    weights = {symbol: Decimal(share) for symbol, share in zip(found.series, shares, strict=True)}
    decisions = rule.decisions(found, weights, START)
    assert decisions
    rules = replace(
        FREE,
        capital=Money.of("10000", "EUR"),
        fee_per_order=Money.of(fee, "EUR"),
        slippage=Decimal(drift),
    )
    ours = replay(found, decisions, START, len(found.days) - 1, rules)
    theirs = reference(decisions, float(fee), float(drift))
    curve = list(theirs.prices["s"] / 100 * 10_000)
    # `bt` ne commence qu'à la veille du premier ordre ; avant, rien ne doit avoir bougé.
    wait = len(ours.values) - len(curve)
    assert set(ours.values[:wait]) <= {rules.capital}
    ours = replace(ours, days=ours.days[wait:], values=ours.values[wait:])
    values = [float(value.amount) for value in ours.values]
    # Avec des frais, `bt` les retient sur la part visée ; nous, sur les espèces restantes.
    assert values == pytest.approx(curve, rel=1e-6 if fee == "0" else 2e-3)
    if (fee, drift) != ("0", "0"):
        return
    metrics = measure(ours, per_year=252, risk_free_rate=0)
    stats = theirs.stats["s"]
    assert metrics.total_return == pytest.approx(stats["total_return"], abs=1e-4)
    assert metrics.max_drawdown == pytest.approx(stats["max_drawdown"], abs=1e-4)
    assert metrics.volatility == pytest.approx(stats["daily_vol"], rel=5e-3)
    assert metrics.sharpe == pytest.approx(stats["daily_sharpe"], rel=5e-3, abs=5e-3)
