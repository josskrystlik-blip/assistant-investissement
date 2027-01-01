"""Interfaces du module de décision."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Protocol

from trading_assistant.decision.domain.proposal import (
    Event,
    Justification,
    Proposal,
    ProposalRecord,
)
from trading_assistant.risk.domain.operation import Mode, Operation, Side
from trading_assistant.risk.domain.profile import RiskProfile
from trading_assistant.risk.domain.rules import Facts, RuleResult, Verdict


@dataclass(frozen=True, slots=True)
class Target:
    """Portefeuille et instrument visés, tels que la base les connaît."""

    portfolio_id: str
    asset_class: str


@dataclass(frozen=True, slots=True)
class OrderRequest:
    """Demande d'un agent ou de l'utilisateur, avant tout contrôle."""

    portfolio: str
    account: str
    mode: Mode
    side: Side
    symbol: str
    quantity: str
    limit_price: str
    max_amount: str
    estimated_costs: str
    valid_minutes: int
    justification: Justification
    supersedes_id: str | None = None


@dataclass(frozen=True, slots=True)
class WeightRequest:
    """Demande d'un agent qui ne connaît pas les montants : le code calcule la quantité."""

    portfolio: str
    account: str
    mode: Mode
    side: Side
    symbol: str
    target_weight: Decimal
    limit_price: str
    valid_minutes: int
    justification: Justification
    supersedes_id: str | None = None


@dataclass(frozen=True, slots=True)
class Subject:
    """Ce que les faits décrivent : un actif, dans un compte, en réel ou en simulation."""

    portfolio_id: str
    mode: Mode
    account: str
    symbol: str


@dataclass(frozen=True, slots=True)
class StoredVerdict:
    profile_version: int
    evaluated_at: datetime
    accepted: bool
    results: tuple[RuleResult, ...]


class GathersFacts(Protocol):
    def gather(self, subject: Subject, pending: Sequence[Operation], now: datetime) -> Facts: ...


class ProposalStore(Protocol):
    """Stockage dans la transaction de l'appelant."""

    def lock(self) -> None:
        """Empêche deux propositions simultanées de passer chacune sans voir l'autre."""
        ...

    def is_halted(self) -> bool: ...
    def target(self, portfolio: str, symbol: str) -> Target: ...
    def add(self, proposal: Proposal) -> None: ...
    def add_event(self, proposal_id: str, sequence: int, event: Event) -> None: ...
    def add_verdict(
        self, proposal_id: str, profile: RiskProfile, verdict: Verdict, at: datetime
    ) -> None: ...
    def get(self, proposal_id: str) -> ProposalRecord:
        """Relit la proposition et refuse un contenu qui ne correspond plus à son empreinte."""
        ...

    def open(self) -> Sequence[ProposalRecord]: ...
    def unsettled(self, portfolio_id: str) -> Sequence[ProposalRecord]:
        """Ordres réels déclarés, mais pas encore retrouvés dans l'export."""
        ...

    def recent(self, limit: int) -> Sequence[ProposalRecord]: ...
    def verdicts(self, proposal_id: str) -> Sequence[StoredVerdict]: ...
