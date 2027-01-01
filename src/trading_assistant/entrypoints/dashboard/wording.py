"""Valeurs écrites en français. Une valeur absente s'écrit toujours « inconnu »."""

import re
from datetime import date, datetime
from decimal import Decimal

from trading_assistant.shared.clock import as_utc
from trading_assistant.shared.money import Money

UNKNOWN = "inconnu"
_MARKS = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~$:&])")

CLASSES = {
    "STOCK": "Actions",
    "FUND": "ETF et fonds",
    "CRYPTO": "Cryptomonnaies",
    "BOND": "Obligations",
    "DERIVATIVE": "Produits dérivés",
    "PRIVATE_FUND": "Fonds non cotés",
    "CASH": "Liquidités",
}
DATA_STATES = {
    "FRESH": "✓ à jour",
    "STALE": "⚠ ancien",
    "MISSING": "✕ manquant",
    "UNCERTAIN": "⚠ incertain",
}
BLOCKERS = {
    "NO_MOVEMENT": "aucun mouvement importé",
    "OPEN_ISSUES": "des mouvements attendent votre réponse (coût ou effet inconnu)",
    "CONTROL_MISSING": "un compte n'a jamais été comparé à l'application",
    "CONTROL_OUTDATED": "des mouvements sont arrivés depuis la dernière comparaison",
    "CONTROL_MISMATCH": "la dernière comparaison montre un écart",
}
STATES = {
    "DRAFT": "Brouillon",
    "PENDING_APPROVAL": "En attente",
    "APPROVED": "Approuvée",
    "REJECTED": "Refusée",
    "EXPIRED": "Expirée",
    "EXECUTED": "Exécutée",
    "CANCELLED": "Annulée",
    "FAILED": "Échec",
}
SIDES = {"BUY": "Achat", "SELL": "Vente"}
MODES = {"REAL": "Réel", "PAPER": "Simulation"}
SCOPES = {"TOTAL": "Portefeuille entier", "INVESTED": "Titres seuls"}
LIMITS = {
    "max_instrument_weight": "Poids d'un instrument",
    "max_class_weights": "Poids d'une classe d'actifs",
    "max_concentration": "Concentration",
    "max_drawdown": "Baisse depuis le plus haut",
    "min_cash": "Liquidités minimales",
}
STANCES = {
    "FAVORABLE": "Favorable",
    "NEUTRAL": "Neutre",
    "UNFAVORABLE": "Défavorable",
    "INSUFFICIENT_DATA": "Données insuffisantes",
}
FAMILIES = {
    "BUY_AND_HOLD": "Acheter et garder",
    "MOVING_AVERAGES": "Moyennes mobiles",
    "RSI": "RSI",
    "MOMENTUM": "Momentum",
    "DCA": "Achats programmés (DCA)",
    "REBALANCING": "Rééquilibrage",
    "COMBINED": "Règles combinées",
}
PERIODS = {"TRAIN": "Entraînement", "VALIDATION": "Validation", "TEST": "Essai final"}
OUTCOMES = {"PASSED": "Respectée", "FAILED": "Refus", "NOT_APPLICABLE": "Sans objet"}


def escape(text: str) -> str:
    """Neutralise le Markdown d'un texte qui ne vient pas de ce code."""
    return _MARKS.sub(r"\\\1", text)


def number(value: Decimal, places: int | None = None, *, sign: bool = False) -> str:
    """1234.5 devient « 1 234,50 ». Sans `places`, la valeur exacte."""
    shown = value.normalize() if places is None else value.quantize(Decimal(1).scaleb(-places))
    text = format(shown + 0, "+,f" if sign and shown else ",f")
    return text.replace(",", "\u202f").replace(".", ",").replace("-", "\u2212")


def euros(money: Money | None, *, sign: bool = False) -> str:
    if money is None:
        return UNKNOWN
    rounded = Money.rounded(money.amount, money.currency)
    unit = "€" if money.currency == "EUR" else money.currency
    return f"{number(rounded.amount, 2, sign=sign)}\u00a0{unit}"


def percent(ratio: Decimal | float | None, *, sign: bool = False) -> str:
    """0.0849 devient « 8,5 % »."""
    if ratio is None:
        return UNKNOWN
    return f"{number(Decimal(str(ratio)) * 100, 1, sign=sign)}\u00a0%"


def points(value: str | None) -> str:
    """Pourcentage déjà calculé, reçu comme texte décimal."""
    return UNKNOWN if value is None else f"{number(Decimal(value), 1)}\u00a0%"


def day(value: date | None) -> str:
    return UNKNOWN if value is None else f"{value:%d/%m/%Y}"


def day_of(text: str | None) -> str:
    return day(None if text is None else date.fromisoformat(text))


def moment(value: datetime | None) -> str:
    return UNKNOWN if value is None else f"{as_utc(value):%d/%m/%Y %H:%M} UTC"


def moment_of(text: str | None) -> str:
    return moment(None if text is None else datetime.fromisoformat(text))
