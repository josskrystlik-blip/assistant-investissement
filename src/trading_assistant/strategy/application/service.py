"""Enregistrer un plan et l'essayer sur les cours reçus. Rien ici ne propose ni ne passe d'ordre."""

import uuid

from trading_assistant.audit.application.service import AuditLog
from trading_assistant.shared.canonical import sha256_hex
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import StrategyError
from trading_assistant.strategy.domain.engine import VERSION
from trading_assistant.strategy.domain.evaluation import as_json, evaluate
from trading_assistant.strategy.domain.plan import Plan
from trading_assistant.strategy.ports import ReadsPrices, Run, StoredPlan, StrategyStore


class StrategyService:
    def __init__(
        self, store: StrategyStore, prices: ReadsPrices, audit: AuditLog, clock: Clock, actor: str
    ) -> None:
        self._store = store
        self._prices = prices
        self._audit = audit
        self._clock = clock
        self._actor = actor

    def current(self) -> StoredPlan:
        found = self._store.current_plan()
        if found is None:
            raise StrategyError("aucune stratégie enregistrée")
        return found

    def record(self, plan: Plan) -> StoredPlan:
        """Remplace le plan précédent, qui reste en base avec ses essais."""
        unknown = set(plan.symbols) - set(self._prices.series(plan.symbols))
        if unknown:
            raise StrategyError("cotation non confirmée : " + ", ".join(sorted(unknown)))
        digest = sha256_hex(plan.document)
        stored = self._store.add_plan(plan, digest, self._clock.now())
        self._audit.record(
            self._actor, "STRATEGY_PLAN_RECORDED", {"plan_id": stored.id, "digest": digest}
        )
        return stored

    def backtest(self) -> Run:
        stored = self.current()
        series = self._prices.series(stored.plan.symbols)
        report = as_json(evaluate(stored.plan, series))
        data = {symbol: [bar.as_json() for bar in series[symbol].bars] for symbol in series}
        run = Run(
            str(uuid.uuid4()), stored.id, VERSION, sha256_hex(data), report, self._clock.now()
        )
        self._store.add_run(run)
        self._audit.record(
            self._actor,
            "BACKTEST_RECORDED",
            {"run_id": run.id, "plan_id": run.plan_id, "digest": sha256_hex(report)},
        )
        return run
