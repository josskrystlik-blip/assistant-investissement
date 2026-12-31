"""Appels à EODHD (https://eodhd.com), sous licence d'usage personnel.

La clé voyage dans l'adresse appelée, comme l'impose ce fournisseur : aucune erreur de la
bibliothèque HTTP n'est donc relayée, car son message contient l'adresse.
"""

import json
import logging
from collections.abc import Mapping, Sequence
from decimal import Decimal

import httpx
from pydantic import SecretStr

from trading_assistant.shared.errors import MarketDataError, QuotaExceededError

BASE_URL = "https://eodhd.com/api"
_MAX_BYTES = 10 * 1024 * 1024
_STATUS = {
    401: "clé refusée",
    403: "donnée non comprise dans l'abonnement",
    404: "symbole inconnu",
}
_QUOTA = {402, 429}

type Item = Mapping[str, object]


def new_client() -> httpx.Client:
    # Au niveau INFO, httpx journalise l'adresse complète, donc la clé.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return httpx.Client(timeout=20, follow_redirects=False)


class EodhdApi:
    def __init__(self, client: httpx.Client, key: SecretStr) -> None:
        if not key.get_secret_value():
            raise MarketDataError("clé EODHD absente")
        self._client = client
        self._key = key

    def get(self, path: str, **parameters: str) -> Sequence[Item]:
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


def text(item: Item, field: str) -> str:
    value = item.get(field)
    return value if isinstance(value, str) else ""
