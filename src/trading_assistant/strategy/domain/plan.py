"""Ce que l'utilisateur veut essayer : des stratégies, des hypothèses de coût et trois périodes."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from trading_assistant.shared.canonical import JsonValue
from trading_assistant.shared.errors import StrategyError
from trading_assistant.shared.money import Money
from trading_assistant.strategy.domain.rules import Rule

MAX_VARIANTS = 50


class Family(StrEnum):
    BUY_AND_HOLD = "BUY_AND_HOLD"
    MOVING_AVERAGES = "MOVING_AVERAGES"
    RSI = "RSI"
    MOMENTUM = "MOMENTUM"
    DCA = "DCA"
    REBALANCING = "REBALANCING"
    COMBINED = "COMBINED"


@dataclass(frozen=True, slots=True)
class Assumptions:
    """Choisies par l'utilisateur. Aucune valeur par défaut : elles changent tous les résultats."""

    capital: Money
    fee_per_order: Money
    spread: Decimal  # écart entre prix d'achat et de vente, en part du cours
    slippage: Decimal  # dérive défavorable du prix d'un ordre, en part du cours
    max_volume_share: Decimal  # part du volume de la séance qu'un ordre peut prendre
    fractional: bool  # fractions de titre admises
    risk_free_rate: Decimal  # taux annuel d'un placement sans risque, pour Sharpe et Sortino

    def __post_init__(self) -> None:
        if self.capital.amount <= 0 or self.fee_per_order.amount < 0:
            raise StrategyError("capital positif et frais non négatifs attendus")
        if not 0 <= self.spread < 1 or not 0 <= self.slippage < Decimal("0.5"):
            raise StrategyError("écart ou glissement hors limites")
        if not 0 < self.max_volume_share <= 1:
            raise StrategyError("part du volume hors limites")
        if not 0 <= self.risk_free_rate < 1:
            raise StrategyError("taux sans risque hors limites")

    @property
    def drift(self) -> Decimal:
        """Part du cours perdue à chaque ordre : un demi-écart, plus le glissement."""
        return self.spread / 2 + self.slippage


@dataclass(frozen=True, slots=True)
class Split:
    """Parts de la période. Le reste, toujours la fin, sert à l'essai final."""

    train: Decimal
    validation: Decimal

    def __post_init__(self) -> None:
        if self.train <= 0 or self.validation <= 0 or self.train + self.validation >= 1:
            raise StrategyError("entraînement, validation et essai final doivent être non vides")


@dataclass(frozen=True, slots=True)
class Variant:
    parameters: Mapping[str, JsonValue]
    rule: Rule


@dataclass(frozen=True, slots=True)
class Strategy:
    name: str
    family: Family
    weights: Mapping[str, Decimal]
    variants: tuple[Variant, ...]

    def __post_init__(self) -> None:
        if not self.weights or any(weight <= 0 for weight in self.weights.values()):
            raise StrategyError(f"{self.name} : parts positives attendues")
        if not 0 < len(self.variants) <= MAX_VARIANTS:
            raise StrategyError(f"{self.name} : entre 1 et {MAX_VARIANTS} réglages")
        if self.family is not Family.MOMENTUM and sum(self.weights.values()) > 1:
            raise StrategyError(f"{self.name} : les parts dépassent 100 %")


@dataclass(frozen=True, slots=True)
class Plan:
    assumptions: Assumptions
    split: Split
    strategies: tuple[Strategy, ...]
    document: Mapping[str, JsonValue]  # tel que l'utilisateur l'a écrit

    def __post_init__(self) -> None:
        repeated = [n for n, count in Counter(s.name for s in self.strategies).items() if count > 1]
        if not self.strategies or repeated:
            raise StrategyError("des stratégies, chacune avec un nom différent, sont attendues")

    @property
    def symbols(self) -> Sequence[str]:
        return sorted({symbol for item in self.strategies for symbol in item.weights})
