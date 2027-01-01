"""Indicateurs techniques usuels. Ils décrivent le passé et ne prédisent rien.

Nombres flottants : ces résultats ne servent jamais à calculer un montant. Un historique trop court
rend `None`, jamais une valeur approchée.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from trading_assistant.market_data.domain.prices import PriceSeries

TRADING_DAYS_SECURITY = 252
TRADING_DAYS_CRYPTO = 365
RSI_PERIOD = 14
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
VOLATILITY_RETURNS = 30
RANGE_BARS = 60
VOLUME_BARS = 20


@dataclass(frozen=True, slots=True)
class Macd:
    line: float
    signal: float

    @property
    def histogram(self) -> float:
        return self.line - self.signal


@dataclass(frozen=True, slots=True)
class Indicators:
    bar_count: int
    close: float | None
    sma_20: float | None
    sma_50: float | None
    sma_200: float | None
    rsi_14: float | None
    macd: Macd | None
    annual_volatility: float | None
    support: float | None
    resistance: float | None
    average_volume: float | None


def sma(values: Sequence[float], period: int) -> float | None:
    return math.fsum(values[-period:]) / period if len(values) >= period else None


def ema(values: Sequence[float], period: int) -> list[float]:
    """Moyenne exponentielle amorcée par la moyenne simple des `period` premières valeurs."""
    if len(values) < period:
        return []
    weight = 2 / (period + 1)
    result = [math.fsum(values[:period]) / period]
    for value in values[period:]:
        result.append(result[-1] + weight * (value - result[-1]))
    return result


def rsi_series(closes: Sequence[float], period: int = RSI_PERIOD) -> list[float | None]:
    """RSI de chaque séance avec le lissage de Wilder, d'après les seules séances précédentes."""
    found: list[float | None] = [None] * min(period, len(closes))
    if len(closes) <= period:
        return found
    changes = [new - old for old, new in pairwise(closes)]
    gain = math.fsum(max(change, 0) for change in changes[:period]) / period
    loss = math.fsum(max(-change, 0) for change in changes[:period]) / period
    found.append(_strength(gain, loss))
    for change in changes[period:]:
        gain = (gain * (period - 1) + max(change, 0)) / period
        loss = (loss * (period - 1) + max(-change, 0)) / period
        found.append(_strength(gain, loss))
    return found


def _strength(gain: float, loss: float) -> float:
    return 50.0 if gain == loss == 0 else 100 * gain / (gain + loss)


def rsi(closes: Sequence[float], period: int = RSI_PERIOD) -> float | None:
    values = rsi_series(closes, period)
    return values[-1] if values else None


def macd(closes: Sequence[float]) -> Macd | None:
    slow = ema(closes, MACD_SLOW)
    fast = ema(closes, MACD_FAST)[MACD_SLOW - MACD_FAST :]
    signal = ema([f - s for f, s in zip(fast, slow, strict=True)], MACD_SIGNAL)
    return Macd(fast[-1] - slow[-1], signal[-1]) if signal else None


def annual_volatility(closes: Sequence[float], days_per_year: int) -> float | None:
    """Écart-type des rendements logarithmiques récents, ramené à l'année."""
    if len(closes) <= VOLATILITY_RETURNS:
        return None
    recent = closes[-VOLATILITY_RETURNS - 1 :]
    returns = [math.log(new / old) for old, new in pairwise(recent)]
    mean = math.fsum(returns) / len(returns)
    variance = math.fsum((value - mean) ** 2 for value in returns) / (len(returns) - 1)
    return math.sqrt(variance * days_per_year)


def compute(series: PriceSeries) -> Indicators:
    closes = series.adjusted_closes()
    volumes = [float(bar.volume) for bar in series.bars[-VOLUME_BARS:] if bar.volume is not None]
    window = closes[-RANGE_BARS:] if len(closes) >= RANGE_BARS else None
    days = TRADING_DAYS_CRYPTO if series.listing.is_crypto else TRADING_DAYS_SECURITY
    return Indicators(
        bar_count=len(closes),
        close=closes[-1] if closes else None,
        sma_20=sma(closes, 20),
        sma_50=sma(closes, 50),
        sma_200=sma(closes, 200),
        rsi_14=rsi(closes),
        macd=macd(closes),
        annual_volatility=annual_volatility(closes, days),
        support=min(window) if window else None,
        resistance=max(window) if window else None,
        average_volume=sma(volumes, VOLUME_BARS),
    )
