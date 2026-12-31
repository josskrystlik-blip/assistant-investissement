"""Moteur de risque : une fonction pure, sans IA. Ce qui n'est pas vérifiable est refusé.

Aucun avis d'agent n'entre ici : `evaluate` ne reçoit que l'opération, les limites et des faits.
"""

from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_UP, Decimal
from enum import StrEnum

from trading_assistant.risk.domain.operation import ZERO, Mode, Operation, Side
from trading_assistant.risk.domain.profile import (
    ASSET_CLASSES,
    ProfileStatus,
    RiskLimits,
    RiskProfile,
)
from trading_assistant.shared.canonical import JsonValue
from trading_assistant.shared.clock import iso_utc
from trading_assistant.shared.data_state import DataState
from trading_assistant.shared.money import Money, Quantity

LARGEST_LINES = 3  # définition de la concentration, pas une limite
_DISPLAY = Decimal("0.0001")


class Outcome(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


@dataclass(frozen=True, slots=True)
class RuleResult:
    rule: str
    outcome: Outcome
    detail: str
    measured: str | None = None
    limit: str | None = None

    def as_json(self) -> dict[str, JsonValue]:
        return {
            "rule": self.rule,
            "outcome": self.outcome.value,
            "detail": self.detail,
            "measured": self.measured,
            "limit": self.limit,
        }


@dataclass(frozen=True, slots=True)
class Verdict:
    results: tuple[RuleResult, ...]

    @property
    def accepted(self) -> bool:
        return all(result.outcome is not Outcome.FAILED for result in self.results)

    @property
    def failures(self) -> tuple[RuleResult, ...]:
        return tuple(result for result in self.results if result.outcome is Outcome.FAILED)


@dataclass(frozen=True, slots=True)
class Holding:
    asset_class: str
    value: Money


@dataclass(frozen=True, slots=True)
class Facts:
    """État du portefeuille et du marché au moment du contrôle. `None` veut dire inconnu."""

    now: datetime
    has_listing: bool
    price: Decimal | None
    price_state: DataState
    volatility: Decimal | None
    drawdown: Decimal | None  # baisse actuelle depuis le plus haut : 0,10 pour -10 %
    held: Quantity  # sur le compte visé
    account_cash: Money
    total_cash: Money
    holdings: Mapping[str, Holding]  # par symbole, tous comptes confondus
    total: Money
    unpriced: tuple[str, ...]
    doubtful: tuple[str, ...]  # positions dont le cours n'est pas FRESH
    blockers: tuple[str, ...]
    last_import_at: datetime | None
    pending: tuple[Operation, ...]  # déjà proposées, encore valables, dans le même mode


type _Check = Callable[[Operation, RiskLimits, Facts], tuple[bool, str, object, object]]


def evaluate(operation: Operation, profile: RiskProfile, facts: Facts) -> Verdict:
    results = [_confirmed_profile(operation, profile)]
    for rule, parameter, buys_only, check in _RULES:
        limit = _limit(profile.limits, parameter, operation)
        if parameter and limit is None:
            results.append(RuleResult(rule, Outcome.FAILED, "limite non réglée"))
        elif buys_only and operation.side is Side.SELL:
            results.append(RuleResult(rule, Outcome.NOT_APPLICABLE, "ne concerne que les achats"))
        else:
            passed, detail, measured, bound = check(operation, profile.limits, facts)
            outcome = Outcome.PASSED if passed else Outcome.FAILED
            results.append(RuleResult(rule, outcome, detail, _text(measured), _text(bound)))
    return Verdict(tuple(results))


def _limit(limits: RiskLimits, parameter: str | None, operation: Operation) -> object:
    if parameter == "max_class_weights":
        return limits.max_class_weights.get(operation.asset_class)
    return getattr(limits, parameter) if parameter else None


def _text(value: object) -> str | None:
    match value:
        case None:
            return None
        case Decimal():
            return format(value.quantize(_DISPLAY, ROUND_UP).normalize(), "f")
        case datetime():
            return iso_utc(value)
        case _:
            return str(value)


def _confirmed_profile(operation: Operation, profile: RiskProfile) -> RuleResult:
    passed = operation.mode is Mode.PAPER or profile.status is ProfileStatus.CONFIRMED
    return RuleResult(
        "R-00",
        Outcome.PASSED if passed else Outcome.FAILED,
        "profil de risque confirmé, exigé hors simulation",
        profile.status.value,
    )


def _committed(facts: Facts, account: str | None = None) -> Money:
    """Achats déjà proposés : ils comptent comme s'ils étaient passés."""
    amounts = (
        item.max_amount
        for item in facts.pending
        if item.side is Side.BUY and account in {None, item.account}
    )
    return sum(amounts, ZERO)


def _after(operation: Operation, facts: Facts) -> dict[str, Holding]:
    """Lignes après l'achat et les achats déjà proposés. Les ventes en attente sont ignorées."""
    values: dict[str, Money] = defaultdict(lambda: ZERO)
    classes = {symbol: holding.asset_class for symbol, holding in facts.holdings.items()}
    for symbol, holding in facts.holdings.items():
        values[symbol] += holding.value
    for item in (operation, *facts.pending):
        if item.side is Side.BUY:
            values[item.symbol] += item.max_amount
            classes[item.symbol] = item.asset_class
    return {symbol: Holding(classes[symbol], value) for symbol, value in values.items()}


def _share(
    detail: str, value: Money, limit: Decimal | None, facts: Facts
) -> tuple[bool, str, object, object]:
    if facts.unpriced or facts.total <= ZERO:
        return False, "part non vérifiable : portefeuille sans valeur complète", None, limit
    assert limit is not None  # noqa: S101  # garanti par `evaluate`
    share = value.amount / facts.total.amount
    return value.amount <= limit * facts.total.amount, detail, share, limit


def _operation_amount(
    operation: Operation, limits: RiskLimits, _facts: Facts
) -> tuple[bool, str, object, object]:
    limit = limits.max_operation_amount
    passed = limit is not None and operation.max_amount <= limit
    return passed, "montant maximum de l'opération", operation.max_amount, limit


def _instrument_weight(
    operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    value = _after(operation, facts)[operation.symbol].value
    return _share("part de l'actif après achat", value, limits.max_instrument_weight, facts)


def _class_weight(
    operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    lines = _after(operation, facts).values()
    value = sum((i.value for i in lines if i.asset_class == operation.asset_class), ZERO)
    limit = limits.max_class_weights[operation.asset_class]
    return _share(f"part de la catégorie {operation.asset_class} après achat", value, limit, facts)


def _concentration(
    operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    values = sorted((i.value for i in _after(operation, facts).values()), reverse=True)
    value = sum(values[:LARGEST_LINES], ZERO)
    detail = f"part des {LARGEST_LINES} plus grandes lignes après achat"
    return _share(detail, value, limits.max_concentration, facts)


def _cash(
    operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    account = facts.account_cash - _committed(facts, operation.account) - operation.max_amount
    if account < ZERO:
        return False, "espèces insuffisantes sur ce compte", account, ZERO
    left = facts.total_cash - _committed(facts) - operation.max_amount
    passed = limits.min_cash is not None and limits.min_cash <= left
    return passed, "espèces restantes après achat", left, limits.min_cash


def _drawdown(
    _operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    limit = limits.max_drawdown
    if facts.drawdown is None:
        return False, "baisse du portefeuille non calculable", None, limit
    passed = limit is not None and facts.drawdown <= limit
    return passed, "baisse actuelle depuis le plus haut", facts.drawdown, limit


def _volatility(
    _operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    limit = limits.max_volatility
    if facts.volatility is None:
        return False, "volatilité non calculable : historique trop court", None, limit
    passed = limit is not None and facts.volatility <= limit
    return passed, "volatilité annuelle de l'actif", facts.volatility, limit


def _validity(
    operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    limit = limits.max_validity
    left = operation.valid_until - facts.now
    passed = limit is not None and timedelta(0) < left <= limit
    return passed, "durée de validité restante", left, limit


def _free_quantity(
    operation: Operation, _limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    if operation.side is Side.BUY:
        return True, "achat : aucune quantité à détenir", None, None
    free = facts.held
    for item in facts.pending:
        same = (item.symbol, item.account) == (operation.symbol, operation.account)
        if same and item.side is Side.SELL:
            free -= item.quantity
    passed = operation.quantity <= free
    return passed, "quantité vendue, face à la quantité libre du compte", operation.quantity, free


def _freshness(
    operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    """Hors simulation, tout le portefeuille doit être récent et contrôlé."""
    problems = []
    if facts.price is None or facts.price_state is not DataState.FRESH:
        problems.append(f"cours {facts.price_state.value}")
    if facts.unpriced:
        problems.append("sans cours : " + ", ".join(facts.unpriced))
    if operation.mode is Mode.REAL:
        if facts.doubtful:
            problems.append("cours à vérifier : " + ", ".join(facts.doubtful))
        problems += facts.blockers
        age = None if facts.last_import_at is None else facts.now - facts.last_import_at
        if age is None or limits.max_portfolio_age is None or age > limits.max_portfolio_age:
            problems.append("import trop ancien")
    detail = " ; ".join(problems) or "cours et portefeuille à jour"
    return not problems, detail, facts.last_import_at, limits.max_portfolio_age


def _price_deviation(
    operation: Operation, limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    limit = limits.max_price_deviation
    if facts.price is None:
        return False, "aucun cours pour juger le prix limite", None, limit
    gap = abs(operation.limit_price - facts.price)
    passed = limit is not None and gap <= limit * facts.price
    return passed, "écart entre le prix limite et le dernier cours", gap / facts.price, limit


def _known_instrument(
    operation: Operation, _limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    if operation.asset_class not in ASSET_CLASSES:
        return False, "classe d'actif non prise en charge", operation.asset_class, None
    return facts.has_listing, "cotation confirmée par l'utilisateur", None, None


def _duplicate(
    operation: Operation, _limits: RiskLimits, facts: Facts
) -> tuple[bool, str, object, object]:
    same = [i for i in facts.pending if (i.symbol, i.side) == (operation.symbol, operation.side)]
    return not same, "aucune proposition de même sens en attente sur cet actif", len(same), 0


# Règle, paramètre exigé, limitée aux achats, contrôle. Une vente ne peut pas augmenter une
# exposition : la refuser pour cette raison empêcherait de réduire le risque.
_RULES: tuple[tuple[str, str | None, bool, _Check], ...] = (
    ("R-01", "max_operation_amount", False, _operation_amount),
    ("R-02", "max_instrument_weight", True, _instrument_weight),
    ("R-03", "max_class_weights", True, _class_weight),
    ("R-04", "max_concentration", True, _concentration),
    ("R-05", "min_cash", True, _cash),
    ("R-06", "max_drawdown", True, _drawdown),
    ("R-07", "max_volatility", True, _volatility),
    ("R-08", "max_validity", False, _validity),
    ("R-09", None, False, _free_quantity),
    ("R-10", "max_portfolio_age", False, _freshness),
    ("R-11", "max_price_deviation", False, _price_deviation),
    ("R-12", None, False, _known_instrument),
    ("R-13", None, False, _duplicate),
)
