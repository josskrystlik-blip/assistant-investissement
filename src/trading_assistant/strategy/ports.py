"""Interfaces du module de stratégies."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from trading_assistant.market_data.domain.prices import PriceSeries
from trading_assistant.shared.canonical import JsonValue
from trading_assistant.strategy.domain.plan import Plan


@dataclass(frozen=True, slots=True)
class StoredPlan:
    id: str
    created_at: datetime
    plan: Plan


@dataclass(frozen=True, slots=True)
class Run:
    id: str
    plan_id: str
    engine: str
    data_digest: str
    report: Mapping[str, JsonValue]
    created_at: datetime


class StrategyStore(Protocol):
    def current_plan(self) -> StoredPlan | None: ...

    def add_plan(self, plan: Plan, digest: str, at: datetime) -> StoredPlan: ...

    def last_run(self) -> Run | None:
        """Dernier essai du plan en vigueur."""
        ...

    def run_count(self) -> int:
        """Tous plans confondus : chaque essai use un peu plus la période finale."""
        ...

    def add_run(self, run: Run) -> None: ...


class ReadsPrices(Protocol):
    def series(self, symbols: Sequence[str]) -> Mapping[str, PriceSeries]: ...
