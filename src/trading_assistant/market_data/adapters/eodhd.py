"""Fournisseur EODHD : cotations et cours de clôture."""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from trading_assistant.market_data.domain.prices import CURRENCY, PriceBar
from trading_assistant.market_data.ports import Candidate, FetchedBars, KnownInstrument
from trading_assistant.shared.eodhd import EodhdApi, Item, new_client, text
from trading_assistant.shared.errors import AppError, MarketDataError

__all__ = ["EodhdProvider", "new_client"]

_ROUNDING = Decimal("0.0001")
_DIVIDEND_STEP = Decimal("0.000001")


class EodhdProvider:
    name = "eodhd"

    def __init__(self, client: httpx.Client, key: SecretStr) -> None:
        self._get = EodhdApi(client, key).get

    def search(self, instrument: KnownInstrument) -> Sequence[Candidate]:
        wanted = f"{instrument.symbol}-{CURRENCY}" if instrument.is_crypto else instrument.symbol
        found = []
        for item in self._get(f"search/{quote(wanted, safe='')}", limit="50"):
            code, exchange = text(item, "Code"), text(item, "Exchange")
            if instrument.is_crypto:
                # La paire porte sa devise dans son nom.
                if (code, exchange) != (wanted, "CC"):
                    continue
                currency = CURRENCY
            else:
                if text(item, "ISIN") != wanted:
                    continue
                currency = text(item, "Currency")
            found.append(Candidate(f"{code}.{exchange}", text(item, "Name"), currency))
        return found

    def daily_bars(self, provider_symbol: str, start: date, end: date) -> FetchedBars:
        path = quote(provider_symbol, safe="")
        period = {"from": start.isoformat(), "to": end.isoformat()}
        rows = self._get(f"eod/{path}", period="d", order="a", **period)
        splits = self._get(f"splits/{path}", **period) if rows else []
        prices = [row for row in rows if "date" in row]
        try:
            ratios = {_day(row): _ratio(text(row, "split")) for row in splits if "date" in row}
            bars = _bars(prices, ratios)
        except (AppError, ValueError, InvalidOperation, ZeroDivisionError):
            raise MarketDataError("cours invalide dans la réponse") from None
        if any(not start <= bar.day <= end for bar in bars):
            raise MarketDataError("cours hors de la période demandée")
        # L'offre gratuite ajoute une ligne d'avertissement quand elle coupe l'historique.
        return FetchedBars(tuple(bars), is_limited=len(prices) != len(rows))


def _day(item: Item) -> date:
    return date.fromisoformat(text(item, "date"))


def _number(item: Item, field: str) -> Decimal | None:
    value = item.get(field)
    return value if isinstance(value, Decimal) else None


def _ratio(text: str) -> Decimal:
    new, _, old = text.partition("/")
    return Decimal(new) / Decimal(old)


def _dividend(
    before: Decimal, adjusted_before: Decimal, close: Decimal, adjusted: Decimal
) -> Decimal | None:
    """Dividende en euros, retrouvé dans l'écart entre cours réel et cours ajusté.

    La liste des dividendes du fournisseur donne la monnaie du versement, souvent le dollar pour
    une action cotée en euros ; le cours ajusté, lui, est dans la monnaie de la cotation.
    """
    fall = 1 - adjusted_before * close / (before * adjusted)
    # Les cours ajustés sont arrondis : sous cette marge, l'écart ne prouve aucun versement.
    margin = _ROUNDING / adjusted_before + _ROUNDING / adjusted
    if abs(fall) <= margin:
        return Decimal(0)
    return (before * fall).quantize(_DIVIDEND_STEP) if 0 < fall < 1 else None


def _bars(rows: Sequence[Item], ratios: dict[date, Decimal]) -> list[PriceBar]:
    pending = sorted(ratios.items())
    bars: list[PriceBar] = []
    previous: Decimal | None = None  # cours ajusté de la séance d'avant
    for row in sorted(rows, key=_day):
        day = _day(row)
        close = _number(row, "close")
        if close is None or (bars and bars[-1].day == day):
            raise ValueError
        split = Decimal(1)
        # Une division datée d'un jour sans cotation prend effet à la séance suivante.
        while pending and pending[0][0] <= day:
            split *= pending.pop(0)[1]
        volume = _number(row, "volume")
        adjusted = _number(row, "adjusted_close") or None
        dividend = None
        if bars and previous is not None and adjusted is not None:
            dividend = _dividend(bars[-1].close / split, previous, close, adjusted)
        previous = adjusted
        bars.append(
            PriceBar(
                day=day,
                close=close,
                # Zéro signifie « non renseigné » chez ce fournisseur, pas un cours nul.
                open=_number(row, "open") or None,
                high=_number(row, "high") or None,
                low=_number(row, "low") or None,
                volume=None if volume is None else int(volume),
                split=split,
                dividend=dividend,
            )
        )
    return bars
