"""Read-only dashboard repository helpers."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trade_commander.dashboard.models import (
    BacktestReportFile,
    BacktestRunSummary,
    DashboardDecision,
)
from trade_commander.storage import SQLiteStorage, sqlite_path_from_url
from trade_commander.tracking import SavedDecision


@dataclass(frozen=True, slots=True)
class DashboardRepository:
    """Read-only helpers for dashboard-specific views."""

    storage: SQLiteStorage

    def latest_decisions(self, limit: int = 25) -> list[DashboardDecision]:
        """Return latest saved decisions for dashboard display."""

        decisions = list(reversed(self.storage.list_decisions()))
        return [_to_dashboard_decision(decision) for decision in decisions[:limit]]

    def filter_decisions(
        self,
        decision: str | None = None,
        symbol: str | None = None,
        min_score: float | None = None,
        max_score: float | None = None,
        strategy: str | None = None,
    ) -> list[DashboardDecision]:
        """Filter saved decisions in memory for dashboard views."""

        rows = [_to_dashboard_decision(item) for item in reversed(self.storage.list_decisions())]
        return [
            row
            for row in rows
            if _matches_decision_filter(row, decision, symbol, min_score, max_score, strategy)
        ]

    def decision_options(self) -> list[str]:
        """Return saved decision labels."""

        return sorted({decision.decision for decision in self.storage.list_decisions()})

    def strategy_options(self) -> list[str]:
        """Return saved strategy labels."""

        strategies = {
            _to_dashboard_decision(decision).primary_strategy
            for decision in self.storage.list_decisions()
        }
        return sorted(strategy for strategy in strategies if strategy)

    def latest_decision_for_symbol(self, symbol: str) -> DashboardDecision | None:
        """Return latest saved decision for a symbol."""

        symbol_key = symbol.upper()
        for decision in reversed(self.storage.list_decisions()):
            if decision.symbol == symbol_key:
                return _to_dashboard_decision(decision)
        return None

    def historical_decisions_for_symbol(
        self,
        symbol: str,
        limit: int = 25,
    ) -> list[DashboardDecision]:
        """Return saved decisions for one symbol."""

        symbol_key = symbol.upper()
        rows = [
            _to_dashboard_decision(decision)
            for decision in reversed(self.storage.list_decisions())
            if decision.symbol == symbol_key
        ]
        return rows[:limit]

    def backtest_runs(self) -> list[BacktestRunSummary]:
        """Return stored backtest run summaries."""

        path = sqlite_path_from_url(self.storage.database_url)
        if path != ":memory:" and not Path(path).exists():
            return []

        with sqlite3.connect(path) as connection:
            connection.row_factory = sqlite3.Row
            rows = connection.execute(
                """
                SELECT
                    run_id,
                    GROUP_CONCAT(DISTINCT strategy) AS strategies,
                    GROUP_CONCAT(DISTINCT symbol) AS symbols,
                    COUNT(*) AS total_trades,
                    SUM(CASE WHEN pnl > 0 THEN 1 ELSE 0 END) AS wins,
                    COALESCE(SUM(pnl), 0) AS total_pnl,
                    COALESCE(AVG(r_multiple), 0) AS average_r,
                    MIN(entry_date) AS first_entry_date,
                    MAX(exit_date) AS last_exit_date
                FROM backtest_trades
                GROUP BY run_id
                ORDER BY MAX(exit_date) DESC, run_id DESC
                """,
            ).fetchall()

        summaries = []
        for row in rows:
            total_trades = int(row["total_trades"])
            wins = int(row["wins"] or 0)
            win_rate = wins / total_trades * 100 if total_trades else 0.0
            summaries.append(
                BacktestRunSummary(
                    run_id=str(row["run_id"]),
                    strategies=str(row["strategies"] or ""),
                    symbols=str(row["symbols"] or ""),
                    total_trades=total_trades,
                    wins=wins,
                    win_rate=win_rate,
                    total_pnl=float(row["total_pnl"] or 0),
                    average_r=float(row["average_r"] or 0),
                    first_entry_date=str(row["first_entry_date"] or ""),
                    last_exit_date=str(row["last_exit_date"] or ""),
                ),
            )
        return summaries

    def backtest_equity_curve(self, initial_capital: float) -> list[tuple[int, float]]:
        """Return a simple equity curve from stored backtest trades."""

        path = sqlite_path_from_url(self.storage.database_url)
        if path != ":memory:" and not Path(path).exists():
            return []

        with sqlite3.connect(path) as connection:
            rows = connection.execute(
                """
                SELECT pnl
                FROM backtest_trades
                ORDER BY exit_date ASC, id ASC
                """,
            ).fetchall()

        equity = initial_capital
        points = [(0, equity)]
        for index, row in enumerate(rows, start=1):
            equity += float(row[0])
            points.append((index, equity))
        return points


def list_backtest_report_files(report_dir: Path) -> list[BacktestReportFile]:
    """Return generated backtest report files."""

    if not report_dir.exists():
        return []

    files = []
    for path in sorted(_report_paths(report_dir), key=lambda item: item.name, reverse=True):
        files.append(
            BacktestReportFile(
                name=path.name,
                path=str(path),
                kind=path.suffix.removeprefix(".").upper(),
            ),
        )
    return files


def _report_paths(report_dir: Path) -> Iterable[Path]:
    yield from report_dir.glob("*.md")
    yield from report_dir.glob("*.csv")


def _matches_decision_filter(
    row: DashboardDecision,
    decision: str | None,
    symbol: str | None,
    min_score: float | None,
    max_score: float | None,
    strategy: str | None,
) -> bool:
    if decision and row.decision != decision:
        return False
    if symbol and symbol.upper() not in row.symbol:
        return False
    if min_score is not None and row.score < min_score:
        return False
    if max_score is not None and row.score > max_score:
        return False
    return not (strategy and row.primary_strategy != strategy)


def _to_dashboard_decision(decision: SavedDecision) -> DashboardDecision:
    raw = _raw_json(decision.raw_json)
    return DashboardDecision(
        id=decision.id,
        symbol=decision.symbol,
        as_of_date=decision.as_of_date,
        decision=decision.decision,
        score=decision.score,
        primary_strategy=_string(raw.get("primary_strategy")) or "No strategy",
        conviction=_string(raw.get("conviction")) or "",
        entry_trigger=decision.entry_trigger,
        stop_loss=decision.stop_loss,
        target_1=decision.target_1,
        target_2=decision.target_2,
        warnings=_string_list(raw.get("warnings")),
        reasons=_string_list(raw.get("reasons")),
    )


def _raw_json(value: str) -> dict[str, Any]:
    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _string(value: object) -> str:
    return str(value) if value is not None else ""


def _string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]
