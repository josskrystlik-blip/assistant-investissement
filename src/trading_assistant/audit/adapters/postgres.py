"""Journal d'audit dans PostgreSQL."""

from collections.abc import Generator

from sqlalchemy import (
    BigInteger,
    Column,
    Connection,
    DateTime,
    MetaData,
    Table,
    Text,
    func,
    insert,
    select,
)
from sqlalchemy.dialects.postgresql import JSONB

from trading_assistant.audit.domain.chain import GENESIS, AuditEntry, ChainHead

_LOCK_KEY = 7_201_001  # verrou consultatif réservé au journal

audit_log = Table(
    "audit_log",
    MetaData(),
    Column("sequence", BigInteger, primary_key=True, autoincrement=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("actor", Text, nullable=False),
    Column("action", Text, nullable=False),
    Column("payload", JSONB(none_as_null=False), nullable=False),
    Column("previous_hash", Text, nullable=False),
    Column("entry_hash", Text, nullable=False),
)


class PostgresAuditStore:
    """La transaction appartient à l'appelant : l'audit est validé avec l'action qu'il décrit."""

    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def lock_head(self) -> ChainHead:
        self._connection.execute(select(func.pg_advisory_xact_lock(_LOCK_KEY)))
        row = self._connection.execute(
            select(audit_log.c.sequence, audit_log.c.entry_hash)
            .order_by(audit_log.c.sequence.desc())
            .limit(1)
        ).one_or_none()
        return ChainHead(row.sequence, row.entry_hash) if row else GENESIS

    def insert(self, entry: AuditEntry) -> None:
        self._connection.execute(
            insert(audit_log).values(
                sequence=entry.sequence,
                occurred_at=entry.occurred_at,
                actor=entry.actor,
                action=entry.action,
                payload=entry.payload,
                previous_hash=entry.previous_hash,
                entry_hash=entry.entry_hash,
            )
        )

    def entries(self) -> Generator[AuditEntry]:
        with self._connection.execute(
            select(audit_log).order_by(audit_log.c.sequence),
            execution_options={"yield_per": 1000},
        ) as rows:
            for row in rows:
                yield AuditEntry(
                    row.sequence,
                    row.occurred_at,
                    row.actor,
                    row.action,
                    row.payload,
                    row.previous_hash,
                    row.entry_hash,
                )
