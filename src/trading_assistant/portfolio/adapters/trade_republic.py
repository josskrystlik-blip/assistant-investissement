"""Export officiel des transactions de Trade Republic, déposé à la main par l'utilisateur.

Aucune connexion : cet adaptateur ne lit qu'un fichier. Trade Republic ne documente pas le format.
Il est connu par trade-republic-importer-addon (MIT) et par les exports publiés avec les tests de
Portfolio Performance ; seuls des faits en sont repris, aucun code.
"""

from collections.abc import Mapping, Sequence

from trading_assistant.portfolio.adapters.csv_reading import read_instrument, read_movements
from trading_assistant.portfolio.domain.instrument import AssetClass
from trading_assistant.portfolio.domain.movement import ZERO_QUANTITY, Category, Movement
from trading_assistant.portfolio.ports import Capability, CapabilityDetail, Origin
from trading_assistant.shared.errors import ImportRefusedError
from trading_assistant.shared.money import Money
from trading_assistant.shared.strict_csv import Row

COLUMNS = tuple(
    """
    datetime date account_type category type asset_class name symbol shares price amount fee tax
    currency original_amount original_currency fx_rate description transaction_id counterparty_name
    counterparty_iban payment_reference mcc_code
    """.split()
)
_DEFAULT_CURRENCY = "EUR"  # les mouvements de titres sans argent n'ont pas toujours de devise


def _movement(row: Row) -> Movement:
    """Ne lit pas la description, la contrepartie, l'IBAN, la référence ni le code du commerce."""
    category_name = row.required("category")
    if category_name not in Category:
        raise ImportRefusedError("catégorie inconnue")
    category = Category(category_name)
    is_cash = category is Category.CASH
    currency = row.required("currency") if is_cash else row.text("currency") or _DEFAULT_CURRENCY
    original_currency = row.text("original_currency")
    original: Money | None = None
    if original_currency and row.text("original_amount"):
        original = row.money("original_amount", original_currency)
    return Movement(
        external_id=row.required("transaction_id"),
        occurred_at=row.instant("datetime"),
        account=row.required("account_type"),
        category=category,
        type=row.required("type"),
        instrument=read_instrument(row),
        # Sur une ligne d'espèces, `shares` rappelle seulement la quantité détenue.
        quantity=ZERO_QUANTITY if is_cash else row.quantity("shares"),
        amount=row.money("amount", currency),
        fee=row.money("fee", currency),
        tax=row.money("tax", currency),
        price=row.positive("price"),
        original=original,
        fx_rate=row.positive("fx_rate"),
    )


class TradeRepublicReadAdapter:
    format_version = "trade-republic-csv/1"

    def capabilities(self) -> Mapping[Capability, CapabilityDetail]:
        return {
            Capability.READ_TRANSACTIONS: CapabilityDetail(
                Origin.OFFICIAL, "date du dernier export déposé", frozenset(AssetClass)
            )
        }

    def read_transactions(self, content: bytes) -> Sequence[Movement]:
        return read_movements(content, COLUMNS, _movement)
