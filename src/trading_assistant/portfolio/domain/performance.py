"""Performance passée du portefeuille. Elle ne garantit rien pour l'avenir.

Deux périmètres :
- TOTAL : espèces comprises. Apports et retraits sont neutralisés, paiements par carte compris.
- INVESTED : titres seuls. Les achats sont des apports, les ventes et dividendes des retraits.

Deux mesures : pondérée par le temps, comparable à un indice ; pondérée par les flux, qui reflète
aussi le moment des versements. Un apport compte dès le matin, un retrait jusqu'au soir.
"""

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from trading_assistant.portfolio.domain.ledger import Qualification, rebuild
from trading_assistant.portfolio.domain.market import PriceHistory, market_value
from trading_assistant.portfolio.domain.movement import (
    ZERO_QUANTITY,
    Category,
    Movement,
    Treatment,
)
from trading_assistant.shared.money import Money, Quantity

_ZERO = Money.of(0, "EUR")
_ONE_DAY = timedelta(days=1)
_YEAR = 365
_RATIO_STEP = Decimal("0.000001")
_RATE_LOW, _RATE_HIGH = -0.9999, 1000.0
_BISECTIONS = 200


class Scope(StrEnum):
    TOTAL = "TOTAL"
    INVESTED = "INVESTED"


@dataclass(frozen=True, slots=True)
class Performance:
    scope: Scope
    start: date  # la mesure part de la clôture de ce jour
    end: date
    start_value: Money
    end_value: Money
    net_flows: Money
    gain: Money
    time_weighted: Decimal  # 0,10 pour +10 %
    max_drawdown: Decimal  # négatif ou nul
    drawdown: Decimal  # baisse encore en cours à la fin, négative ou nulle
    annualised: float | None  # seulement à partir d'un an
    money_weighted: float | None  # taux annuel, seulement à partir d'un an
    # Indice de la mesure pondérée par le temps, à 1 le jour de départ.
    curve: tuple[tuple[date, Decimal], ...] = field(repr=False)

    def since(self, day: date) -> tuple[tuple[date, Decimal], ...]:
        """Même indice, ramené à 1 au premier jour mesuré à partir de `day`."""
        kept = [point for point in self.curve if point[0] >= day]
        if not kept or kept[0][1] <= 0:
            return ()
        return tuple((when, (level / kept[0][1]).quantize(_RATIO_STEP)) for when, level in kept)


@dataclass(frozen=True, slots=True)
class Unavailable:
    """La mesure n'est pas calculable : mieux vaut le dire que l'estimer."""

    scope: Scope
    reasons: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DayValue:
    day: date
    value: Money | None  # inconnue si un cours manque
    contributed: Money | None  # apports moins retraits depuis le début


@dataclass(slots=True)
class _Day:
    day: date
    value: Money | None = None  # inconnue si un cours manque
    is_flow_known: bool = True  # faux si des titres transférés n'ont pas de cours
    inflow: Money = _ZERO
    outflow: Money = _ZERO
    missing: set[str] = field(default_factory=set)

    def add_flow(self, amount: Money) -> None:
        """Positif : apport. Négatif : retrait."""
        if amount > _ZERO:
            self.inflow += amount
        else:
            self.outflow -= amount

    def net(self) -> None:
        difference = self.inflow - self.outflow
        self.inflow, self.outflow = _ZERO, _ZERO
        self.add_flow(difference)


def measure(  # noqa: PLR0913
    movements: Sequence[Movement],
    qualifications: Sequence[Qualification],
    histories: Mapping[str, PriceHistory],
    scope: Scope,
    *,
    end: date,
    start: date | None = None,
) -> Performance | Unavailable:
    """Sans `start`, part du premier jour à partir duquel tous les cours sont connus."""
    movements = [m for m in movements if m.occurred_at.date() <= end]
    reasons = _obstacles(movements, qualifications)
    if reasons:
        return Unavailable(scope, reasons)
    days = _daily(movements, qualifications, histories, scope, end)
    return _summarise(scope, days, start)


def daily_values(
    movements: Sequence[Movement],
    qualifications: Sequence[Qualification],
    histories: Mapping[str, PriceHistory],
    *,
    end: date,
) -> tuple[DayValue, ...] | Unavailable:
    """Valeur de chaque jour, espèces comprises, face à ce qui a été versé."""
    movements = [m for m in movements if m.occurred_at.date() <= end]
    reasons = _obstacles(movements, qualifications)
    if reasons:
        return Unavailable(Scope.TOTAL, reasons)
    contributed: Money | None = _ZERO
    found = []
    for day in _daily(movements, qualifications, histories, Scope.TOTAL, end)[1:]:
        if contributed is not None and day.is_flow_known:
            contributed += day.inflow - day.outflow
        else:
            contributed = None
        found.append(DayValue(day.day, day.value, contributed))
    return tuple(found)


def _obstacles(
    movements: Sequence[Movement], qualifications: Sequence[Qualification]
) -> tuple[str, ...]:
    reasons = []
    if not movements:
        reasons.append("aucun mouvement")
    if any(movement.amount.currency != "EUR" for movement in movements):
        reasons.append("mouvements dans une autre devise que l'euro")
    if rebuild(movements, qualifications).issues:
        reasons.append("points à qualifier ouverts")
    return tuple(reasons)


