"""Essai d'un plan sur trois périodes successives.

L'entraînement choisit le réglage de chaque stratégie ; la validation dit s'il tient ; l'essai final
n'a servi à aucun choix. Toutes les stratégies sont comparées aux mêmes dates.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise

from trading_assistant.market_data.domain.prices import PriceSeries
from trading_assistant.shared.canonical import JsonValue
from trading_assistant.shared.errors import StrategyError
from trading_assistant.shared.money import plain
from trading_assistant.strategy.domain.engine import Replay, replay
from trading_assistant.strategy.domain.market import Market
from trading_assistant.strategy.domain.metrics import MIN_RETURNS, Metrics, measure
from trading_assistant.strategy.domain.plan import Plan, Strategy, Variant

PERIODS = ("TRAIN", "VALIDATION", "TEST")
_STEP = Decimal("0.000001")
_JUMP = 0.5  # variation d'un jour qui ressemble plus à une erreur qu'à un mouvement

type Bounds = tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class Result:
    metrics: Metrics
    replay: Replay


@dataclass(frozen=True, slots=True)
class Evaluation:
    strategy: Strategy
    chosen: Variant
    trials: tuple[Metrics, ...]  # de chaque réglage, sur l'entraînement seulement
    results: Mapping[str, Result]  # du réglage choisi, par période

    @property
    def is_fragile(self) -> bool:
        """Gagne à l'entraînement et perd ensuite : signe de surapprentissage ou de chance."""
        train, *later = (self.results[period].metrics.total_return for period in PERIODS)
        return train > 0 and any(value <= 0 for value in later)


@dataclass(frozen=True, slots=True)
class Report:
    bounds: tuple[date, ...]
    evaluations: tuple[Evaluation, ...]
    doubtful: tuple[str, ...]  # instruments dont un cours varie de plus de moitié en un jour


def _bounds(plan: Plan, market: Market) -> Bounds:
    last = min(series.bars[-1].day for series in market.series.values())
    end = max(index for index, day in enumerate(market.days) if day <= last)
    start = 0
    slowest = ""
    for strategy in plan.strategies:
        needed = max(variant.rule.warm_up for variant in strategy.variants)
        for symbol in strategy.weights:
            known = market.known_bars(symbol)
            ready = next((i for i, count in enumerate(known) if count >= needed), len(known))
            if ready > start:
                start, slowest = ready, strategy.name
    length = end - start
    first = start + int(length * plan.split.train)
    second = first + int(length * plan.split.validation)
    shortest = min(first - start, second - first, end - second)
    if shortest < MIN_RETURNS:
        reason = f" « {slowest} » est la plus longue à démarrer." if slowest else ""
        raise StrategyError(
            f"historique trop court : chaque période demande {MIN_RETURNS} séances, la plus courte"
            f" en a {max(shortest, 0)}.{reason}"
        )
    return start, first, second, end


def _run(
    plan: Plan, market: Market, strategy: Strategy, variant: Variant, period: tuple[int, int]
) -> Result:
    start, end = period
    decisions = variant.rule.decisions(market, strategy.weights, start)
    found = replay(market, decisions, start, end, plan.assumptions)
    rate = float(plan.assumptions.risk_free_rate)
    return Result(measure(found, per_year=market.sessions_per_year, risk_free_rate=rate), found)


def evaluate(plan: Plan, series: Mapping[str, PriceSeries]) -> Report:
    whole = Market.of(series, plan.symbols)
    start, first, second, end = _bounds(plan, whole)
    periods = dict(zip(PERIODS, ((start, first), (first, second), (second, end)), strict=True))
    evaluations = []
    for strategy in plan.strategies:
        market = whole.only(sorted(strategy.weights))
        trials = [
            _run(plan, market, strategy, variant, periods["TRAIN"]) for variant in strategy.variants
        ]
        # À égalité, le premier réglage écrit l'emporte.
        best = max(range(len(trials)), key=lambda i: (_score(trials[i].metrics), -i))
        chosen = strategy.variants[best]
        results = {"TRAIN": trials[best]} | {
            name: _run(plan, market, strategy, chosen, periods[name]) for name in PERIODS[1:]
        }
        evaluations.append(
            Evaluation(strategy, chosen, tuple(trial.metrics for trial in trials), results)
        )
    days = tuple(whole.days[index] for index in (start, first, second, end))
    return Report(days, tuple(evaluations), _doubtful(whole))


def _score(metrics: Metrics) -> float:
    return float("-inf") if metrics.sharpe is None else metrics.sharpe


def _doubtful(market: Market) -> tuple[str, ...]:
    def jumps(symbol: str) -> bool:
        closes = market.closes(symbol)
        return any(abs(new / old - 1) > _JUMP for old, new in pairwise(closes))

    return tuple(symbol for symbol in market.series if jumps(symbol))


def _text(value: float | None) -> str | None:
    """Texte décimal : un nombre flottant n'a pas d'empreinte sûre."""
    return None if value is None else plain(Decimal(str(value)).quantize(_STEP) + 0)


def _metrics(found: Metrics) -> dict[str, JsonValue]:
    return {name: _text(getattr(found, name)) for name in Metrics.__slots__}


def _result(name: str, item: Result) -> dict[str, JsonValue]:
    run, capital = item.replay, item.replay.values[0].amount
    return {
        "name": name,
        "start": run.days[0].isoformat(),
        "end": run.days[-1].isoformat(),
        **_metrics(item.metrics),
        "order_count": run.order_count,
        "sale_count": len(run.gains),
        "fees": _text(float(run.fees.amount / capital)),
        "price_costs": _text(float(run.price_costs.amount / capital)),
        "dividends": _text(float(run.dividends.amount / capital)),
        "limited_orders": run.limited_orders,
        "orders_without_volume": run.orders_without_volume,
        "unknown_dividends": run.unknown_dividends,
    }


def as_json(report: Report) -> dict[str, JsonValue]:
    """Coûts et dividendes en part du capital de départ. La courbe ne montre que l'essai final."""
    return {
        "bounds": [day.isoformat() for day in report.bounds],
        "doubtful": list(report.doubtful),
        "strategies": [
            {
                "name": item.strategy.name,
                "family": item.strategy.family.value,
                "parameters": dict(item.chosen.parameters),
                "variant_count": len(item.trials),
                "trials": [
                    {"parameters": dict(variant.parameters), **_metrics(found)}
                    for variant, found in zip(item.strategy.variants, item.trials, strict=True)
                ],
                "is_fragile": item.is_fragile,
                "periods": [_result(name, item.results[name]) for name in PERIODS],
                "curve": [
                    [day.isoformat(), _text(float(value.amount / run.values[0].amount))]
                    for run in (item.results["TEST"].replay,)
                    for day, value in zip(run.days, run.values, strict=True)
                ],
            }
            for item in report.evaluations
        ],
    }
