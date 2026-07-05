"""SQLite storage for assets and candles."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

from trade_commander.domain import Asset, AssetType, Candle, CandleInterval, DataSource

if TYPE_CHECKING:
    from trade_commander.backtesting import BacktestTrade
    from trade_commander.domain import TradeDecision
    from trade_commander.tracking import (
        DecisionOutcome,
        PaperTrade,
        PaperTradeStatus,
        SavedDecision,
        SignalOutcome,
    )


class SQLiteStorageError(ValueError):
    """Raised when SQLite storage cannot be configured or used."""


@dataclass(frozen=True, slots=True)
class SQLiteStorage:
    """SQLite-backed repository for market data."""

    database_url: str

    @classmethod
    def from_path(cls, path: Path) -> SQLiteStorage:
        """Create storage from a filesystem path."""

        return cls(f"sqlite:///{path}")

    def initialize(self) -> None:
        """Create required tables and indexes if they do not exist."""

        with self._connect() as connection:
            connection.executescript(
                """
                PRAGMA foreign_keys = ON;

                CREATE TABLE IF NOT EXISTS assets (
                    symbol TEXT PRIMARY KEY,
                    exchange TEXT NOT NULL,
                    asset_type TEXT NOT NULL,
                    currency TEXT NOT NULL,
                    name TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS candles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    interval TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    open TEXT NOT NULL,
                    high TEXT NOT NULL,
                    low TEXT NOT NULL,
                    close TEXT NOT NULL,
                    volume INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (symbol) REFERENCES assets(symbol),
                    UNIQUE (symbol, interval, timestamp)
                );

                CREATE INDEX IF NOT EXISTS idx_candles_symbol_interval_timestamp
                    ON candles (symbol, interval, timestamp DESC);

                CREATE TABLE IF NOT EXISTS backtest_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    signal_date TEXT NOT NULL,
                    entry_date TEXT NOT NULL,
                    exit_date TEXT NOT NULL,
                    entry REAL NOT NULL,
                    exit REAL NOT NULL,
                    stop REAL NOT NULL,
                    target REAL NOT NULL,
                    quantity REAL NOT NULL,
                    pnl REAL NOT NULL,
                    pnl_pct REAL NOT NULL,
                    r_multiple REAL NOT NULL,
                    exit_reason TEXT NOT NULL,
                    holding_bars INTEGER NOT NULL,
                    transaction_cost REAL NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_backtest_trades_run_id
                    ON backtest_trades (run_id);

                CREATE TABLE IF NOT EXISTS decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    as_of_date TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    score REAL NOT NULL,
                    entry_trigger REAL,
                    stop_loss REAL,
                    target_1 REAL,
                    target_2 REAL,
                    invalidation REAL,
                    raw_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_decisions_symbol_as_of_date
                    ON decisions (symbol, as_of_date DESC);

                CREATE TABLE IF NOT EXISTS signal_outcomes (
                    decision_id INTEGER PRIMARY KEY,
                    outcome_1d REAL,
                    outcome_5d REAL,
                    outcome_10d REAL,
                    max_favorable_excursion REAL,
                    max_adverse_excursion REAL,
                    target_1_hit INTEGER NOT NULL,
                    target_2_hit INTEGER NOT NULL,
                    stop_hit INTEGER NOT NULL,
                    invalidated INTEGER NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (decision_id) REFERENCES decisions(id)
                );

                CREATE TABLE IF NOT EXISTS paper_trades (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    decision_id INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    entry_date TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    quantity REAL NOT NULL,
                    stop_loss REAL,
                    target_1 REAL,
                    target_2 REAL,
                    exit_date TEXT,
                    exit_price REAL,
                    exit_reason TEXT,
                    realized_pnl REAL,
                    realized_r REAL,
                    notes TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (decision_id) REFERENCES decisions(id)
                );

                CREATE INDEX IF NOT EXISTS idx_paper_trades_status
                    ON paper_trades (status);
                """,
            )

    def upsert_asset(self, asset: Asset) -> None:
        """Insert or update an asset."""

        now = _utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO assets (
                    symbol, exchange, asset_type, currency, name, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    exchange = excluded.exchange,
                    asset_type = excluded.asset_type,
                    currency = excluded.currency,
                    name = excluded.name,
                    updated_at = excluded.updated_at
                """,
                (
                    asset.symbol.upper(),
                    asset.exchange,
                    asset.asset_type.value,
                    asset.currency,
                    asset.name,
                    now,
                    now,
                ),
            )

    def upsert_candles(self, candles: Sequence[Candle]) -> int:
        """Insert or update candles using symbol/interval/timestamp as the identity."""

        if not candles:
            return 0

        now = _utc_now()
        with self._connect() as connection:
            for candle in candles:
                self._upsert_asset_for_candle(connection, candle, now)

            connection.executemany(
                """
                INSERT INTO candles (
                    symbol, interval, timestamp, open, high, low, close, volume, source,
                    created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol, interval, timestamp) DO UPDATE SET
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    volume = excluded.volume,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                [
                    (
                        candle.asset_symbol.upper(),
                        candle.interval.value,
                        _serialize_datetime(candle.timestamp),
                        _serialize_decimal(candle.open),
                        _serialize_decimal(candle.high),
                        _serialize_decimal(candle.low),
                        _serialize_decimal(candle.close),
                        candle.volume,
                        candle.source.value,
                        now,
                        now,
                    )
                    for candle in candles
                ],
            )

        return len(candles)

    def get_candles(
        self,
        symbol: str,
        interval: CandleInterval,
        limit: int,
    ) -> list[Candle]:
        """Return latest candles for a symbol and interval."""

        if limit <= 0:
            return []

        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT symbol, interval, timestamp, open, high, low, close, volume, source
                FROM candles
                WHERE symbol = ? AND interval = ?
                ORDER BY timestamp DESC
                LIMIT ?
                """,
                (symbol.upper(), interval.value, limit),
            ).fetchall()

        return [_row_to_candle(row) for row in rows]

    def list_candles(
        self,
        symbol: str,
        interval: CandleInterval,
        limit: int | None = None,
    ) -> list[Candle]:
        """Return candles in chronological order for calculations."""

        params: list[str | int] = [symbol.upper(), interval.value]
        limit_clause = ""
        if limit is not None:
            if limit <= 0:
                return []
            limit_clause = "LIMIT ?"
            params.append(limit)

        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT symbol, interval, timestamp, open, high, low, close, volume, source
                FROM candles
                WHERE symbol = ? AND interval = ?
                ORDER BY timestamp ASC
                {limit_clause}
                """,
                params,
            ).fetchall()

        return [_row_to_candle(row) for row in rows]

    def count_candles(self, symbol: str, interval: CandleInterval) -> int:
        """Count candles for a symbol and interval."""

        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*)
                FROM candles
                WHERE symbol = ? AND interval = ?
                """,
                (symbol.upper(), interval.value),
            ).fetchone()

        return int(row[0])

    def save_backtest_trades(self, trades: Sequence[BacktestTrade]) -> int:
        """Replace stored backtest trades for their run IDs."""

        if not trades:
            return 0

        now = _utc_now()
        run_ids = sorted({trade.run_id for trade in trades})
        with self._connect() as connection:
            for run_id in run_ids:
                connection.execute("DELETE FROM backtest_trades WHERE run_id = ?", (run_id,))

            connection.executemany(
                """
                INSERT INTO backtest_trades (
                    run_id, symbol, strategy, direction, signal_date, entry_date, exit_date,
                    entry, exit, stop, target, quantity, pnl, pnl_pct, r_multiple,
                    exit_reason, holding_bars, transaction_cost, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        trade.run_id,
                        trade.symbol,
                        trade.strategy,
                        trade.direction.value,
                        _serialize_datetime(trade.signal_date),
                        _serialize_datetime(trade.entry_date),
                        _serialize_datetime(trade.exit_date),
                        trade.entry,
                        trade.exit,
                        trade.stop,
                        trade.target,
                        trade.quantity,
                        trade.pnl,
                        trade.pnl_pct,
                        trade.r_multiple,
                        trade.exit_reason.value,
                        trade.holding_bars,
                        trade.transaction_cost,
                        now,
                    )
                    for trade in trades
                ],
            )

        return len(trades)

    def save_decisions(self, decisions: Sequence[TradeDecision]) -> list[int]:
        """Persist generated decision snapshots and return their IDs."""

        if not decisions:
            return []

        from trade_commander.tracking import trade_decision_to_json

        ids: list[int] = []
        now = _utc_now()
        with self._connect() as connection:
            for decision in decisions:
                as_of_date = decision.as_of_date or decision.created_at
                cursor = connection.execute(
                    """
                    INSERT INTO decisions (
                        symbol, as_of_date, decision, score, entry_trigger, stop_loss,
                        target_1, target_2, invalidation, raw_json, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        decision.symbol.upper(),
                        _serialize_datetime(as_of_date),
                        decision.decision.value,
                        decision.score,
                        decision.entry_trigger,
                        decision.stop_loss,
                        decision.target_1,
                        decision.target_2,
                        decision.invalidation,
                        trade_decision_to_json(decision),
                        now,
                    ),
                )
                ids.append(int(cursor.lastrowid))

        return ids

    def list_decisions(self) -> list[SavedDecision]:
        """Return saved decisions in insertion order."""

        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT id, symbol, as_of_date, decision, score, entry_trigger, stop_loss,
                       target_1, target_2, invalidation, raw_json
                FROM decisions
                ORDER BY id ASC
                """,
            ).fetchall()

        return [_row_to_saved_decision(row) for row in rows]

    def get_decision(self, decision_id: int) -> SavedDecision | None:
        """Return one saved decision by ID."""

        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, symbol, as_of_date, decision, score, entry_trigger, stop_loss,
                       target_1, target_2, invalidation, raw_json
                FROM decisions
                WHERE id = ?
                """,
                (decision_id,),
            ).fetchone()

        return _row_to_saved_decision(row) if row is not None else None

    def upsert_signal_outcome(self, outcome: SignalOutcome) -> None:
        """Insert or update an outcome snapshot for a saved decision."""

        now = _utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO signal_outcomes (
                    decision_id, outcome_1d, outcome_5d, outcome_10d,
                    max_favorable_excursion, max_adverse_excursion,
                    target_1_hit, target_2_hit, stop_hit, invalidated, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(decision_id) DO UPDATE SET
                    outcome_1d = excluded.outcome_1d,
                    outcome_5d = excluded.outcome_5d,
                    outcome_10d = excluded.outcome_10d,
                    max_favorable_excursion = excluded.max_favorable_excursion,
                    max_adverse_excursion = excluded.max_adverse_excursion,
                    target_1_hit = excluded.target_1_hit,
                    target_2_hit = excluded.target_2_hit,
                    stop_hit = excluded.stop_hit,
                    invalidated = excluded.invalidated,
                    updated_at = excluded.updated_at
                """,
                (
                    outcome.decision_id,
                    outcome.outcome_1d,
                    outcome.outcome_5d,
                    outcome.outcome_10d,
                    outcome.max_favorable_excursion,
                    outcome.max_adverse_excursion,
                    int(outcome.target_1_hit),
                    int(outcome.target_2_hit),
                    int(outcome.stop_hit),
                    int(outcome.invalidated),
                    now,
                ),
            )

    def get_signal_outcome(self, decision_id: int) -> SignalOutcome | None:
        """Return one signal outcome by decision ID."""

        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT decision_id, outcome_1d, outcome_5d, outcome_10d,
                       max_favorable_excursion, max_adverse_excursion,
                       target_1_hit, target_2_hit, stop_hit, invalidated
                FROM signal_outcomes
                WHERE decision_id = ?
                """,
                (decision_id,),
            ).fetchone()

        return _row_to_signal_outcome(row) if row is not None else None

    def list_decision_outcomes(self) -> list[DecisionOutcome]:
        """Return saved decisions joined to optional outcomes."""

        from trade_commander.tracking import DecisionOutcome

        decisions = self.list_decisions()
        return [
            DecisionOutcome(
                decision=decision,
                outcome=self.get_signal_outcome(decision.id),
            )
            for decision in decisions
        ]

    def open_paper_trade(
        self,
        decision_id: int,
        entry_price: float,
        quantity: float,
        entry_date: datetime,
        notes: str | None = None,
    ) -> PaperTrade:
        """Create an OPEN paper trade from a saved decision."""

        if entry_price <= 0:
            raise SQLiteStorageError("Paper trade entry price must be greater than 0.")
        if quantity <= 0:
            raise SQLiteStorageError("Paper trade quantity must be greater than 0.")

        decision = self.get_decision(decision_id)
        if decision is None:
            raise SQLiteStorageError(f"No saved decision found for id {decision_id}.")

        now = _utc_now()
        with self._connect() as connection:
            cursor = connection.execute(
                """
                INSERT INTO paper_trades (
                    symbol, decision_id, status, entry_date, entry_price, quantity,
                    stop_loss, target_1, target_2, notes, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    decision.symbol,
                    decision_id,
                    "OPEN",
                    _serialize_datetime(entry_date),
                    entry_price,
                    quantity,
                    decision.stop_loss,
                    decision.target_1,
                    decision.target_2,
                    notes,
                    now,
                    now,
                ),
            )
            trade_id = int(cursor.lastrowid)

        trade = self.get_paper_trade(trade_id)
        if trade is None:
            raise SQLiteStorageError(f"Paper trade {trade_id} could not be loaded after insert.")
        return trade

    def get_paper_trade(self, trade_id: int) -> PaperTrade | None:
        """Return one paper trade by ID."""

        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT id, symbol, decision_id, status, entry_date, entry_price, quantity,
                       stop_loss, target_1, target_2, exit_date, exit_price, exit_reason,
                       realized_pnl, realized_r, notes
                FROM paper_trades
                WHERE id = ?
                """,
                (trade_id,),
            ).fetchone()

        return _row_to_paper_trade(row) if row is not None else None

    def list_paper_trades(self, status: PaperTradeStatus | None = None) -> list[PaperTrade]:
        """Return paper trades, optionally filtered by status."""

        params: list[str] = []
        where = ""
        if status is not None:
            where = "WHERE status = ?"
            params.append(status.value)

        with self._connect() as connection:
            rows = connection.execute(
                f"""
                SELECT id, symbol, decision_id, status, entry_date, entry_price, quantity,
                       stop_loss, target_1, target_2, exit_date, exit_price, exit_reason,
                       realized_pnl, realized_r, notes
                FROM paper_trades
                {where}
                ORDER BY id ASC
                """,
                params,
            ).fetchall()

        return [_row_to_paper_trade(row) for row in rows]

    def save_paper_trade(self, trade: PaperTrade) -> PaperTrade:
        """Persist updates to an existing paper trade."""

        now = _utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                UPDATE paper_trades
                SET status = ?,
                    exit_date = ?,
                    exit_price = ?,
                    exit_reason = ?,
                    realized_pnl = ?,
                    realized_r = ?,
                    notes = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    trade.status.value,
                    _serialize_optional_datetime(trade.exit_date),
                    trade.exit_price,
                    trade.exit_reason,
                    trade.realized_pnl,
                    trade.realized_r,
                    trade.notes,
                    now,
                    trade.id,
                ),
            )

        updated = self.get_paper_trade(trade.id)
        if updated is None:
            raise SQLiteStorageError(f"Paper trade {trade.id} could not be loaded after update.")
        return updated

    def _connect(self) -> sqlite3.Connection:
        path = sqlite_path_from_url(self.database_url)
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)

        connection = sqlite3.connect(path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @staticmethod
    def _upsert_asset_for_candle(
        connection: sqlite3.Connection,
        candle: Candle,
        now: str,
    ) -> None:
        connection.execute(
            """
            INSERT INTO assets (
                symbol, exchange, asset_type, currency, name, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                updated_at = excluded.updated_at
            """,
            (
                candle.asset_symbol.upper(),
                "NSE",
                AssetType.EQUITY.value,
                "INR",
                None,
                now,
                now,
            ),
        )


def sqlite_path_from_url(database_url: str) -> str:
    """Convert a supported SQLite URL to a sqlite3 path."""

    if database_url == "sqlite:///:memory:":
        return ":memory:"

    prefix = "sqlite:///"
    if not database_url.startswith(prefix):
        raise SQLiteStorageError(
            f"Only sqlite:/// database URLs are supported, got {database_url!r}",
        )

    path = database_url.removeprefix(prefix)
    if not path:
        raise SQLiteStorageError("SQLite database URL must include a path")

    return path


def _row_to_candle(row: sqlite3.Row) -> Candle:
    return Candle(
        asset_symbol=str(row["symbol"]),
        timestamp=datetime.fromisoformat(str(row["timestamp"])),
        interval=CandleInterval(str(row["interval"])),
        open=Decimal(str(row["open"])),
        high=Decimal(str(row["high"])),
        low=Decimal(str(row["low"])),
        close=Decimal(str(row["close"])),
        volume=int(row["volume"]),
        source=DataSource(str(row["source"])),
    )


def _row_to_saved_decision(row: sqlite3.Row) -> SavedDecision:
    from trade_commander.tracking import SavedDecision

    return SavedDecision(
        id=int(row["id"]),
        symbol=str(row["symbol"]),
        as_of_date=datetime.fromisoformat(str(row["as_of_date"])),
        decision=str(row["decision"]),
        score=float(row["score"]),
        entry_trigger=_optional_float(row["entry_trigger"]),
        stop_loss=_optional_float(row["stop_loss"]),
        target_1=_optional_float(row["target_1"]),
        target_2=_optional_float(row["target_2"]),
        invalidation=_optional_float(row["invalidation"]),
        raw_json=str(row["raw_json"]),
    )


def _row_to_signal_outcome(row: sqlite3.Row) -> SignalOutcome:
    from trade_commander.tracking import SignalOutcome

    return SignalOutcome(
        decision_id=int(row["decision_id"]),
        outcome_1d=_optional_float(row["outcome_1d"]),
        outcome_5d=_optional_float(row["outcome_5d"]),
        outcome_10d=_optional_float(row["outcome_10d"]),
        max_favorable_excursion=_optional_float(row["max_favorable_excursion"]),
        max_adverse_excursion=_optional_float(row["max_adverse_excursion"]),
        target_1_hit=bool(row["target_1_hit"]),
        target_2_hit=bool(row["target_2_hit"]),
        stop_hit=bool(row["stop_hit"]),
        invalidated=bool(row["invalidated"]),
    )


def _row_to_paper_trade(row: sqlite3.Row) -> PaperTrade:
    from trade_commander.tracking import PaperTrade, PaperTradeStatus

    return PaperTrade(
        id=int(row["id"]),
        symbol=str(row["symbol"]),
        decision_id=int(row["decision_id"]),
        status=PaperTradeStatus(str(row["status"])),
        entry_date=datetime.fromisoformat(str(row["entry_date"])),
        entry_price=float(row["entry_price"]),
        quantity=float(row["quantity"]),
        stop_loss=_optional_float(row["stop_loss"]),
        target_1=_optional_float(row["target_1"]),
        target_2=_optional_float(row["target_2"]),
        exit_date=_optional_datetime(row["exit_date"]),
        exit_price=_optional_float(row["exit_price"]),
        exit_reason=str(row["exit_reason"]) if row["exit_reason"] is not None else None,
        realized_pnl=_optional_float(row["realized_pnl"]),
        realized_r=_optional_float(row["realized_r"]),
        notes=str(row["notes"]) if row["notes"] is not None else None,
    )


def _serialize_datetime(value: datetime) -> str:
    return value.isoformat()


def _serialize_optional_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    return _serialize_datetime(value)


def _serialize_decimal(value: Decimal) -> str:
    return str(value)


def _optional_float(value: object) -> float | None:
    if value is None:
        return None
    return float(value)


def _optional_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    return datetime.fromisoformat(str(value))


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
