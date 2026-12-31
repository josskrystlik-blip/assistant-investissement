"""Portefeuille dans PostgreSQL. Aucune ligne n'est modifiée ni supprimée."""

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Column,
    Connection,
    DateTime,
    Integer,
    MetaData,
    Numeric,
    Row,
    Table,
    Text,
    Uuid,
    func,
    insert,
    select,
)

from trading_assistant.portfolio.domain.control import ControlBalance
from trading_assistant.portfolio.domain.instrument import AssetClass, Instrument
from trading_assistant.portfolio.domain.ledger import Qualification
from trading_assistant.portfolio.domain.movement import Category, Movement
from trading_assistant.portfolio.ports import ImportBatch, PortfolioRecord
from trading_assistant.shared.errors import ImportRefusedError
from trading_assistant.shared.money import (
    MONEY_DIGITS,
    MONEY_SCALE,
    QUANTITY_DIGITS,
    QUANTITY_SCALE,
    Money,
    Quantity,
)

_LOCK_KEY = 7_201_002  # verrou consultatif réservé aux portefeuilles
_metadata = MetaData()
_instant = DateTime(timezone=True)
_money = Numeric(MONEY_DIGITS, MONEY_SCALE)
_quantity = Numeric(QUANTITY_DIGITS, QUANTITY_SCALE)


def _table(name: str, /, **columns: Any) -> Table:  # noqa: ANN401
    return Table(name, _metadata, *(Column(key, kind) for key, kind in columns.items()))


portfolio = _table("portfolio", id=Uuid, name=Text, kind=Text, source=Text, created_at=_instant)
instrument = _table("instrument", id=Uuid, asset_class=Text, symbol=Text, name=Text)
import_batch = _table(
    "import_batch",
    id=Uuid,
    portfolio_id=Uuid,
    file_digest=Text,
    format_version=Text,
    imported_at=_instant,
    row_count=Integer,
    new_count=Integer,
)
movement = _table(
    "movement",
    id=Uuid,
    portfolio_id=Uuid,
    batch_id=Uuid,
    external_id=Text,
    reference=Text,
    occurred_at=_instant,
    account=Text,
    category=Text,
    type=Text,
    instrument_id=Uuid,
    quantity=_quantity,
    price=_quantity,
    currency=Text,
    amount=_money,
    fee=_money,
    tax=_money,
    original_amount=_money,
    original_currency=Text,
    fx_rate=_quantity,
    cost_amount=_money,
    cost_currency=Text,
)
qualification = _table(
    "qualification",
    portfolio_id=Uuid,
    reference=Text,
    cost_amount=_money,
    cost_currency=Text,
    note=Text,
    recorded_at=_instant,
)
control_balance = _table(
    "control_balance",
    id=BigInteger,
    portfolio_id=Uuid,
    account=Text,
    as_of=_instant,
    recorded_at=_instant,
    cash=_money,
    currency=Text,
)
control_position = _table(
    "control_position", control_id=BigInteger, symbol=Text, quantity=_quantity
)


def _optional_money(amount: Decimal | None, currency: str | None) -> Money | None:
    return None if amount is None or currency is None else Money(amount, currency)


def _split_money(prefix: str, money: Money | None) -> dict[str, Decimal | str | None]:
    return {
        f"{prefix}_amount": money.amount if money else None,
        f"{prefix}_currency": money.currency if money else None,
    }


def _to_movement(row: Row[Any]) -> Movement:
    known = None
    if row.symbol is not None:
        known = Instrument(AssetClass(row.asset_class), row.symbol, row.instrument_name)
    return Movement(
        external_id=row.external_id,
        occurred_at=row.occurred_at,
        account=row.account,
        category=Category(row.category),
        type=row.type,
        instrument=known,
        quantity=Quantity(row.quantity),
        amount=Money(row.amount, row.currency),
        fee=Money(row.fee, row.currency),
        tax=Money(row.tax, row.currency),
        price=row.price,
        original=_optional_money(row.original_amount, row.original_currency),
        fx_rate=row.fx_rate,
        declared_cost=_optional_money(row.cost_amount, row.cost_currency),
    )


