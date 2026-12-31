"""Instruments : un titre est désigné par son ISIN, une cryptomonnaie par son sigle."""

import re
from dataclasses import dataclass, field
from enum import StrEnum

from trading_assistant.shared.errors import InvalidValueError

_ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]", re.ASCII)
_TICKER = re.compile(r"[A-Z0-9]{1,15}", re.ASCII)
_MAX_NAME = 200


class AssetClass(StrEnum):
    """FUND couvre les ETF : l'export officiel ne les distingue pas des autres fonds."""

    STOCK = "STOCK"
    FUND = "FUND"
    CRYPTO = "CRYPTO"
    BOND = "BOND"
    DERIVATIVE = "DERIVATIVE"
    PRIVATE_FUND = "PRIVATE_FUND"


def is_isin(text: str) -> bool:
    if not _ISIN.fullmatch(text):
        return False
    digits = "".join(str(int(character, 36)) for character in text)
    total = 0
    for position, digit in enumerate(reversed(digits)):
        value = int(digit) * (1 + position % 2)
        total += value - 9 if value > 9 else value  # noqa: PLR2004
    return total % 10 == 0


@dataclass(frozen=True, slots=True)
class Instrument:
    asset_class: AssetClass
    symbol: str
    # Le nom peut changer d'un export à l'autre sans que l'instrument change.
    name: str = field(compare=False)

    def __post_init__(self) -> None:
        if self.asset_class is AssetClass.CRYPTO:
            if not _TICKER.fullmatch(self.symbol):
                raise InvalidValueError("sigle de cryptomonnaie invalide")
        elif not is_isin(self.symbol):
            raise InvalidValueError("ISIN invalide")
        if len(self.name) > _MAX_NAME or not self.name.isprintable():
            raise InvalidValueError("nom d'instrument invalide")
