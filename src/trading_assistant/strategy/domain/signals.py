"""Ce que chaque stratégie essayée détiendrait aujourd'hui. Un constat, jamais un ordre."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from trading_assistant.market_data.domain.prices import PriceSeries
from trading_assistant.shared.data_state import DataState
from trading_assistant.strategy.domain.market import Market
from trading_assistant.strategy.domain.plan import Strategy
from trading_assistant.strategy.domain.rules import Combined, Momentum, MovingAverages, Rsi

NEW_SESSIONS = 5  # séances pendant lesquelles un changement d'avis est dit récent


@dataclass(frozen=True, slots=True)
class Signal:
    symbol: str
    is_held: bool | None  # `None` : historique trop court ou cours trop ancien
    since: date | None
    is_new: bool
    last_day: date | None
    state: DataState


def signals(
    strategy: Strategy,
    parameters: Mapping[str, object],
    series: Mapping[str, PriceSeries],
    first_day: date,
    today: date,
) -> Sequence[Signal] | None:
    """Avec le réglage retenu par l'essai. `None` si la stratégie n'émet pas de signal."""
    rule = next(v.rule for v in strategy.variants if dict(v.parameters) == dict(parameters))
    if not isinstance(rule, MovingAverages | Rsi | Momentum | Combined):
        return None
    symbols = sorted(strategy.weights)
    last = [series[s].last_day if s in series else None for s in symbols]
    if any(day is None or day < first_day for day in last):
        # Cotation changée depuis l'essai : sans tous les cours, aucun avis.
        return [
            Signal(s, None, None, False, day, DataState.MISSING)
            for s, day in zip(symbols, last, strict=True)
        ]
    market = Market.of(series, symbols)
    start = next(i for i, day in enumerate(market.days) if day >= first_day)
    found = []
    for symbol, values in rule.states(market, start).items():
        item = market.series[symbol]
        state = item.state(today)
        current = values[-1] if state is DataState.FRESH else None
        first = len(values) - 1
        while first > start and values[first - 1] == current:
            first -= 1
        changed = first > start and values[first - 1] is not None
        sessions = sum(bar.day > market.days[first] for bar in item.bars)
        found.append(
            Signal(
                symbol,
                current,
                None if current is None else market.days[first],
                current is not None and changed and sessions < NEW_SESSIONS,
                item.bars[-1].day,
                state,
            )
        )
    return found