class PostgresPortfolioStore:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def lock(self) -> None:
        self._connection.execute(select(func.pg_advisory_xact_lock(_LOCK_KEY)))

    def find(self, name: str) -> PortfolioRecord | None:
        row = self._connection.execute(
            select(portfolio).where(portfolio.c.name == name, portfolio.c.kind == "REAL")
        ).one_or_none()
        return PortfolioRecord(str(row.id), row.name, row.source) if row else None

    def create(self, name: str, source: str, created_at: datetime) -> PortfolioRecord:
        identifier = uuid.uuid4()
        self._connection.execute(
            insert(portfolio).values(
                id=identifier, name=name, kind="REAL", source=source, created_at=created_at
            )
        )
        return PortfolioRecord(str(identifier), name, source)

    def movements(self, portfolio_id: str) -> Sequence[Movement]:
        rows = self._connection.execute(
            select(
                movement,
                instrument.c.asset_class,
                instrument.c.symbol,
                instrument.c.name.label("instrument_name"),
            )
            .join_from(
                movement, instrument, movement.c.instrument_id == instrument.c.id, isouter=True
            )
            .where(movement.c.portfolio_id == uuid.UUID(portfolio_id))
            .order_by(movement.c.occurred_at, movement.c.id)
        )
        return [_to_movement(row) for row in rows]

    def qualifications(self, portfolio_id: str) -> Sequence[Qualification]:
        rows = self._connection.execute(
            select(qualification).where(qualification.c.portfolio_id == uuid.UUID(portfolio_id))
        )
        return [
            Qualification(row.reference, _optional_money(row.cost_amount, row.cost_currency))
            for row in rows
        ]

    def controls(self, portfolio_id: str) -> Sequence[ControlBalance]:
        quantities: dict[int, dict[str, Quantity]] = defaultdict(dict)
        for row in self._connection.execute(
            select(control_position)
            .join_from(
                control_position,
                control_balance,
                control_position.c.control_id == control_balance.c.id,
            )
            .where(control_balance.c.portfolio_id == uuid.UUID(portfolio_id))
        ):
            quantities[row.control_id][row.symbol] = Quantity(row.quantity)
        rows = self._connection.execute(
            select(control_balance)
            .where(control_balance.c.portfolio_id == uuid.UUID(portfolio_id))
            .order_by(control_balance.c.as_of, control_balance.c.id)
        )
        return [
            ControlBalance(
                row.account, row.as_of, Money(row.cash, row.currency), quantities[row.id]
            )
            for row in rows
        ]

    def batches(self, portfolio_id: str) -> Sequence[ImportBatch]:
        rows = self._connection.execute(
            select(import_batch).where(import_batch.c.portfolio_id == uuid.UUID(portfolio_id))
        )
        return [
            ImportBatch(
                row.file_digest, row.format_version, row.imported_at, row.row_count, row.new_count
            )
            for row in rows
        ]

    def add_import(
        self, portfolio_id: str, batch: ImportBatch, movements: Sequence[Movement]
    ) -> None:
        batch_id = uuid.uuid4()
        self._connection.execute(
            insert(import_batch).values(
                id=batch_id,
                portfolio_id=uuid.UUID(portfolio_id),
                file_digest=batch.file_digest,
                format_version=batch.format_version,
                imported_at=batch.imported_at,
                row_count=batch.row_count,
                new_count=batch.new_count,
            )
        )
        if not movements:
            return
        instruments = self._instrument_ids(m.instrument for m in movements if m.instrument)
        self._connection.execute(
            insert(movement),
            [
                {
                    "id": uuid.uuid4(),
                    "portfolio_id": uuid.UUID(portfolio_id),
                    "batch_id": batch_id,
                    "external_id": m.external_id,
                    "reference": m.reference,
                    "occurred_at": m.occurred_at,
                    "account": m.account,
                    "category": m.category.value,
                    "type": m.type,
                    "instrument_id": instruments[m.instrument.symbol] if m.instrument else None,
                    "quantity": m.quantity.value,
                    "price": m.price,
                    "currency": m.amount.currency,
                    "amount": m.amount.amount,
                    "fee": m.fee.amount,
                    "tax": m.tax.amount,
                    "fx_rate": m.fx_rate,
                    **_split_money("original", m.original),
                    **_split_money("cost", m.declared_cost),
                }
                for m in movements
            ],
        )

    def add_instrument(self, instrument: Instrument) -> None:
        self._instrument_ids([instrument])

    def _instrument_ids(self, wanted: Iterable[Instrument]) -> dict[str, uuid.UUID]:
        found: dict[str, uuid.UUID] = {}
        classes: dict[str, str] = {}
        for row in self._connection.execute(select(instrument)):
            found[row.symbol], classes[row.symbol] = row.id, row.asset_class
        for item in wanted:
            if item.symbol not in found:
                found[item.symbol], classes[item.symbol] = uuid.uuid4(), item.asset_class.value
                self._connection.execute(
                    insert(instrument).values(
                        id=found[item.symbol],
                        asset_class=item.asset_class.value,
                        symbol=item.symbol,
                        name=item.name,
                    )
                )
            elif classes[item.symbol] != item.asset_class.value:
                raise ImportRefusedError(f"{item.symbol} : classe d'actif contradictoire")
        return found

    def add_qualification(
        self, portfolio_id: str, answer: Qualification, note: str, at: datetime
    ) -> None:
        self._connection.execute(
            insert(qualification).values(
                portfolio_id=uuid.UUID(portfolio_id),
                reference=answer.reference,
                note=note,
                recorded_at=at,
                **_split_money("cost", answer.cost),
            )
        )

    def add_control(self, portfolio_id: str, control: ControlBalance, at: datetime) -> None:
        identifier = self._connection.execute(
            insert(control_balance)
            .values(
                portfolio_id=uuid.UUID(portfolio_id),
                account=control.account,
                as_of=control.as_of,
                recorded_at=at,
                cash=control.cash.amount,
                currency=control.cash.currency,
            )
            .returning(control_balance.c.id)
        ).scalar_one()
        for symbol, quantity in control.quantities.items():
            self._connection.execute(
                insert(control_position).values(
                    control_id=identifier, symbol=symbol, quantity=quantity.value
                )
            )
