"""Signal and paper trading performance summaries."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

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
from trade_commander.tracking.serialization import raw_decision_strategy


@dataclass(frozen=True, slots=True)
class DecisionOutcome:
    """Joined saved decision and optional outcome."""

    decision: SavedDecision
    outcome: SignalOutcome | None


def build_performance_summary(
    decision_outcomes: Sequence[DecisionOutcome],
    paper_trades: Sequence[PaperTrade],
) -> PerformanceSummary:
    """Build deterministic tracking summary statistics."""

    return PerformanceSummary(
        by_strategy=_strategy_performance(decision_outcomes, paper_trades),
        best_symbols=_symbol_performance(decision_outcomes, reverse=True),
        worst_symbols=_symbol_performance(decision_outcomes, reverse=False),
        by_score_bucket=_score_bucket_performance(decision_outcomes),
    )


def _strategy_performance(
    decision_outcomes: Sequence[DecisionOutcome],
    paper_trades: Sequence[PaperTrade],
) -> list[StrategyPerformance]:
    grouped: dict[str, list[DecisionOutcome]] = defaultdict(list)
    for item in decision_outcomes:
        grouped[raw_decision_strategy(item.decision.raw_json)].append(item)

    paper_r_by_strategy: dict[str, list[float]] = defaultdict(list)
    paper_count_by_strategy: dict[str, int] = defaultdict(int)
    decision_by_id = {item.decision.id: item.decision for item in decision_outcomes}
    for trade in paper_trades:
        if trade.status is not PaperTradeStatus.CLOSED:
            continue
        decision = decision_by_id.get(trade.decision_id)
        if decision is None:
            continue
        strategy = raw_decision_strategy(decision.raw_json)
        paper_count_by_strategy[strategy] += 1
        if trade.realized_r is not None:
            paper_r_by_strategy[strategy].append(trade.realized_r)

    rows = []
    for strategy, items in sorted(grouped.items()):
        outcomes = [_outcome_10d(item) for item in items if _outcome_10d(item) is not None]
        paper_r = paper_r_by_strategy.get(strategy, [])
        rows.append(
            StrategyPerformance(
                strategy=strategy,
                signals=len(items),
                win_rate_10d=_win_rate(outcomes),
                average_outcome_10d=_average(outcomes),
                average_realized_r=_average(paper_r) if paper_r else None,
                paper_trades=paper_count_by_strategy.get(strategy, 0),
            ),
        )
    return rows


def _symbol_performance(
    decision_outcomes: Sequence[DecisionOutcome],
    reverse: bool,
) -> list[SymbolPerformance]:
    grouped: dict[str, list[float]] = defaultdict(list)
    counts: dict[str, int] = defaultdict(int)
    for item in decision_outcomes:
        counts[item.decision.symbol] += 1
        outcome = _outcome_10d(item)
        if outcome is not None:
            grouped[item.decision.symbol].append(outcome)

    rows = [
        SymbolPerformance(
            symbol=symbol,
            signals=counts[symbol],
            average_outcome_10d=_average(values),
        )
        for symbol, values in grouped.items()
        if values
    ]
    return sorted(rows, key=lambda row: row.average_outcome_10d, reverse=reverse)[:5]


def _score_bucket_performance(
    decision_outcomes: Sequence[DecisionOutcome],
) -> list[ScoreBucketPerformance]:
    grouped: dict[str, list[DecisionOutcome]] = defaultdict(list)
    for item in decision_outcomes:
        grouped[_score_bucket(item.decision.score)].append(item)

    rows = []
    for bucket in ["85-100", "70-84", "55-69", "45-54", "0-44"]:
        items = grouped.get(bucket, [])
        outcomes = [_outcome_10d(item) for item in items if _outcome_10d(item) is not None]
        rows.append(
            ScoreBucketPerformance(
                bucket=bucket,
                signals=len(items),
                win_rate_10d=_win_rate(outcomes),
                average_outcome_10d=_average(outcomes),
            ),
        )
    return rows


def _score_bucket(score: float) -> str:
    if score >= 85:
        return "85-100"
    if score >= 70:
        return "70-84"
    if score >= 55:
        return "55-69"
    if score >= 45:
        return "45-54"
    return "0-44"


def _outcome_10d(item: DecisionOutcome) -> float | None:
    if item.outcome is None:
        return None
    return item.outcome.outcome_10d


def _win_rate(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    wins = [value for value in values if value > 0]
    return round(len(wins) / len(values) * 100, 4)


def _average(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return round(sum(values) / len(values), 4)
