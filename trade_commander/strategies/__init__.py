"""Rule-based strategy package."""

from trade_commander.strategies.base import Strategy
from trade_commander.strategies.detectors import (
    BreakdownShortOrAvoidConfig,
    BreakdownShortOrAvoidStrategy,
    BreakoutLongConfig,
    BreakoutLongStrategy,
    PullbackLongConfig,
    PullbackLongStrategy,
    ReversalLongConfig,
    ReversalLongStrategy,
    TrendContinuationLongConfig,
    TrendContinuationLongStrategy,
)
from trade_commander.strategies.pipeline import (
    STRATEGY_EXTRA_COLUMNS,
    compute_strategy_frame,
    compute_strategy_frame_from_storage,
)
from trade_commander.strategies.scanner import default_strategies, scan_strategies

__all__ = [
    "STRATEGY_EXTRA_COLUMNS",
    "BreakdownShortOrAvoidConfig",
    "BreakdownShortOrAvoidStrategy",
    "BreakoutLongConfig",
    "BreakoutLongStrategy",
    "PullbackLongConfig",
    "PullbackLongStrategy",
    "ReversalLongConfig",
    "ReversalLongStrategy",
    "Strategy",
    "TrendContinuationLongConfig",
    "TrendContinuationLongStrategy",
    "compute_strategy_frame",
    "compute_strategy_frame_from_storage",
    "default_strategies",
    "scan_strategies",
]
