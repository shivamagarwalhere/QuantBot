"""Signal tracking and paper trading package."""

from trade_commander.tracking.models import (
    PaperTrade,
    PaperTradeStatus,
    PerformanceSummary,
    SavedDecision,
    ScoreBucketPerformance,
    SignalOutcome,
    StrategyPerformance,
    SymbolPerformance,
)
from trade_commander.tracking.outcomes import (
    OutcomeUpdateResult,
    calculate_signal_outcome,
    update_signal_outcomes,
)
from trade_commander.tracking.paper import close_paper_trade, update_open_paper_trade
from trade_commander.tracking.performance import (
    DecisionOutcome,
    build_performance_summary,
)
from trade_commander.tracking.serialization import (
    raw_decision_direction,
    raw_decision_strategy,
    trade_decision_to_json,
)

__all__ = [
    "DecisionOutcome",
    "OutcomeUpdateResult",
    "PaperTrade",
    "PaperTradeStatus",
    "PerformanceSummary",
    "SavedDecision",
    "ScoreBucketPerformance",
    "SignalOutcome",
    "StrategyPerformance",
    "SymbolPerformance",
    "build_performance_summary",
    "calculate_signal_outcome",
    "close_paper_trade",
    "raw_decision_direction",
    "raw_decision_strategy",
    "trade_decision_to_json",
    "update_open_paper_trade",
    "update_signal_outcomes",
]
