"""SQLite-backed paper broker."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

from trade_commander.broker.models import (
    BrokerPosition,
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    PreTradeCheckResult,
)
from trade_commander.broker.safety import run_pre_trade_checks
from trade_commander.domain import RiskProfile
from trade_commander.storage import SQLiteStorage, sqlite_path_from_url


class PaperBrokerError(ValueError):
    """Raised when the paper broker cannot complete an operation."""


@dataclass(slots=True)
class PaperBroker:
    """Safe local paper broker with SQLite persistence."""

    storage: SQLiteStorage
    risk_profile: RiskProfile
    initial_cash: float = 100000.0
    decision_max_age_days: int = 5
    clock: Callable[[], datetime] = datetime.now

    def initialize(self) -> None:
        """Create broker tables and account row."""

        self.storage.initialize()
        now = _serialize_datetime(self.clock())
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS paper_broker_account (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    cash REAL NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS paper_broker_orders (
                    order_id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    order_type TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    price REAL,
                    stop_price REAL,
                    status TEXT NOT NULL,
                    decision_id INTEGER,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    filled_at TEXT,
                    filled_quantity REAL NOT NULL,
                    average_fill_price REAL,
                    realized_pnl REAL,
                    notes TEXT,
                    rejection_reason TEXT
                );

                CREATE TABLE IF NOT EXISTS paper_broker_fills (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    order_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    price REAL NOT NULL,
                    filled_at TEXT NOT NULL,
                    FOREIGN KEY (order_id) REFERENCES paper_broker_orders(order_id)
                );

                CREATE TABLE IF NOT EXISTS paper_broker_positions (
                    symbol TEXT PRIMARY KEY,
                    quantity REAL NOT NULL,
                    average_price REAL NOT NULL,
                    stop_price REAL,
                    realized_pnl REAL NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_paper_broker_orders_status
                    ON paper_broker_orders (status);
                """,
            )
            connection.execute(
                """
                INSERT OR IGNORE INTO paper_broker_account (id, cash, updated_at)
                VALUES (1, ?, ?)
                """,
                (self.initial_cash, now),
            )

    def get_positions(self) -> list[BrokerPosition]:
        """Return open paper broker positions."""

        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT symbol, quantity, average_price, stop_price, realized_pnl, updated_at
                FROM paper_broker_positions
                WHERE quantity != 0
                ORDER BY symbol ASC
                """,
            ).fetchall()
        return [_row_to_position(row) for row in rows]

    def get_cash(self) -> float:
        """Return available paper cash."""

        self.initialize()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT cash FROM paper_broker_account WHERE id = 1",
            ).fetchone()
        return float(row["cash"])

    def place_order(self, order: Order) -> Order:
        """Place a paper order after mandatory pre-trade checks."""

        self.initialize()
        now = self.clock()
        prepared = replace(
            order,
            order_id=order.order_id or f"paper-{uuid4().hex[:12]}",
            symbol=order.symbol.upper(),
            created_at=order.created_at or now,
            updated_at=now,
        )
        check = self.check_order(prepared, checked_at=now)
        if not check.accepted:
            rejected = replace(
                prepared,
                status=OrderStatus.REJECTED,
                updated_at=now,
                rejection_reason=_rejection_reason(check.violations),
            )
            self._insert_order(rejected)
            return rejected

        filled = replace(
            prepared,
            status=OrderStatus.FILLED,
            filled_at=now,
            filled_quantity=prepared.quantity,
            average_fill_price=prepared.price,
            updated_at=now,
        )
        realized_pnl = self._persist_filled_order(filled)
        return replace(filled, realized_pnl=realized_pnl)

    def check_order(
        self,
        order: Order,
        checked_at: datetime | None = None,
    ) -> PreTradeCheckResult:
        """Preview mandatory pre-trade checks without persisting the order."""

        self.initialize()
        now = checked_at or self.clock()
        prepared = replace(order, symbol=order.symbol.upper())
        decision = (
            self.storage.get_decision(prepared.decision_id)
            if prepared.decision_id is not None
            else None
        )
        return run_pre_trade_checks(
            order=prepared,
            cash=self.get_cash(),
            positions=self.get_positions(),
            risk_profile=self.risk_profile,
            daily_loss_amount=self._daily_loss_amount(now),
            decision=decision,
            checked_at=now,
            decision_max_age_days=self.decision_max_age_days,
        )

    def cancel_order(self, order_id: str) -> Order:
        """Cancel a pending paper order."""

        self.initialize()
        order = self.get_order(order_id)
        if order.status is OrderStatus.FILLED:
            raise PaperBrokerError(f"Filled order {order_id} cannot be cancelled.")
        if order.status is OrderStatus.REJECTED:
            raise PaperBrokerError(f"Rejected order {order_id} cannot be cancelled.")
        now = self.clock()
        cancelled = replace(order, status=OrderStatus.CANCELLED, updated_at=now)
        self._update_order_status(cancelled)
        return cancelled

    def get_order_status(self, order_id: str) -> OrderStatus:
        """Return one paper order status."""

        return self.get_order(order_id).status

    def get_order(self, order_id: str) -> Order:
        """Return one paper order."""

        self.initialize()
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT order_id, symbol, side, order_type, quantity, price, stop_price,
                       status, decision_id, created_at, updated_at, filled_at,
                       filled_quantity, average_fill_price, realized_pnl, notes,
                       rejection_reason
                FROM paper_broker_orders
                WHERE order_id = ?
                """,
                (order_id,),
            ).fetchone()
        if row is None:
            raise PaperBrokerError(f"No paper broker order found for id {order_id}.")
        return _row_to_order(row)

    def list_orders(self) -> list[Order]:
        """Return paper broker orders newest first."""

        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT order_id, symbol, side, order_type, quantity, price, stop_price,
                       status, decision_id, created_at, updated_at, filled_at,
                       filled_quantity, average_fill_price, realized_pnl, notes,
                       rejection_reason
                FROM paper_broker_orders
                ORDER BY created_at DESC, order_id DESC
                """,
            ).fetchall()
        return [_row_to_order(row) for row in rows]

    def list_fills(self) -> list[Fill]:
        """Return paper broker fills."""

        self.initialize()
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT order_id, symbol, side, quantity, price, filled_at
                FROM paper_broker_fills
                ORDER BY filled_at DESC, id DESC
                """,
            ).fetchall()
        return [_row_to_fill(row) for row in rows]

    def _persist_filled_order(self, order: Order) -> float:
        if order.price is None:
            raise PaperBrokerError("Filled paper order requires a fill price.")

        with self._connect() as connection:
            self._insert_order_with_connection(connection, order)
            realized_pnl = self._apply_fill(connection, order)
            connection.execute(
                """
                UPDATE paper_broker_orders
                SET realized_pnl = ?
                WHERE order_id = ?
                """,
                (realized_pnl, order.order_id),
            )
        return realized_pnl

    def _apply_fill(self, connection: sqlite3.Connection, order: Order) -> float:
        if order.order_id is None or order.price is None or order.filled_at is None:
            raise PaperBrokerError("Paper fill requires order id, price, and fill time.")

        connection.execute(
            """
            INSERT INTO paper_broker_fills (
                order_id, symbol, side, quantity, price, filled_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                order.order_id,
                order.symbol,
                order.side.value,
                order.quantity,
                order.price,
                _serialize_datetime(order.filled_at),
            ),
        )

        realized_pnl = self._update_position_for_fill(connection, order)
        cash_delta = (
            -order.quantity * order.price
            if order.side is OrderSide.BUY
            else order.quantity * order.price
        )
        connection.execute(
            """
            UPDATE paper_broker_account
            SET cash = cash + ?,
                updated_at = ?
            WHERE id = 1
            """,
            (cash_delta, _serialize_datetime(order.filled_at)),
        )
        return realized_pnl

    def _update_position_for_fill(
        self,
        connection: sqlite3.Connection,
        order: Order,
    ) -> float:
        if order.price is None or order.filled_at is None:
            raise PaperBrokerError("Paper position update requires fill price and time.")

        row = connection.execute(
            """
            SELECT symbol, quantity, average_price, stop_price, realized_pnl, updated_at
            FROM paper_broker_positions
            WHERE symbol = ?
            """,
            (order.symbol,),
        ).fetchone()
        current = _row_to_position(row) if row is not None else None
        realized_pnl = 0.0
        if order.side is OrderSide.BUY:
            old_quantity = current.quantity if current else 0.0
            old_average = current.average_price if current else 0.0
            new_quantity = old_quantity + order.quantity
            new_average = (
                (old_quantity * old_average + order.quantity * order.price) / new_quantity
                if new_quantity
                else 0.0
            )
            new_stop = order.stop_price if order.stop_price is not None else (
                current.stop_price if current else None
            )
            total_realized = current.realized_pnl if current else 0.0
        else:
            if current is None:
                raise PaperBrokerError("Cannot sell without an existing paper position.")
            realized_pnl = (order.price - current.average_price) * order.quantity
            new_quantity = current.quantity - order.quantity
            new_average = current.average_price if new_quantity else 0.0
            new_stop = current.stop_price if new_quantity else None
            total_realized = current.realized_pnl + realized_pnl

        connection.execute(
            """
            INSERT INTO paper_broker_positions (
                symbol, quantity, average_price, stop_price, realized_pnl, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                quantity = excluded.quantity,
                average_price = excluded.average_price,
                stop_price = excluded.stop_price,
                realized_pnl = excluded.realized_pnl,
                updated_at = excluded.updated_at
            """,
            (
                order.symbol,
                round(new_quantity, 6),
                round(new_average, 6),
                new_stop,
                round(total_realized, 2),
                _serialize_datetime(order.filled_at),
            ),
        )
        return round(realized_pnl, 2)

    def _daily_loss_amount(self, now: datetime) -> float:
        start = datetime.combine(now.date(), time.min)
        end = start + timedelta(days=1)
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT COALESCE(SUM(CASE WHEN realized_pnl < 0 THEN -realized_pnl ELSE 0 END), 0)
                FROM paper_broker_orders
                WHERE status = ?
                  AND filled_at >= ?
                  AND filled_at < ?
                """,
                (
                    OrderStatus.FILLED.value,
                    _serialize_datetime(start),
                    _serialize_datetime(end),
                ),
            ).fetchone()
        return float(row[0])

    def _insert_order(self, order: Order) -> None:
        with self._connect() as connection:
            self._insert_order_with_connection(connection, order)

    def _insert_order_with_connection(self, connection: sqlite3.Connection, order: Order) -> None:
        if order.order_id is None:
            raise PaperBrokerError("Paper order id is required before persistence.")
        created_at = order.created_at or self.clock()
        updated_at = order.updated_at or created_at
        connection.execute(
            """
            INSERT INTO paper_broker_orders (
                order_id, symbol, side, order_type, quantity, price, stop_price,
                status, decision_id, created_at, updated_at, filled_at, filled_quantity,
                average_fill_price, realized_pnl, notes, rejection_reason
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                order.order_id,
                order.symbol.upper(),
                order.side.value,
                order.order_type.value,
                order.quantity,
                order.price,
                order.stop_price,
                order.status.value,
                order.decision_id,
                _serialize_datetime(created_at),
                _serialize_datetime(updated_at),
                _serialize_optional_datetime(order.filled_at),
                order.filled_quantity,
                order.average_fill_price,
                order.realized_pnl,
                order.notes,
                order.rejection_reason,
            ),
        )

    def _update_order_status(self, order: Order) -> None:
        if order.order_id is None:
            raise PaperBrokerError("Paper order id is required before update.")
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE paper_broker_orders
                SET status = ?,
                    updated_at = ?
                WHERE order_id = ?
                """,
                (
                    order.status.value,
                    _serialize_datetime(order.updated_at or self.clock()),
                    order.order_id,
                ),
            )

    def _connect(self) -> sqlite3.Connection:
        path = sqlite_path_from_url(self.storage.database_url)
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        return connection


def _row_to_order(row: sqlite3.Row) -> Order:
    from trade_commander.broker.models import OrderType

    return Order(
        order_id=str(row["order_id"]),
        symbol=str(row["symbol"]),
        side=OrderSide(str(row["side"])),
        order_type=OrderType(str(row["order_type"])),
        quantity=float(row["quantity"]),
        price=_optional_float(row["price"]),
        stop_price=_optional_float(row["stop_price"]),
        status=OrderStatus(str(row["status"])),
        decision_id=_optional_int(row["decision_id"]),
        created_at=datetime.fromisoformat(str(row["created_at"])),
        updated_at=datetime.fromisoformat(str(row["updated_at"])),
        filled_at=_optional_datetime(row["filled_at"]),
        filled_quantity=float(row["filled_quantity"]),
        average_fill_price=_optional_float(row["average_fill_price"]),
        realized_pnl=_optional_float(row["realized_pnl"]),
        notes=str(row["notes"]) if row["notes"] is not None else None,
        rejection_reason=str(row["rejection_reason"])
        if row["rejection_reason"] is not None
        else None,
    )


def _row_to_position(row: sqlite3.Row) -> BrokerPosition:
    return BrokerPosition(
        symbol=str(row["symbol"]),
        quantity=float(row["quantity"]),
        average_price=float(row["average_price"]),
        stop_price=_optional_float(row["stop_price"]),
        realized_pnl=float(row["realized_pnl"]),
        updated_at=datetime.fromisoformat(str(row["updated_at"])),
    )


def _row_to_fill(row: sqlite3.Row) -> Fill:
    return Fill(
        order_id=str(row["order_id"]),
        symbol=str(row["symbol"]),
        side=OrderSide(str(row["side"])),
        quantity=float(row["quantity"]),
        price=float(row["price"]),
        filled_at=datetime.fromisoformat(str(row["filled_at"])),
    )


def _rejection_reason(violations: list[object]) -> str:
    reasons = [str(getattr(violation, "message", violation)) for violation in violations]
    return " | ".join(reasons)


def _serialize_datetime(value: datetime) -> str:
    return value.isoformat()


def _serialize_optional_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    return _serialize_datetime(value)


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    return float(value)


def _optional_int(value: object) -> int | None:
    if value is None:
        return None
    return int(value)


def _optional_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(str(value))
