"""Signal tracking and paper trading models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class PaperTradeStatus(StrEnum):
    """Lifecycle status for manual paper trades."""

    OPEN = "OPEN"
    CLOSED = "CLOSED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True, slots=True)
class SavedDecision:
    """Persisted final decision snapshot."""

    id: int
    symbol: str
    as_of_date: datetime
    decision: str
    score: float
    entry_trigger: float | None
    stop_loss: float | None
    target_1: float | None
    target_2: float | None
    invalidation: float | None
    raw_json: str


@dataclass(frozen=True, slots=True)
class SignalOutcome:
    """Forward outcome statistics for a saved decision."""

    decision_id: int
    outcome_1d: float | None
    outcome_5d: float | None
    outcome_10d: float | None
    max_favorable_excursion: float | None
    max_adverse_excursion: float | None
    target_1_hit: bool
    target_2_hit: bool
    stop_hit: bool
    invalidated: bool


@dataclass(frozen=True, slots=True)
class PaperTrade:
    """Manual paper trade linked to a saved decision."""

    id: int
    symbol: str
    decision_id: int
    status: PaperTradeStatus
    entry_date: datetime
    entry_price: float
    quantity: float
    stop_loss: float | None
    target_1: float | None
    target_2: float | None
    exit_date: datetime | None
    exit_price: float | None
    exit_reason: str | None
    realized_pnl: float | None
    realized_r: float | None
    notes: str | None


@dataclass(frozen=True, slots=True)
class StrategyPerformance:
    """Aggregated performance for one strategy."""

    strategy: str
    signals: int
    win_rate_10d: float
    average_outcome_10d: float
    average_realized_r: float | None
    paper_trades: int


@dataclass(frozen=True, slots=True)
class SymbolPerformance:
    """Aggregated outcome performance for one symbol."""

    symbol: str
    signals: int
    average_outcome_10d: float


@dataclass(frozen=True, slots=True)
class ScoreBucketPerformance:
    """Outcome count and quality for one score bucket."""

    bucket: str
    signals: int
    win_rate_10d: float
    average_outcome_10d: float


@dataclass(frozen=True, slots=True)
class PerformanceSummary:
    """Signal and paper-trading performance summary."""

    by_strategy: list[StrategyPerformance]
    best_symbols: list[SymbolPerformance]
    worst_symbols: list[SymbolPerformance]
    by_score_bucket: list[ScoreBucketPerformance]
