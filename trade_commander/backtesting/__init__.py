"""Backtesting package."""

from trade_commander.backtesting.engine import (
    calculate_metrics,
    run_backtest,
    run_backtest_from_storage,
)
from trade_commander.backtesting.models import (
    BacktestConfig,
    BacktestEntryMode,
    BacktestExitReason,
    BacktestMetrics,
    BacktestResult,
    BacktestTrade,
)
from trade_commander.backtesting.reports import BacktestReportPaths, write_backtest_reports
from trade_commander.backtesting.strategy_registry import (
    backtest_strategy_choices,
    build_backtest_strategies,
)

__all__ = [
    "BacktestConfig",
    "BacktestEntryMode",
    "BacktestExitReason",
    "BacktestMetrics",
    "BacktestReportPaths",
    "BacktestResult",
    "BacktestTrade",
    "backtest_strategy_choices",
    "build_backtest_strategies",
    "calculate_metrics",
    "run_backtest",
    "run_backtest_from_storage",
    "write_backtest_reports",
]
