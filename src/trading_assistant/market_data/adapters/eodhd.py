"""Fournisseur EODHD (https://eodhd.com) : cours de clôture, sous licence d'usage personnel.

La clé voyage dans l'adresse appelée, comme l'impose ce fournisseur : aucune erreur de la
bibliothèque HTTP n'est donc relayée, car son message contient l'adresse.
"""

import json
import logging
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from trading_assistant.market_data.domain.prices import CURRENCY, PriceBar
from trading_assistant.market_data.ports import Candidate, FetchedBars, KnownInstrument
from trading_assistant.shared.errors import AppError, MarketDataError, QuotaExceededError

BASE_URL = "https://eodhd.com/api"
_MAX_BYTES = 10 * 1024 * 1024
_STATUS = {
    401: "clé refusée",
    403: "donnée non comprise dans l'abonnement",
    404: "symbole inconnu",
}
_QUOTA = {402, 429}

type _Item = Mapping[str, object]


def new_client() -> httpx.Client:
    # Au niveau INFO, httpx journalise l'adresse complète, donc la clé.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return httpx.Client(timeout=20, follow_redirects=False)


class EodhdProvider:
    name = "eodhd"

    def __init__(self, client: httpx.Client, key: SecretStr) -> None:
        if not key.get_secret_value():
            raise MarketDataError("clé EODHD absente")
        self._client = client
        self._key = key

    def _get(self, path: str, **parameters: str) -> Sequence[_Item]:
        query = {**parameters, "fmt": "json", "api_token": self._key.get_secret_value()}
        try:
            response = self._client.get(f"{BASE_URL}/{path}", params=query)
        except httpx.HTTPError:
            raise MarketDataError("fournisseur injoignable") from None
        if response.status_code in _QUOTA:
            raise QuotaExceededError("nombre d'appels autorisés dépassé")
        if response.status_code != httpx.codes.OK:
            reason = _STATUS.get(response.status_code, f"réponse {response.status_code}")
            raise MarketDataError(reason)
        if len(response.content) > _MAX_BYTES:
            raise MarketDataError("réponse trop volumineuse")
        try:
            items = json.loads(response.content, parse_float=Decimal, parse_int=Decimal)
        except ValueError:
            raise MarketDataError("réponse illisible") from None
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise MarketDataError("réponse inattendue")
        return items

    def search(self, instrument: KnownInstrument) -> Sequence[Candidate]:
        wanted = f"{instrument.symbol}-{CURRENCY}" if instrument.is_crypto else instrument.symbol
        found = []
        for item in self._get(f"search/{quote(wanted, safe='')}", limit="50"):
            code, exchange = _text(item, "Code"), _text(item, "Exchange")
            if instrument.is_crypto:
                # La paire porte sa devise dans son nom.
                if (code, exchange) != (wanted, "CC"):
                    continue
                currency = CURRENCY
            else:
                if _text(item, "ISIN") != wanted:
                    continue
                currency = _text(item, "Currency")
            found.append(Candidate(f"{code}.{exchange}", _text(item, "Name"), currency))
        return found

    def daily_bars(self, provider_symbol: str, start: date, end: date) -> FetchedBars:
        path = quote(provider_symbol, safe="")
        period = {"from": start.isoformat(), "to": end.isoformat()}
        rows = self._get(f"eod/{path}", period="d", order="a", **period)
        splits = self._get(f"splits/{path}", **period) if rows else []
        prices = [row for row in rows if "date" in row]
        try:
            ratios = {_day(row): _ratio(_text(row, "split")) for row in splits if "date" in row}
            bars = _bars(prices, ratios)
        except (AppError, ValueError, InvalidOperation, ZeroDivisionError):
            raise MarketDataError("cours invalide dans la réponse") from None
        if any(not start <= bar.day <= end for bar in bars):
            raise MarketDataError("cours hors de la période demandée")
        # L'offre gratuite ajoute une ligne d'avertissement quand elle coupe l'historique.
        return FetchedBars(tuple(bars), is_limited=len(prices) != len(rows))


def _text(item: _Item, field: str) -> str:
    value = item.get(field)
    return value if isinstance(value, str) else ""


def _day(item: _Item) -> date:
    return date.fromisoformat(_text(item, "date"))


def _number(item: _Item, field: str) -> Decimal | None:
    value = item.get(field)
    return value if isinstance(value, Decimal) else None


def _ratio(text: str) -> Decimal:
    new, _, old = text.partition("/")
    return Decimal(new) / Decimal(old)


def _bars(rows: Sequence[_Item], ratios: dict[date, Decimal]) -> list[PriceBar]:
    pending = sorted(ratios.items())
    bars: list[PriceBar] = []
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
            )
        )
    return bars
