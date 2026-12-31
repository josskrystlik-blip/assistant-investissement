"""Mouvement : une ligne d'historique, réduite à ce qui change les positions ou les espèces.

Signes, comme dans l'export officiel : ce qui entre est positif, ce qui sort est négatif, pour les
titres comme pour l'argent. L'effet sur les espèces est `amount + fee + tax`.
"""

import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from functools import cached_property

from trading_assistant.portfolio.domain.instrument import Instrument
from trading_assistant.shared.canonical import sha256_hex
from trading_assistant.shared.clock import as_utc
from trading_assistant.shared.errors import CurrencyMismatchError, InvalidValueError
from trading_assistant.shared.money import Money, Quantity

ZERO_QUANTITY = Quantity(Decimal(0))
_CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}", re.ASCII)
_EXTERNAL_ID = re.compile(r"[A-Za-z0-9_-]{1,100}", re.ASCII)


class Category(StrEnum):
    TRADING = "TRADING"
    CASH = "CASH"
    CORPORATE_ACTION = "CORPORATE_ACTION"
    DELIVERY = "DELIVERY"


class Treatment(StrEnum):
    """Effet d'un mouvement sur le prix de revient."""

    BUY = "BUY"
    SELL = "SELL"
    CASH_ONLY = "CASH_ONLY"
    QUANTITY_ONLY = "QUANTITY_ONLY"  # la quantité change, le coût total reste
    EXIT = "EXIT"
    MIGRATION = "MIGRATION"
    DELIVERY_IN = "DELIVERY_IN"  # entrée sans achat : coût à fournir
    UNKNOWN = "UNKNOWN"


# Types dont l'effet sur les espèces suffit à tout décrire. Les autres types observés, comme
# PRIVATE_MARKET_BUY, EXCHANGE ou MERGER, restent UNKNOWN : ils peuvent aussi toucher des titres.
_CASH_ONLY = frozenset(
    """
    BENEFITS_SAVEBACK BOND_ACCRUED_INTEREST BONUS CARD_ORDERING_FEE CARD_TRANSACTION
    CARD_TRANSACTION_INTERNATIONAL CARD_TRANSACTION_REFUND CARD_TRANSACTION_REFUND_REVERSAL
    COMPENSATION CUSTOMER_INBOUND CUSTOMER_INPAYMENT CUSTOMER_INPAYMENT_REVERSAL
    CUSTOMER_OUTBOUND_REQUEST DEPOSIT DISTRIBUTION DIVIDEND DIVIDEND_EQUIVALENT_PAYMENT EARNINGS FEE
    FINAL_MATURITY GENERAL_INBOUND GIFT INTEREST INTEREST_PAYMENT KINDERGELD_BONUS
    MANUAL_CASH_TRANSFER PAYMENT PEA_MARKETING PRE_DETERMINED_TAX_BASE REFERRAL SEC_ACCOUNT
    STOCKPERK TAX TAX_OPTIMIZATION TILG TRANSFER_DIRECT_DEBIT_INBOUND TRANSFER_IN TRANSFER_INBOUND
    TRANSFER_INSTANT_INBOUND TRANSFER_INSTANT_OUTBOUND TRANSFER_OUT TRANSFER_OUTBOUND
    VIBAN_TRANSFER_INBOUND VIBAN_TRANSFER_OUTBOUND WITHDRAWAL
    """.split()
)
# Produits et charges du placement. Tout autre mouvement d'espèces, inconnu compris, est un apport
# ou un retrait : une prime ou un achat par carte ne doit pas passer pour une performance.
_INVESTMENT_CASH = frozenset(
    """
    BOND_ACCRUED_INTEREST DISTRIBUTION DIVIDEND DIVIDEND_EQUIVALENT_PAYMENT EARNINGS FEE
    FINAL_MATURITY INTEREST INTEREST_PAYMENT PRE_DETERMINED_TAX_BASE SEC_ACCOUNT TAX
    TAX_OPTIMIZATION TILG
    """.split()
)
_TREATMENTS = {
    (Category.TRADING, "BUY"): Treatment.BUY,
    (Category.TRADING, "SELL"): Treatment.SELL,
    (Category.CORPORATE_ACTION, "SPLIT"): Treatment.QUANTITY_ONLY,
    (Category.CORPORATE_ACTION, "FINAL_MATURITY"): Treatment.EXIT,
    (Category.CORPORATE_ACTION, "REDEMPTION"): Treatment.EXIT,
    (Category.CORPORATE_ACTION, "WARRANT_EXERCISE"): Treatment.EXIT,
    (Category.DELIVERY, "DELIVERY_OUT"): Treatment.EXIT,
    (Category.DELIVERY, "DELIVERY_IN"): Treatment.DELIVERY_IN,
    (Category.DELIVERY, "FREE_RECEIPT"): Treatment.DELIVERY_IN,
    (Category.DELIVERY, "MIGRATION"): Treatment.MIGRATION,
}


