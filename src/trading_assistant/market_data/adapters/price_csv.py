"""Cours saisis à la main, pour un actif absent du fournisseur. Voir docs/PRICES_GUIDE.md."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date

from trading_assistant.market_data.domain.prices import CURRENCY, PriceBar
from trading_assistant.shared.errors import AppError, ImportRefusedError
from trading_assistant.shared.strict_csv import read_rows

COLUMNS = ("symbol", "day", "close", "currency", "split")


def read_prices(content: bytes) -> Mapping[str, Sequence[PriceBar]]:
    found: dict[str, dict[date, PriceBar]] = defaultdict(dict)
    for line, row in read_rows(content, COLUMNS):
        try:
            if row.required("currency") != CURRENCY:
                raise ImportRefusedError("seul l'euro est admis")
            close, split = row.positive("close"), row.positive("split")
            if close is None:
                raise ImportRefusedError("cours manquant")
            day = row.parsed("day", date.fromisoformat)
            bar = PriceBar(day, close) if split is None else PriceBar(day, close, split=split)
            bars = found[row.required("symbol")]
        except AppError as error:
            raise ImportRefusedError(f"ligne {line} : {error}") from error
        if day in bars:
            raise ImportRefusedError(f"ligne {line} : deux cours pour le même jour")
        bars[day] = bar
    if not found:
        raise ImportRefusedError("aucun cours dans le fichier")
    return {symbol: [bars[day] for day in sorted(bars)] for symbol, bars in found.items()}
