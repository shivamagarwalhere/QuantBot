"""Signal outcome calculations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from trade_commander.domain import Candle, CandleInterval
from trade_commander.storage import SQLiteStorage
from trade_commander.tracking.models import SavedDecision, SignalOutcome
from trade_commander.tracking.serialization import raw_decision_direction

OUTCOME_HORIZON_BARS = 10


@dataclass(frozen=True, slots=True)
class OutcomeUpdateResult:
    """Result of updating saved decision outcomes."""

    updated: list[SignalOutcome]
    skipped: list[str]


def calculate_signal_outcome(
    decision: SavedDecision,
    candles: Sequence[Candle],
) -> SignalOutcome | None:
    """Calculate forward outcomes for a decision from chronological candles."""

    if not candles:
        return None

    signal_index = _signal_index(candles, decision.as_of_date)
    if signal_index is None:
        return None

    future = list(candles[signal_index + 1 : signal_index + 1 + OUTCOME_HORIZON_BARS])
    if not future:
        return None

    signal_close = float(candles[signal_index].close)
    side = _side(decision)
    base = decision.entry_trigger or signal_close
    return SignalOutcome(
        decision_id=decision.id,
        outcome_1d=_close_return(signal_close, future, 1, side),
        outcome_5d=_close_return(signal_close, future, 5, side),
        outcome_10d=_close_return(signal_close, future, 10, side),
        max_favorable_excursion=_max_favorable_excursion(base, future, side),
        max_adverse_excursion=_max_adverse_excursion(base, future, side),
        target_1_hit=_target_hit(decision.target_1, future, side),
        target_2_hit=_target_hit(decision.target_2, future, side),
        stop_hit=_stop_hit(decision.stop_loss, future, side),
        invalidated=_invalidated(decision.invalidation, future, side),
    )


def update_signal_outcomes(
    storage: SQLiteStorage,
    interval: CandleInterval = CandleInterval.ONE_DAY,
) -> OutcomeUpdateResult:
    """Update stored outcomes for every saved decision with available candles."""

    updated: list[SignalOutcome] = []
    skipped: list[str] = []
    for decision in storage.list_decisions():
        candles = storage.list_candles(decision.symbol, interval=interval)
        outcome = calculate_signal_outcome(decision, candles)
        if outcome is None:
            skipped.append(f"Decision {decision.id}: insufficient candles for {decision.symbol}.")
            continue
        storage.upsert_signal_outcome(outcome)
        updated.append(outcome)

    return OutcomeUpdateResult(updated=updated, skipped=skipped)


def _signal_index(candles: Sequence[Candle], as_of_date: datetime) -> int | None:
    matching_index: int | None = None
    signal_date = as_of_date.replace(tzinfo=None)
    for index, candle in enumerate(candles):
        candle_date = candle.timestamp.replace(tzinfo=None)
        if candle_date <= signal_date:
            matching_index = index
        else:
            break
    return matching_index


def _side(decision: SavedDecision) -> str:
    direction = raw_decision_direction(decision.raw_json).upper()
    if direction == "SHORT" or decision.decision == "SHORT_CANDIDATE":
        return "short"
    return "long"


def _close_return(
    signal_close: float,
    future: Sequence[Candle],
    bars: int,
    side: str,
) -> float | None:
    if len(future) < bars:
        return None

    close = float(future[bars - 1].close)
    if signal_close <= 0:
        return None
    if side == "short":
        return round((signal_close - close) / signal_close * 100, 4)
    return round((close - signal_close) / signal_close * 100, 4)


def _max_favorable_excursion(
    base: float,
    future: Sequence[Candle],
    side: str,
) -> float | None:
    if base <= 0:
        return None

    if side == "short":
        best_low = min(float(candle.low) for candle in future)
        return round((base - best_low) / base * 100, 4)

    best_high = max(float(candle.high) for candle in future)
    return round((best_high - base) / base * 100, 4)


def _max_adverse_excursion(
    base: float,
    future: Sequence[Candle],
    side: str,
) -> float | None:
    if base <= 0:
        return None

    if side == "short":
        worst_high = max(float(candle.high) for candle in future)
        return round((base - worst_high) / base * 100, 4)

    worst_low = min(float(candle.low) for candle in future)
    return round((worst_low - base) / base * 100, 4)


def _target_hit(target: float | None, future: Sequence[Candle], side: str) -> bool:
    if target is None:
        return False
    if side == "short":
        return any(float(candle.low) <= target for candle in future)
    return any(float(candle.high) >= target for candle in future)


def _stop_hit(stop: float | None, future: Sequence[Candle], side: str) -> bool:
    if stop is None:
        return False
    if side == "short":
        return any(float(candle.high) >= stop for candle in future)
    return any(float(candle.low) <= stop for candle in future)


def _invalidated(invalidation: float | None, future: Sequence[Candle], side: str) -> bool:
    if invalidation is None:
        return False
    if side == "short":
        return any(float(candle.close) >= invalidation for candle in future)
    return any(float(candle.close) <= invalidation for candle in future)
