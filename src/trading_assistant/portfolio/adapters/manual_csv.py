"""Format de secours, rempli à la main. Décrit dans docs/IMPORT_GUIDE.md."""

from collections.abc import Mapping, Sequence

from trading_assistant.portfolio.adapters.csv_reading import read_instrument, read_movements
from trading_assistant.portfolio.domain.instrument import AssetClass
from trading_assistant.portfolio.domain.movement import Category, Movement
from trading_assistant.portfolio.ports import Capability, CapabilityDetail, Origin
from trading_assistant.shared.errors import ImportRefusedError
from trading_assistant.shared.strict_csv import Row

COLUMNS = tuple(
    """
    transaction_id datetime account operation asset_class symbol name shares price amount fee tax
    currency cost
    """.split()
)
_CATEGORIES = {
    "BUY": Category.TRADING,
    "SELL": Category.TRADING,
    "DEPOSIT": Category.CASH,
    "WITHDRAWAL": Category.CASH,
    "DIVIDEND": Category.CASH,
    "INTEREST": Category.CASH,
    "FEE": Category.CASH,
    "TAX": Category.CASH,
    "DELIVERY_IN": Category.DELIVERY,
    "DELIVERY_OUT": Category.DELIVERY,
    "SPLIT": Category.CORPORATE_ACTION,
}


def _movement(row: Row) -> Movement:
    operation = row.required("operation")
    if operation not in _CATEGORIES:
        raise ImportRefusedError("opération inconnue")
    currency = row.required("currency")
    amount = row.money("amount", currency)
    if (operation == "DEPOSIT" and amount.amount <= 0) or (
        operation == "WITHDRAWAL" and amount.amount >= 0
    ):
        raise ImportRefusedError("signe du montant inattendu")
    return Movement(
        external_id=row.required("transaction_id"),
        occurred_at=row.instant("datetime"),
        account=row.required("account"),
        category=_CATEGORIES[operation],
        type=operation,
        instrument=read_instrument(row),
        quantity=row.quantity("shares"),
        amount=amount,
        fee=row.money("fee", currency),
        tax=row.money("tax", currency),
        price=row.positive("price"),
        declared_cost=row.money("cost", currency) if row.text("cost") else None,
    )


class CsvImportAdapter:
    format_version = "manual-csv/1"

    def capabilities(self) -> Mapping[Capability, CapabilityDetail]:
        return {
            Capability.READ_TRANSACTIONS: CapabilityDetail(
                Origin.MANUAL, "date de la dernière saisie", frozenset(AssetClass)
            )
        }

    def read_transactions(self, content: bytes) -> Sequence[Movement]:
        return read_movements(content, COLUMNS, _movement)
