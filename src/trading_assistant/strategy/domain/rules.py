"""Les familles de stratégies. Chacune est isolée et ne décide que d'après les séances terminées.

Une règle « de signal » dit, jour par jour, quels instruments détenir. Une règle « de répartition »
dit quand acheter ou rééquilibrer, sans juger le marché.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from trading_assistant.market_data.domain.indicators import rsi_series, sma
from trading_assistant.shared.errors import StrategyError
from trading_assistant.strategy.domain.market import Market

_RSI_MAX = 100

type State = bool | None  # `None` : historique trop court pour se prononcer
type States = Mapping[str, Sequence[State]]


@dataclass(frozen=True, slots=True)
class Decision:
    """Prise à la clôture, exécutée à la séance suivante. Un instrument absent n'est pas touché."""

    weights: Mapping[str, Decimal]  # part visée du portefeuille
    instalment: Decimal | None = None  # ou part du capital de départ à investir en plus


class Rule(Protocol):
    @property
    def warm_up(self) -> int:
        """Séances nécessaires avant la première décision."""
        ...

    def decisions(
        self, market: Market, weights: Mapping[str, Decimal], start: int
    ) -> Mapping[int, Decision]: ...


class SignalRule(Rule, Protocol):
    def states(self, market: Market, start: int) -> States: ...


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise StrategyError(message)


def _signal_decisions(
    states: States, weights: Mapping[str, Decimal], start: int
) -> dict[int, Decision]:
    """Un ordre seulement quand l'avis change : garder sa position ne coûte rien."""
    found: dict[int, dict[str, Decimal]] = {}
    for symbol, values in states.items():
        held = False
        for index in range(start, len(values)):
            wanted = values[index] is True
            if wanted != held:
                found.setdefault(index, {})[symbol] = weights[symbol] if wanted else Decimal(0)
                held = wanted
    return {index: Decision(found[index]) for index in sorted(found)}


def _per_instrument(
    market: Market, judge: Callable[[Sequence[float]], Sequence[State]]
) -> dict[str, list[State]]:
    """Avis calculé sur les séances de l'instrument, puis reporté sur le calendrier commun."""
    found = {}
    for symbol in market.series:
        values = judge(market.closes(symbol))
        found[symbol] = [values[n - 1] if n else None for n in market.known_bars(symbol)]
    return found


@dataclass(frozen=True, slots=True)
class BuyAndHold:
    """Acheter une fois, puis garder."""

    @property
    def warm_up(self) -> int:
        return 1

    def decisions(
        self, market: Market, weights: Mapping[str, Decimal], start: int
    ) -> Mapping[int, Decision]:
        return {start: Decision(weights)}


@dataclass(frozen=True, slots=True)
class Rebalancing:
    """Revenir à la répartition de départ tous les `every_months` mois."""

    every_months: int

    def __post_init__(self) -> None:
        _require(self.every_months > 0, "every_months doit être positif")

    @property
    def warm_up(self) -> int:
        return 1

    def decisions(
        self, market: Market, weights: Mapping[str, Decimal], start: int
    ) -> Mapping[int, Decision]:
        return dict.fromkeys(market.schedule(start, self.every_months), Decision(weights))


@dataclass(frozen=True, slots=True)
class DollarCostAveraging:
    """Investir le capital de départ en parts égales, à dates fixes (DCA)."""

    instalments: int
    every_months: int

    def __post_init__(self) -> None:
        _require(self.instalments > 0, "instalments doit être positif")
        _require(self.every_months > 0, "every_months doit être positif")

    @property
    def warm_up(self) -> int:
        return 1

    def decisions(
        self, market: Market, weights: Mapping[str, Decimal], start: int
    ) -> Mapping[int, Decision]:
        days = market.schedule(start, self.every_months)[: self.instalments]
        return dict.fromkeys(days, Decision(weights, 1 / Decimal(self.instalments)))