@dataclass(frozen=True)
class Movement:
    external_id: str
    occurred_at: datetime
    account: str
    category: Category
    type: str
    instrument: Instrument | None
    quantity: Quantity
    amount: Money
    fee: Money
    tax: Money
    price: Decimal | None = None
    original: Money | None = None
    fx_rate: Decimal | None = None
    declared_cost: Money | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "occurred_at", as_utc(self.occurred_at))
        if not _EXTERNAL_ID.fullmatch(self.external_id):
            raise InvalidValueError("identifiant de transaction invalide")
        if not _CODE.fullmatch(self.type) or not _CODE.fullmatch(self.account):
            raise InvalidValueError("type ou compte invalide")
        if not self.amount.currency == self.fee.currency == self.tax.currency:
            raise CurrencyMismatchError("montant, frais et taxe dans des devises différentes")
        if self.category is Category.CASH:
            if self.quantity != ZERO_QUANTITY:
                raise InvalidValueError("un mouvement d'espèces ne porte pas de quantité")
        elif self.instrument is None:
            raise InvalidValueError("instrument manquant")
        elif self.category is not Category.TRADING and self.cash_effect.amount != 0:
            raise InvalidValueError("montant inattendu pour un mouvement de titres")
        self._check_signs()

    def _check_signs(self) -> None:
        quantity, amount = self.quantity.value, self.amount.amount
        match self.treatment:
            case Treatment.BUY:
                valid = quantity > 0 and amount <= 0
            case Treatment.SELL:
                valid = quantity < 0 and amount >= 0
            case Treatment.EXIT:
                valid = quantity < 0
            case Treatment.DELIVERY_IN:
                valid = quantity > 0
            case Treatment.QUANTITY_ONLY | Treatment.MIGRATION:
                valid = quantity != 0
            case Treatment.CASH_ONLY | Treatment.UNKNOWN:
                valid = True
        if not valid:
            raise InvalidValueError("signe de la quantité ou du montant inattendu")
        if self.declared_cost is not None and (
            self.treatment is not Treatment.DELIVERY_IN or self.declared_cost.amount < 0
        ):
            raise InvalidValueError("coût déclaré inattendu")

    @property
    def cash_effect(self) -> Money:
        return self.amount + self.fee + self.tax

    @property
    def treatment(self) -> Treatment:
        if self.category is Category.CASH and self.type in _CASH_ONLY:
            return Treatment.CASH_ONLY
        return _TREATMENTS.get((self.category, self.type), Treatment.UNKNOWN)

    @property
    def is_external_cash(self) -> bool:
        """Apport ou retrait d'argent, par opposition au résultat du placement."""
        return self.category is Category.CASH and self.type not in _INVESTMENT_CASH

    @property
    def key(self) -> tuple[str, str, str]:
        """Clé d'idempotence dans un portefeuille."""
        return (self.external_id, self.category.value, self.type)

    @cached_property
    def reference(self) -> str:
        """Nom court et stable, à recopier par l'utilisateur."""
        return sha256_hex({"domain": "trading-assistant/movement/v1", "key": self.key})[:16]