def _summarise(scope: Scope, days: Sequence[_Day], start: date | None) -> Performance | Unavailable:
    # `days[0]` est la veille du premier mouvement : tout y vaut zéro.
    unknown = [position for position, day in enumerate(days) if day.value is None]
    if start is None:
        first = unknown[-1] + 1 if unknown else 0
    else:
        first = max(0, (start - days[0].day).days)
    if first >= len(days) - 1:
        symbols = days[-1].missing
        reason = "cours manquants : " + ", ".join(sorted(symbols)) if symbols else "période vide"
        return Unavailable(scope, (reason,))
    kept = days[first:]
    symbols = {symbol for day in kept for symbol in day.missing}
    if symbols:
        return Unavailable(scope, ("cours manquants : " + ", ".join(sorted(symbols)),))

    index = peak = Decimal(1)
    drawdown = Decimal(0)
    previous = _known(kept[0])
    curve = [(kept[0].day, index)]
    for day in kept[1:]:
        value = _known(day)
        base, result = previous + day.inflow, value + day.outflow
        if base > _ZERO:
            index *= result.amount / base.amount
        elif base != _ZERO or result != _ZERO:
            return Unavailable(scope, (f"valeur de départ nulle ou négative le {day.day}",))
        peak = max(peak, index)
        drawdown = min(drawdown, index / peak - 1)
        previous = value
        curve.append((day.day, index.quantize(_RATIO_STEP)))

    start_value, end_value = _known(kept[0]), _known(kept[-1])
    flows = sum((day.inflow - day.outflow for day in kept[1:]), _ZERO)
    length = (kept[-1].day - kept[0].day).days
    long_enough = length >= _YEAR
    return Performance(
        scope=scope,
        start=kept[0].day,
        end=kept[-1].day,
        start_value=start_value,
        end_value=end_value,
        net_flows=flows,
        gain=end_value - start_value - flows,
        time_weighted=(index - 1).quantize(_RATIO_STEP),
        max_drawdown=drawdown.quantize(_RATIO_STEP),
        drawdown=(index / peak - 1).quantize(_RATIO_STEP),
        annualised=float(index) ** (_YEAR / length) - 1 if long_enough else None,
        money_weighted=_annual_rate(kept) if long_enough else None,
        curve=tuple(curve),
    )


def _known(day: _Day) -> Money:
    assert day.value is not None  # noqa: S101  # garanti par l'absence de cours manquant
    return day.value


def _annual_rate(days: Sequence[_Day]) -> float | None:
    """Taux annuel qui annule la valeur actuelle des flux, trouvé par dichotomie."""
    first, last = days[0].day, days[-1].day
    flows = [(0.0, -float(_known(days[0]).amount))]
    flows += [
        ((day.day - first).days / _YEAR, float((day.outflow - day.inflow).amount))
        for day in days[1:]
        if day.inflow != day.outflow
    ]
    flows.append(((last - first).days / _YEAR, float(_known(days[-1]).amount)))

    def present_value(rate: float) -> float:
        return sum(float(amount / (1 + rate) ** years) for years, amount in flows)

    low, high = _RATE_LOW, _RATE_HIGH
    if present_value(low) <= 0 or present_value(high) >= 0:
        return None
    for _ in range(_BISECTIONS):
        middle = (low + high) / 2
        if present_value(middle) > 0:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _daily(
    movements: Sequence[Movement],
    qualifications: Sequence[Qualification],
    histories: Mapping[str, PriceHistory],
    scope: Scope,
    end: date,
) -> list[_Day]:
    costs = {answer.reference: answer.cost for answer in qualifications}
    by_day: dict[date, list[Movement]] = defaultdict(list)
    for movement in movements:
        by_day[movement.occurred_at.date()].append(movement)
    quantities: dict[str, Quantity] = {}
    cash = _ZERO
    current = min(by_day)
    days = [_Day(current - _ONE_DAY, _ZERO)]
    while current <= end:
        day = _Day(current)
        price = _pricer(histories, day)
        for movement in by_day.get(current, ()):
            cash += movement.cash_effect
            if movement.instrument is not None:
                symbol = movement.instrument.symbol
                quantities[symbol] = quantities.get(symbol, ZERO_QUANTITY) + movement.quantity
            day.add_flow(_flow(movement, costs, scope, price))
        day.is_flow_known = not day.missing
        if scope is Scope.TOTAL:
            # Un virement entre deux comptes de l'utilisateur ne doit pas compter.
            day.net()
        value = cash if scope is Scope.TOTAL else _ZERO
        for symbol, quantity in quantities.items():
            value += price(symbol, quantity)
        day.value = None if day.missing else value
        days.append(day)
        current += _ONE_DAY
    return days


type _Pricer = Callable[[str, Quantity], Money]


def _pricer(histories: Mapping[str, PriceHistory], day: _Day) -> _Pricer:
    def price(symbol: str, quantity: Quantity) -> Money:
        if quantity == ZERO_QUANTITY:
            return _ZERO
        history = histories.get(symbol)
        close = history.close_on(day.day) if history else None
        if close is None:
            day.missing.add(symbol)
            return _ZERO
        return market_value(quantity, close)

    return price


def _flow(
    movement: Movement, costs: Mapping[str, Money | None], scope: Scope, price: _Pricer
) -> Money:
    """Apport (positif) ou retrait (négatif) dû à ce mouvement."""
    if movement.category is Category.DELIVERY and movement.instrument is not None:
        if movement.treatment is Treatment.MIGRATION:
            return _ZERO
        cost = movement.declared_cost or costs.get(movement.reference)
        entering = movement.quantity.value > 0
        # Titres reçus sans rien payer (récompense) : un gain. Titres transférés : un apport.
        if entering and (cost is None or cost == _ZERO):
            return _ZERO
        return price(movement.instrument.symbol, movement.quantity)
    if scope is Scope.TOTAL:
        return movement.cash_effect if movement.is_external_cash else _ZERO
    belongs = movement.instrument is not None and not movement.is_external_cash
    return -movement.cash_effect if belongs else _ZERO
