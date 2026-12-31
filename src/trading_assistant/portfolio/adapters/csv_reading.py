"""Passage des lignes d'un CSV aux mouvements, communs aux deux formats."""

from collections.abc import Callable, Sequence

from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.shared.errors import AppError, ImportRefusedError
from trading_assistant.shared.strict_csv import Row, read_rows


def read_instrument(row: Row) -> Instrument | None:
    """Sans symbole, le nom est ignoré : il peut désigner un commerce ou une personne."""
    if not row.text("symbol"):
        return None
    asset_class = row.parsed("asset_class", AssetClass)
    return row.parsed("symbol", lambda text: Instrument(asset_class, text, row.text("name")))


def read_movements(
    content: bytes, columns: Sequence[str], convert: Callable[[Row], Movement]
) -> tuple[Movement, ...]:
    found: dict[tuple[str, str, str], Movement] = {}
    for line, row in read_rows(content, columns):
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
