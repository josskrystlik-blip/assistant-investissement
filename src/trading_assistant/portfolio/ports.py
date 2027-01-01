"""Interfaces du portefeuille avec l'extérieur, séparées par capacité.

Un adaptateur n'a que les méthodes des capacités qu'il déclare. Il n'existe volontairement aucune
capacité d'exécution réelle, même déclarée absente.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from trading_assistant.portfolio.domain.control import ControlBalance
from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument
from trading_assistant.portfolio.domain.ledger import Qualification
from trading_assistant.portfolio.domain.market import PriceHistory
from trading_assistant.portfolio.domain.movement import Movement


class Capability(StrEnum):
    READ_TRANSACTIONS = "READ_TRANSACTIONS"
    SIMULATE_EXECUTION = "SIMULATE_EXECUTION"


class Origin(StrEnum):
    OFFICIAL = "OFFICIAL"
    MANUAL = "MANUAL"
    SIMULATED = "SIMULATED"


@dataclass(frozen=True, slots=True)
class CapabilityDetail:
    origin: Origin
    freshness: str
    asset_classes: frozenset[AssetClass]


class BrokerAdapter(Protocol):
    @property
    def format_version(self) -> str: ...

    def capabilities(self) -> Mapping[Capability, CapabilityDetail]: ...


class ReadsTransactions(BrokerAdapter, Protocol):
    def read_transactions(self, content: bytes) -> Sequence[Movement]:
        """Lit tout le fichier ou lève `ImportRefusedError`."""
        ...


@dataclass(frozen=True, slots=True)
class PortfolioRecord:
    id: str
    name: str
    source: str  # format admis : un portefeuille ne mélange pas deux sources


@dataclass(frozen=True, slots=True)
class ImportBatch:
    file_digest: str
    format_version: str
    imported_at: datetime
    row_count: int
    new_count: int


class ReadsPrices(Protocol):
    def histories(self, symbols: Sequence[str], today: date) -> Mapping[str, PriceHistory]:
        """Séries des seuls instruments dont la cotation est confirmée."""
        ...


class ReadsPortfolio(Protocol):
    """Lecture d'un portefeuille, réel ou simulé."""

    def find(self, name: str) -> PortfolioRecord | None: ...
    def movements(self, portfolio_id: str) -> Sequence[Movement]: ...
    def qualifications(self, portfolio_id: str) -> Sequence[Qualification]: ...
    def controls(self, portfolio_id: str) -> Sequence[ControlBalance]: ...
    def batches(self, portfolio_id: str) -> Sequence[ImportBatch]: ...


class PortfolioStore(ReadsPortfolio, Protocol):
    """Stockage dans la transaction de l'appelant."""

    def lock(self) -> None:
        """Empêche toute autre écriture de portefeuille jusqu'à la fin de la transaction."""
        ...

    def create(self, name: str, source: str, created_at: datetime) -> PortfolioRecord: ...
    def add_import(
        self, portfolio_id: str, batch: ImportBatch, movements: Sequence[Movement]
    ) -> None: ...
    def add_qualification(
        self, portfolio_id: str, answer: Qualification, note: str, at: datetime
    ) -> None: ...
    def add_instrument(self, instrument: Instrument) -> None: ...
    def add_control(self, portfolio_id: str, control: ControlBalance, at: datetime) -> None: ...
