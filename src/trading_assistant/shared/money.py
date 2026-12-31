"""Montants et quantités exacts. Les flottants sont refusés, l'arrondi est toujours explicite."""

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, InvalidOperation, localcontext
from typing import Self

from trading_assistant.shared.errors import CurrencyMismatchError, InvalidValueError

type DecimalInput = Decimal | int | str

MONEY_SCALE = 8
MONEY_DIGITS = 20
QUANTITY_SCALE = 18
QUANTITY_DIGITS = 38
_CURRENCY = re.compile(r"[A-Z]{3}", re.ASCII)
_DECIMAL_TEXT = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?", re.ASCII)
# Assez large pour qu'aucune somme ou aucun produit admis ne soit arrondi en silence.
_CONTEXT = Context(prec=100, rounding=ROUND_HALF_EVEN)


def _parse(value: DecimalInput) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal | int | str):
        raise InvalidValueError("un nombre exact est requis (Decimal, int ou texte)")
    if isinstance(value, str) and not _DECIMAL_TEXT.fullmatch(value):
        raise InvalidValueError("texte décimal invalide")
    number = Decimal(value)
    if not number.is_finite():
        raise InvalidValueError("un nombre fini est requis")
    return number


def _fit(number: Decimal, scale: int, digits: int) -> Decimal:
    """Vérifie que la valeur tient dans la colonne SQL, sans jamais l'arrondir."""
    with localcontext(_CONTEXT):
        try:
            fitted = number.quantize(Decimal(1).scaleb(-scale))
        except InvalidOperation as error:
            raise InvalidValueError("nombre trop grand") from error
        if fitted != number:
            raise InvalidValueError(f"plus de {scale} décimales : arrondir explicitement")
        if abs(fitted) >= Decimal(10) ** (digits - scale):
            raise InvalidValueError("nombre trop grand")
        # -0 devient 0 pour n'avoir qu'une seule écriture par valeur.
        return fitted + 0


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        if not isinstance(self.currency, str) or not _CURRENCY.fullmatch(self.currency):
            raise InvalidValueError("devise ISO 4217 attendue, par exemple EUR")
        object.__setattr__(self, "amount", _fit(_parse(self.amount), MONEY_SCALE, MONEY_DIGITS))

    @classmethod
    def of(cls, amount: DecimalInput, currency: str) -> Self:
        return cls(_parse(amount), currency)

    @classmethod
    def rounded(cls, amount: DecimalInput, currency: str, places: int = 2) -> Self:
        """Seul moyen d'arrondir un montant."""
        if not 0 <= places <= MONEY_SCALE:
            raise InvalidValueError("nombre de décimales hors limites")
        with localcontext(_CONTEXT):
            try:
                value = _parse(amount).quantize(Decimal(1).scaleb(-places))
            except InvalidOperation as error:
                raise InvalidValueError("nombre trop grand") from error
        return cls(value, currency)

    def _same_currency(self, other: "Money") -> None:
        if self.currency != other.currency:
            raise CurrencyMismatchError(f"{self.currency} et {other.currency}")

    def __add__(self, other: "Money") -> "Money":
        self._same_currency(other)
        with localcontext(_CONTEXT):
            return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: "Money") -> "Money":
        return self + -other

    def __neg__(self) -> "Money":
        with localcontext(_CONTEXT):
            return Money(-self.amount, self.currency)

    def __lt__(self, other: "Money") -> bool:
        self._same_currency(other)
        return self.amount < other.amount

    def __le__(self, other: "Money") -> bool:
        self._same_currency(other)
        return self.amount <= other.amount

    def __str__(self) -> str:
        return f"{plain(self.amount)} {self.currency}"


@dataclass(frozen=True, slots=True)
class Quantity:
    """Quantité signée d'un instrument, jusqu'à 18 décimales pour les cryptomonnaies."""

    value: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "value", _fit(_parse(self.value), QUANTITY_SCALE, QUANTITY_DIGITS))

    @classmethod
    def of(cls, value: DecimalInput) -> Self:
        return cls(_parse(value))

    def __add__(self, other: "Quantity") -> "Quantity":
        with localcontext(_CONTEXT):
            return Quantity(self.value + other.value)

    def __sub__(self, other: "Quantity") -> "Quantity":
        return self + -other

    def __neg__(self) -> "Quantity":
        with localcontext(_CONTEXT):
            return Quantity(-self.value)

    def __lt__(self, other: "Quantity") -> bool:
        return self.value < other.value

    def __le__(self, other: "Quantity") -> bool:
        return self.value <= other.value

    def __str__(self) -> str:
        return plain(self.value)


def plain(number: Decimal) -> str:
    """Écriture décimale unique : sans exposant ni zéro final."""
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text