@dataclass(frozen=True, slots=True)
class MovingAverages:
    """Détenir tant que la moyenne courte dépasse la moyenne longue."""

    short: int
    long: int

    def __post_init__(self) -> None:
        _require(0 < self.short < self.long, "il faut 0 < short < long")

    @property
    def warm_up(self) -> int:
        return self.long

    def _judge(self, closes: Sequence[float]) -> list[State]:
        found: list[State] = []
        for end in range(1, len(closes) + 1):
            window = closes[max(0, end - self.long) : end]
            short, long = sma(window, self.short), sma(window, self.long)
            found.append(None if short is None or long is None else short > long)
        return found

    def states(self, market: Market, start: int) -> States:
        return _per_instrument(market, self._judge)

    def decisions(
        self, market: Market, weights: Mapping[str, Decimal], start: int
    ) -> Mapping[int, Decision]:
        return _signal_decisions(self.states(market, start), weights, start)


@dataclass(frozen=True, slots=True)
class Rsi:
    """Acheter quand le RSI passe sous `low`, vendre quand il dépasse `high`."""

    period: int
    low: int
    high: int

    def __post_init__(self) -> None:
        _require(self.period > 1, "period doit dépasser 1")
        _require(0 < self.low < self.high < _RSI_MAX, "il faut 0 < low < high < 100")

    @property
    def warm_up(self) -> int:
        return self.period + 1

    def _judge(self, closes: Sequence[float]) -> list[State]:
        found: list[State] = []
        held = False
        for value in rsi_series(closes, self.period):
            if value is None:
                found.append(None)
                continue
            held = value < self.low or (held and value <= self.high)
            found.append(held)
        return found

    def states(self, market: Market, start: int) -> States:
        return _per_instrument(market, self._judge)

    def decisions(
        self, market: Market, weights: Mapping[str, Decimal], start: int
    ) -> Mapping[int, Decision]:
        return _signal_decisions(self.states(market, start), weights, start)


@dataclass(frozen=True, slots=True)
class Momentum:
    """Détenir les `top` meilleures progressions, si elles sont positives, revues à dates fixes."""

    lookback: int
    top: int
    every_months: int

    def __post_init__(self) -> None:
        _require(self.lookback > 0, "lookback doit être positif")
        _require(self.top > 0, "top doit être positif")
        _require(self.every_months > 0, "every_months doit être positif")

    @property
    def warm_up(self) -> int:
        return self.lookback + 1

    def _growth(self, closes: Sequence[float], bars: int) -> float | None:
        return closes[bars - 1] / closes[bars - 1 - self.lookback] if bars > self.lookback else None

    def states(self, market: Market, start: int) -> States:
        closes = {symbol: market.closes(symbol) for symbol in market.series}
        bars = {symbol: market.known_bars(symbol) for symbol in market.series}
        reviews = set(market.schedule(start, self.every_months))
        found: dict[str, list[State]] = {symbol: [None] * start for symbol in market.series}
        current: dict[str, State] = {}
        for index in range(start, len(market.days)):
            if index in reviews:
                growth = {s: self._growth(closes[s], bars[s][index]) for s in market.series}
                rising = {
                    s: value for s, value in growth.items() if value is not None and value > 1
                }
                # À égalité, l'ordre alphabétique : le résultat ne dépend pas du fichier.
                best = sorted(rising, key=lambda s: (-rising[s], s))[: self.top]
                current = {s: None if growth[s] is None else s in best for s in market.series}
            for symbol in market.series:
                found[symbol].append(current[symbol])
        return found

    def decisions(
        self, market: Market, weights: Mapping[str, Decimal], start: int
    ) -> Mapping[int, Decision]:
        return _signal_decisions(self.states(market, start), weights, start)


@dataclass(frozen=True, slots=True)
class Combined:
    """Détenir quand au moins `min_votes` des règles réunies sont d'accord."""

    members: tuple[SignalRule, ...]
    min_votes: int

    def __post_init__(self) -> None:
        _require(len(self.members) > 1, "il faut au moins deux règles à combiner")
        _require(0 < self.min_votes <= len(self.members), "min_votes hors limites")

    @property
    def warm_up(self) -> int:
        return max(member.warm_up for member in self.members)

    def states(self, market: Market, start: int) -> States:
        votes = [member.states(market, start) for member in self.members]
        return {
            symbol: [
                None if None in opinions else sum(map(bool, opinions)) >= self.min_votes
                for opinions in zip(*(vote[symbol] for vote in votes), strict=True)
            ]
            for symbol in market.series
        }

    def decisions(
        self, market: Market, weights: Mapping[str, Decimal], start: int
    ) -> Mapping[int, Decision]:
        return _signal_decisions(self.states(market, start), weights, start)
