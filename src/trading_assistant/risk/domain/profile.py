"""Limites choisies par l'utilisateur. Ce module n'en propose aucune : `None` veut dire non réglé.

Les huit premières viennent du cahier des charges. Les deux dernières règlent des contrôles de
cohérence (R-10, R-11) et restent, elles aussi, à choisir par l'utilisateur.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from datetime import timedelta
from decimal import Decimal
from enum import StrEnum

from trading_assistant.risk.domain.operation import ZERO
from trading_assistant.shared.canonical import JsonValue
from trading_assistant.shared.errors import InvalidValueError
from trading_assistant.shared.money import Money, plain

# Classes d'actif couvertes par l'assistant.
ASSET_CLASSES = ("STOCK", "FUND", "CRYPTO")
_RATIO_SCALE = 4


class ProfileStatus(StrEnum):
    PLACEHOLDER = "PLACEHOLDER"  # valeurs d'essai : simulation seulement
    CONFIRMED = "CONFIRMED"


def _check_ratio(name: str, value: Decimal) -> None:
    exponent = value.as_tuple().exponent
    if not value.is_finite() or value < 0:
        raise InvalidValueError(f"{name} : part positive attendue, 0.25 pour 25 %")
    if isinstance(exponent, int) and exponent < -_RATIO_SCALE:
        raise InvalidValueError(f"{name} : au plus {_RATIO_SCALE} décimales")


@dataclass(frozen=True, slots=True)
class RiskLimits:
    max_operation_amount: Money | None = None
    max_instrument_weight: Decimal | None = None
    max_class_weights: Mapping[str, Decimal] = field(default_factory=dict)
    max_concentration: Decimal | None = None  # part des trois plus grandes lignes
    min_cash: Money | None = None
    max_drawdown: Decimal | None = None  # baisse depuis le plus haut qui suspend les achats
    max_volatility: Decimal | None = None  # annuelle, par instrument
    max_validity: timedelta | None = None
    max_price_deviation: Decimal | None = None
    max_portfolio_age: timedelta | None = None

    def __post_init__(self) -> None:
        for name in ("max_operation_amount", "min_cash"):
            money = getattr(self, name)
            if money is not None and money < ZERO:
                raise InvalidValueError(f"{name} : montant négatif")
        for name in ("max_validity", "max_portfolio_age"):
            length = getattr(self, name)
            if length is not None and length <= timedelta(0):
                raise InvalidValueError(f"{name} : durée positive attendue")
        weights = ("max_instrument_weight", "max_concentration", "max_drawdown")
        for name in (*weights, "max_volatility", "max_price_deviation"):
            ratio = getattr(self, name)
            if ratio is not None:
                _check_ratio(name, ratio)
                if name in weights and ratio > 1:
                    raise InvalidValueError(f"{name} : au plus 1, soit 100 %")
        for asset_class, weight in self.max_class_weights.items():
            if asset_class not in ASSET_CLASSES:
                raise InvalidValueError("max_class_weights : catégorie inconnue")
            _check_ratio("max_class_weights", weight)
            if weight > 1:
                raise InvalidValueError("max_class_weights : au plus 1, soit 100 %")

    @property
    def missing(self) -> tuple[str, ...]:
        """Paramètres non réglés."""
        names = [item.name for item in fields(self) if getattr(self, item.name) is None]
        names += [
            f"max_class_weights.{c}" for c in ASSET_CLASSES if c not in self.max_class_weights
        ]
        return tuple(names)

    def as_json(self) -> dict[str, JsonValue]:
        def text(value: Decimal | Money | None) -> str | None:
            if value is None:
                return None
            return plain(value.amount if isinstance(value, Money) else value)

        def minutes(value: timedelta | None) -> int | None:
            return None if value is None else int(value.total_seconds() // 60)

        return {
            "max_operation_amount": text(self.max_operation_amount),
            "max_instrument_weight": text(self.max_instrument_weight),
            "max_class_weights": {k: text(v) for k, v in self.max_class_weights.items()},
            "max_concentration": text(self.max_concentration),
            "min_cash": text(self.min_cash),
            "max_drawdown": text(self.max_drawdown),
            "max_volatility": text(self.max_volatility),
            "max_validity_minutes": minutes(self.max_validity),
            "max_price_deviation": text(self.max_price_deviation),
            "max_portfolio_age_minutes": minutes(self.max_portfolio_age),
        }


@dataclass(frozen=True, slots=True)
class RiskProfile:
    version: int
    status: ProfileStatus
    limits: RiskLimits
