"""Daily EOD workflow models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from trade_commander.domain import TradeDecision
from trade_commander.regime import RegimeResult
from trade_commander.tracking import PerformanceSummary


@dataclass(frozen=True, slots=True)
class DailyReportPaths:
    """Daily report output paths."""

    markdown_path: Path
    csv_path: Path


@dataclass(frozen=True, slots=True)
class DailyWorkflowResult:
    """Completed daily EOD workflow output."""

    run_date: date
    watchlist: list[str]
    regime: RegimeResult
    decisions: list[TradeDecision]
    decision_ids: list[int]
    outcomes_updated: int
    paper_trades_updated: int
    performance: PerformanceSummary
    report_paths: DailyReportPaths
    telegram_sent: bool
    messages: list[str] = field(default_factory=list)
