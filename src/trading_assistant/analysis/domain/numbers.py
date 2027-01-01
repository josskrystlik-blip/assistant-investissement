"""Repère les chiffres d'un texte libre qui ne viennent d'aucune donnée citée.

Limite connue : un nombre écrit en toutes lettres passe.
"""

import re
from collections.abc import Iterable, Sequence
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

_MONTHS = "janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre"
_SPACE = "[ \u00a0\u202f]"
# Dates, durées et noms d'indices : des nombres qui ne sont pas des données.
_NEUTRAL = re.compile(
    r"\b\d{4}-\d{2}-\d{2}(T[\d:.]+Z?)?\b"
    r"|\b\d{1,2}/\d{1,2}/\d{4}\b"
    rf"|\b\d{{1,2}}(er)?{_SPACE}({_MONTHS})({_SPACE}\d{{4}})?\b"
    rf"|\b({_MONTHS}|en|fin|début|depuis|année){_SPACE}(19|20)\d{{2}}\b(?!{_SPACE}?[€$%]|[.,]\d)"
    rf"|\b\d{{1,4}}{_SPACE}(jours?|séances?|semaines?|mois|ans?|années?|heures?|minutes?)\b"
    rf"|\b(S&P{_SPACE}500|CAC{_SPACE}40|DAX{_SPACE}40|Nasdaq{_SPACE}100|FTSE{_SPACE}100"
    rf"|(Euro{_SPACE})?Stoxx{_SPACE}(50|600))\b",
    re.IGNORECASE,
)
# Collé à une lettre qui le précède, un chiffre fait partie d'un nom : ISIN, SMA20.
_NUMBER = re.compile(rf"(?<![^\W\d_])(?<![\d_])(\d{{1,3}}(?:{_SPACE}\d{{3}})+(?!\d)|\d+)([.,]\d+)?")
_QUOTED = re.compile(r"\d[\d.,\u00a0\u202f ]*")


def _written(text: str) -> Iterable[tuple[str, Decimal]]:
    for match in _NUMBER.finditer(_NEUTRAL.sub(" ", text)):
        whole = re.sub(_SPACE, "", match[1])
        yield match[0], Decimal(whole + (match[2] or "").replace(",", "."))


def quoted_numbers(text: str) -> set[Decimal]:
    """Nombres présents dans une source, lus à la française comme à l'anglaise."""
    found: set[Decimal] = set()
    for match in _QUOTED.finditer(text):
        for part in (match[0], *match[0].split()):
            compact = re.sub(r"\s", "", part).strip(".,")
            for form in (
                compact.replace(",", ""),
                compact.replace(",", "."),
                compact.replace(".", "").replace(",", "."),
            ):
                if form.count(".") <= 1 and form:
                    found.add(Decimal(form))
    return found


def _matches(written: Decimal, known: Decimal) -> bool:
    """Un arrondi de la valeur citée est admis, sauf s'il l'efface. Le signe se dit en mots."""
    known = abs(known)
    if written == known:
        return True
    exponent = written.as_tuple().exponent
    step = Decimal(1).scaleb(int(exponent))
    if known >= 10**18 or written == 0:
        return False
    return written in {known.quantize(step, mode) for mode in (ROUND_HALF_UP, ROUND_HALF_EVEN)}


def unsupported(texts: Sequence[str], known: Iterable[Decimal]) -> list[str]:
    values = list(known)
    return sorted(
        {
            shown
            for text in texts
            for shown, written in _written(text)
            if not any(_matches(written, value) for value in values)
        }
    )
