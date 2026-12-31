"""Lecture stricte d'un CSV : tout écart de format refuse le fichier entier.

Les messages d'erreur citent la ligne et la colonne, jamais la valeur : elle peut être personnelle.
"""

import csv
import io
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.shared.clock import as_utc
from trading_assistant.shared.errors import AppError, ImportRefusedError, InvalidValueError
from trading_assistant.shared.money import Money, Quantity

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS = 100_000


@dataclass(frozen=True, slots=True)
class Row:
    """Accès typé aux cellules d'une ligne."""

    cells: Mapping[str, str]

    def text(self, column: str) -> str:
        return self.cells[column]

    def required(self, column: str) -> str:
        return self._parsed(column, str) if self.cells[column] else self._refuse(column, "vide")

    def _parsed[T](self, column: str, parse: Callable[[str], T]) -> T:
        try:
            return parse(self.cells[column])
        except (AppError, ValueError) as error:
            raise ImportRefusedError(f"colonne « {column} » : valeur inattendue") from error

    @staticmethod
    def _refuse(column: str, reason: str) -> str:
        raise ImportRefusedError(f"colonne « {column} » : {reason}")

    def money(self, column: str, currency: str) -> Money:
        return self._parsed(column, lambda text: Money.of(text or 0, currency))

    def quantity(self, column: str) -> Quantity:
        return self._parsed(column, lambda text: Quantity.of(text or 0))

    def positive(self, column: str) -> Decimal | None:
        def parse(text: str) -> Decimal:
            number = Quantity.of(text)  # mêmes limites que la colonne SQL
            if number.value < 0:
                raise InvalidValueError("nombre négatif")
            return number.value

        return self._parsed(column, parse) if self.cells[column] else None

    def instant(self, column: str) -> datetime:
        return self._parsed(column, lambda text: as_utc(datetime.fromisoformat(text)))

    def instrument(self) -> Instrument | None:
        """Sans symbole, le nom est ignoré : il peut désigner un commerce ou une personne."""
        symbol = self.cells["symbol"]
        if not symbol:
            return None
        asset_class = self._parsed("asset_class", AssetClass)
        return self._parsed(
            "symbol", lambda text: Instrument(asset_class, text, self.cells["name"])
        )


def _rows(content: bytes, columns: Sequence[str]) -> Iterator[tuple[int, Row]]:
    if len(content) > MAX_BYTES:
        raise ImportRefusedError("fichier trop volumineux")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ImportRefusedError("le fichier n'est pas en UTF-8") from error
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        if next(reader, None) != list(columns):
            raise ImportRefusedError(
                "colonnes inattendues : le format a changé ou un tableur a réenregistré le fichier"
            )
        for number, cells in enumerate(reader, start=1):
            if number > MAX_ROWS:
                raise ImportRefusedError("trop de lignes")
            if len(cells) != len(columns):
                raise ImportRefusedError(f"ligne {reader.line_num} : nombre de colonnes inattendu")
            stripped = (cell.strip() for cell in cells)
            yield reader.line_num, Row(dict(zip(columns, stripped, strict=True)))
    except csv.Error as error:
        raise ImportRefusedError(f"ligne {reader.line_num} : CSV invalide") from error


def read_movements(
    content: bytes, columns: Sequence[str], convert: Callable[[Row], Movement]
) -> tuple[Movement, ...]:
    found: dict[tuple[str, str, str], Movement] = {}
    for line, row in _rows(content, columns):
        try:
            movement = convert(row)
        except AppError as error:
            raise ImportRefusedError(f"ligne {line} : {error}") from error
        if movement.key in found:
            raise ImportRefusedError(f"ligne {line} : transaction présente deux fois")
        found[movement.key] = movement
    if not found:
        raise ImportRefusedError("aucune transaction dans le fichier")
    return tuple(found.values())
