"""Read models for the local dashboard."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class DashboardDecision:
    """Saved decision with extracted display fields."""

    id: int
    symbol: str
    as_of_date: datetime
    decision: str
    score: float
    primary_strategy: str
    conviction: str
    entry_trigger: float | None
    stop_loss: float | None
    target_1: float | None
    target_2: float | None
    warnings: list[str]
    reasons: list[str]


@dataclass(frozen=True, slots=True)
class BacktestRunSummary:
    """Stored backtest run summary."""

    run_id: str
    strategies: str
    symbols: str
    total_trades: int
    wins: int
    win_rate: float
    total_pnl: float
    average_r: float
    first_entry_date: str
    last_exit_date: str


@dataclass(frozen=True, slots=True)
class BacktestReportFile:
    """Generated backtest report file."""

    name: str
    path: str
    kind: str
