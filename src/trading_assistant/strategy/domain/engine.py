"""Rejoue des décisions passées, séance par séance, avec leurs coûts.

Une décision prise à la clôture s'exécute à la séance suivante de l'instrument, à l'ouverture si
elle est connue, sinon à la clôture, et toujours à un prix défavorable. Ni vente à découvert, ni
crédit. Les impôts ne sont pas comptés.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, ROUND_UP, Context, Decimal, localcontext

from trading_assistant.market_data.domain.prices import CURRENCY, PriceBar
from trading_assistant.shared.money import MONEY_SCALE, Money, Quantity
from trading_assistant.strategy.domain.market import Market
from trading_assistant.strategy.domain.plan import Assumptions
from trading_assistant.strategy.domain.rules import Decision

VERSION = "1"  # à augmenter dès qu'un même essai peut donner un autre résultat
_ZERO = Money.of(0, CURRENCY)
_CENT = Decimal(1).scaleb(-MONEY_SCALE)
_FRACTION = Decimal("0.000001")
_CONTEXT = Context(prec=50)


@dataclass(frozen=True, slots=True)
class Replay:
    days: tuple[date, ...]
    values: tuple[Money, ...]  # la première est le capital de départ
    gains: tuple[Money, ...]  # de chaque vente, tous frais comptés
    order_count: int
    fees: Money
    price_costs: Money  # écart et glissement
    dividends: Money
    limited_orders: int  # ordres réduits faute de volume
    orders_without_volume: int  # volume inconnu : limite non vérifiée
    unknown_dividends: int  # séances détenues sans information de dividende


@dataclass(slots=True)
class _Holding:
    quantity: Quantity = field(default_factory=lambda: Quantity.of(0))
    cost: Money = _ZERO
    price: Decimal = Decimal(0)  # dernier cours connu

    @property
    def value(self) -> Decimal:
        return self.quantity.value * self.price


@dataclass(slots=True)
class _Request:
    """Ordre en attente, jusqu'à ce que l'instrument cote avec assez de volume."""

    weight: Decimal | None  # part visée du portefeuille
    amount: Decimal = Decimal(0)  # ou somme à investir


def _up(number: Decimal) -> Money:
    return Money(number.quantize(_CENT, ROUND_UP), CURRENCY)


def _down(number: Decimal) -> Money:
    return Money(number.quantize(_CENT, ROUND_DOWN), CURRENCY)


class _Account:
    def __init__(self, symbols: list[str], assumptions: Assumptions) -> None:
        self.rules = assumptions
        self.cash = assumptions.capital
        self.holdings = {symbol: _Holding() for symbol in symbols}
        self.pending: dict[str, _Request] = {}
        self.gains: list[Money] = []
        self.order_count = self.limited = self.without_volume = self.unknown_dividends = 0
        self.fees = self.price_costs = self.dividends = _ZERO

    @property
    def value(self) -> Money:
        return Money.rounded(
            self.cash.amount + sum(item.value for item in self.holdings.values()),
            CURRENCY,
            MONEY_SCALE,
        )

    def receive(self, decision: Decision) -> None:
        for symbol, weight in decision.weights.items():
            if decision.instalment is None:
                self.pending[symbol] = _Request(weight)
            else:
                request = self.pending.setdefault(symbol, _Request(None))
                request.amount += self.rules.capital.amount * decision.instalment * weight

    def open_session(self, bars: Mapping[str, PriceBar]) -> None:
        """Divisions et dividendes reviennent à qui détenait le titre la veille."""
        for symbol, bar in bars.items():
            held = self.holdings[symbol]
            held.quantity = Quantity(
                (held.quantity.value * bar.split).quantize(Decimal(1).scaleb(-18), ROUND_DOWN)
            )
            held.price = bar.open or bar.close
            if held.quantity.value and bar.dividend is None:
                self.unknown_dividends += 1
            paid = _down(held.quantity.value * (bar.dividend or Decimal(0)))
            self.cash += paid
            self.dividends += paid

    def trade(self, bars: Mapping[str, PriceBar]) -> None:
        total = self.value.amount
        due = [symbol for symbol in self.pending if symbol in bars]
        wanted = {}
        for symbol in due:
            request, held = self.pending[symbol], self.holdings[symbol]
            amount = request.amount
            if request.weight is not None:
                amount = request.weight * total - held.value
            wanted[symbol] = amount / held.price
            if request.weight == 0:
                wanted[symbol] = -held.quantity.value  # tout vendre, sans reste d'arrondi
        for symbol in due:
            if wanted[symbol] < 0:
                self._sell(symbol, -wanted[symbol], bars[symbol])
        buys = [symbol for symbol in due if wanted[symbol] > 0]
        # Argent insuffisant : tous les achats sont réduits dans la même proportion.
        needed = sum(wanted[s] * self._buy_price(s) for s in buys)
        available = self.cash.amount - self.rules.fee_per_order.amount * len(buys)
        ratio = min(Decimal(1), max(available, Decimal(0)) / needed) if needed else Decimal(0)
        for symbol in buys:
            self._buy(symbol, wanted[symbol] * ratio, bars[symbol])
        for symbol in due:
            if wanted[symbol] == 0:
                del self.pending[symbol]

    def _buy_price(self, symbol: str) -> Decimal:
        return self.holdings[symbol].price * (1 + self.rules.drift)

    def _permitted(self, symbol: str, wanted: Decimal, bar: PriceBar) -> Decimal:
        """Ce que le volume de la séance permet. Le reste attend la séance suivante."""
        size = wanted
        if bar.volume is not None:
            size = min(wanted, bar.volume * self.rules.max_volume_share)
        if size < wanted:
            self.limited += 1
        else:
            del self.pending[symbol]
        return size

    def _whole(self, size: Decimal) -> Quantity:
        step = _FRACTION if self.rules.fractional else Decimal(1)
        return Quantity(size.quantize(step, ROUND_DOWN))

    def _count(self, size: Quantity, price: Decimal, bar: PriceBar) -> None:
        self.order_count += 1
        self.without_volume += bar.volume is None
        self.fees += self.rules.fee_per_order
        self.price_costs += _up(size.value * price * self.rules.drift)

    def _sell(self, symbol: str, wanted: Decimal, bar: PriceBar) -> None:
        held = self.holdings[symbol]
        permitted = self._permitted(symbol, wanted, bar)
        # Une division a pu laisser une fraction : elle se vend avec le reste.
        size = held.quantity if permitted == held.quantity.value else self._whole(permitted)
        received = _down(size.value * held.price * (1 - self.rules.drift))
        received -= self.rules.fee_per_order
        if received.amount <= 0:  # une vente qui ne couvre pas ses frais n'est pas passée
            return
        cost = Money.rounded(
            held.cost.amount * size.value / held.quantity.value, CURRENCY, MONEY_SCALE
        )
        self.gains.append(received - cost)
        self.cash += received
        held.cost -= cost
        held.quantity -= size
        self._count(size, held.price, bar)

    def _buy(self, symbol: str, wanted: Decimal, bar: PriceBar) -> None:
        price, fee = self._buy_price(symbol), self.rules.fee_per_order
        affordable = (self.cash - fee).amount / price
        size = self._whole(self._permitted(symbol, min(wanted, affordable), bar))
        if size.value <= 0:
            return
        paid = _up(size.value * price) + fee
        held = self.holdings[symbol]
        self.cash -= paid
        held.cost += paid
        held.quantity += size
        request = self.pending.get(symbol)
        if request is not None and request.weight is None:
            request.amount -= size.value * held.price
        self._count(size, held.price, bar)

    def close_session(self, bars: Mapping[str, PriceBar]) -> None:
        for symbol, bar in bars.items():
            self.holdings[symbol].price = bar.close


def replay(
    market: Market,
    decisions: Mapping[int, Decision],
    start: int,
    end: int,
    assumptions: Assumptions,
) -> Replay:
    """Part du capital en espèces à la clôture de `start` et s'arrête à celle de `end`."""
    bars = market.bars_by_day()
    account = _Account(sorted(market.series), assumptions)
    values = [assumptions.capital]
    with localcontext(_CONTEXT):
        for index in range(start + 1, end + 1):
            today = {
                s: found[market.days[index]]
                for s, found in bars.items()
                if market.days[index] in found
            }
            if index - 1 in decisions:
                account.receive(decisions[index - 1])
            account.open_session(today)
            account.trade(today)
            account.close_session(today)
            values.append(account.value)
    return Replay(
        market.days[start : end + 1],
        tuple(values),
        tuple(account.gains),
        account.order_count,
        account.fees,
        account.price_costs,
        account.dividends,
        account.limited,
        account.without_volume,
        account.unknown_dividends,
    )
