"""Cas d'usage du portefeuille. Chaque écriture et son audit partagent la même transaction."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from trading_assistant.audit.application.service import AuditLog
from trading_assistant.portfolio.domain.control import (
    Blocker,
    ControlBalance,
    Discrepancy,
    blockers,
    compare,
)
from trading_assistant.portfolio.domain.instrument import Instrument
from trading_assistant.portfolio.domain.ledger import (
    IssueCode,
    Qualification,
    Snapshot,
    rebuild,
)
from trading_assistant.portfolio.domain.movement import Movement
from trading_assistant.portfolio.ports import (
    ImportBatch,
    PortfolioRecord,
    PortfolioStore,
    ReadsTransactions,
)
from trading_assistant.shared.canonical import sha256_bytes
from trading_assistant.shared.clock import Clock
from trading_assistant.shared.errors import ImportRefusedError, PortfolioError
from trading_assistant.shared.money import Money

_CLOCK_TOLERANCE = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class ImportResult:
    already_imported: bool
    row_count: int
    new_count: int
    # Mouvements déjà en base, dans la période du fichier, mais absents de celui-ci.
    missing_references: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PortfolioView:
    portfolio: PortfolioRecord
    snapshot: Snapshot
    blockers: tuple[Blocker, ...]
    last_import_at: datetime | None
    last_movement_at: datetime | None
    accounts: tuple[str, ...]


class PortfolioService:
    def __init__(self, store: PortfolioStore, audit: AuditLog, clock: Clock, actor: str) -> None:
        self._store = store
        self._audit = audit
        self._clock = clock
        self._actor = actor

    def _get(self, name: str) -> PortfolioRecord:
        portfolio = self._store.find(name)
        if portfolio is None:
            raise PortfolioError("portefeuille inconnu")
        return portfolio

    def exists(self, name: str) -> bool:
        return self._store.find(name) is not None

    def create(self, name: str, source: str) -> PortfolioRecord:
        self._store.lock()
        if not name or not name.isprintable():
            raise PortfolioError("nom de portefeuille invalide")
        if self._store.find(name) is not None:
            raise PortfolioError("ce portefeuille existe déjà")
        portfolio = self._store.create(name, source, self._clock.now())
        self._audit.record(
            self._actor, "PORTFOLIO_CREATED", {"portfolio": portfolio.id, "source": source}
        )
        return portfolio

    def import_file(self, name: str, adapter: ReadsTransactions, content: bytes) -> ImportResult:
        """Importe tout le fichier ou rien. Réimporter les mêmes transactions ne change rien."""
        self._store.lock()
        portfolio = self._get(name)
        if adapter.format_version != portfolio.source:
            raise ImportRefusedError(f"ce portefeuille n'accepte que {portfolio.source}")
        digest = sha256_bytes(content)
        for batch in self._store.batches(portfolio.id):
            if batch.file_digest == digest:
                return ImportResult(True, batch.row_count, 0, ())
        now = self._clock.now()
        received = adapter.read_transactions(content)
        if max(m.occurred_at for m in received) > now + _CLOCK_TOLERANCE:
            raise ImportRefusedError("transaction datée du futur")
        known = {movement.key: movement for movement in self._store.movements(portfolio.id)}
        added = [movement for movement in received if movement.key not in known]
        for movement in received:
            if known.get(movement.key, movement) != movement:
                raise ImportRefusedError(
                    f"la transaction {movement.reference} diffère de celle déjà enregistrée"
                )
        # Un historique incohérent est refusé avant toute écriture.
        rebuild([*known.values(), *added])
        new_batch = ImportBatch(digest, adapter.format_version, now, len(received), len(added))
        self._store.add_import(portfolio.id, new_batch, added)
        missing = _missing(received, list(known.values()))
        self._audit.record(
            self._actor,
            "TRANSACTIONS_IMPORTED",
            {
                "portfolio": portfolio.id,
                "file_digest": digest,
                "format": adapter.format_version,
                "rows": len(received),
                "new": len(added),
                "missing": list(missing),
            },
        )
        return ImportResult(False, len(received), len(added), missing)

    def add_instrument(self, instrument: Instrument) -> None:
        """Fait connaître un instrument jamais détenu, pour pouvoir suivre son cours."""
        self._store.lock()
        self._store.add_instrument(instrument)
        self._audit.record(
            self._actor,
            "INSTRUMENT_ADDED",
            {"symbol": instrument.symbol, "asset_class": instrument.asset_class.value},
        )

    def view(self, name: str) -> PortfolioView:
        portfolio = self._get(name)
        movements = self._store.movements(portfolio.id)
        answers = self._store.qualifications(portfolio.id)
        batches = self._store.batches(portfolio.id)
        return PortfolioView(
            portfolio=portfolio,
            snapshot=rebuild(movements, answers),
            blockers=blockers(movements, answers, self._store.controls(portfolio.id)),
            last_import_at=max((batch.imported_at for batch in batches), default=None),
            last_movement_at=max((m.occurred_at for m in movements), default=None),
            accounts=tuple(sorted({m.account for m in movements})),
        )

    def qualify(self, name: str, reference: str, cost: Money | None, note: str) -> None:
        """Enregistre la réponse de l'utilisateur à un point ouvert. Elle est définitive."""
        self._store.lock()
        portfolio = self._get(name)
        snapshot = rebuild(
            self._store.movements(portfolio.id), self._store.qualifications(portfolio.id)
        )
        issue = next((i for i in snapshot.issues if i.movement.reference == reference), None)
        if issue is None:
            raise PortfolioError("aucun point ouvert avec cette référence")
        needs_cost = issue.code is IssueCode.COST_UNKNOWN
        if needs_cost and cost is None:
            raise PortfolioError("coût total requis, 0 compris")
        if not needs_cost and cost is not None:
            raise PortfolioError("ce point se confirme sans coût")
        if cost is not None and cost.amount < 0:
            raise PortfolioError("coût négatif")
        self._store.add_qualification(
            portfolio.id, Qualification(reference, cost), note, self._clock.now()
        )
        self._audit.record(
            self._actor,
            "MOVEMENT_QUALIFIED",
            {
                "portfolio": portfolio.id,
                "movement": reference,
                "issue": issue.code.value,
                "cost": None if cost is None else str(cost),
            },
        )

    def record_control(self, name: str, control: ControlBalance) -> Sequence[Discrepancy]:
        """Enregistre les valeurs lues dans l'application et rend les écarts."""
        self._store.lock()
        portfolio = self._get(name)
        now = self._clock.now()
        if control.as_of > now + _CLOCK_TOLERANCE:
            raise PortfolioError("contrôle daté du futur")
        own = [m for m in self._store.movements(portfolio.id) if m.account == control.account]
        if not own:
            raise PortfolioError("aucun mouvement sur ce compte")
        self._store.add_control(portfolio.id, control, now)
        found = compare(control, own)
        self._audit.record(
            self._actor,
            "CONTROL_RECORDED",
            {
                "portfolio": portfolio.id,
                "account": control.account,
                "discrepancies": [discrepancy.subject for discrepancy in found],
            },
        )
        return found


def _missing(received: Sequence[Movement], known: Sequence[Movement]) -> tuple[str, ...]:
    keys = {movement.key for movement in received}
    instants = [movement.occurred_at for movement in received]
    first, last = min(instants), max(instants)
    return tuple(m.reference for m in known if first <= m.occurred_at <= last and m.key not in keys)
