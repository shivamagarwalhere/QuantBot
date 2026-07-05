"""Manual paper trading ledger logic."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime

from trade_commander.domain import Candle
from trade_commander.tracking.models import PaperTrade, PaperTradeStatus, SavedDecision
from trade_commander.tracking.serialization import raw_decision_direction


def close_paper_trade(
    trade: PaperTrade,
    decision: SavedDecision,
    exit_price: float,
    exit_date: datetime,
    reason: str,
    notes: str | None = None,
) -> PaperTrade:
    """Close an open paper trade and calculate realized PnL and R."""

    side = _side(decision)
    pnl = _pnl(side, trade.entry_price, exit_price, trade.quantity)
    realized_r = _realized_r(side, trade.entry_price, trade.stop_loss, trade.quantity, pnl)
    merged_notes = _merge_notes(trade.notes, notes)
    return replace(
        trade,
        status=PaperTradeStatus.CLOSED,
        exit_date=exit_date,
        exit_price=round(exit_price, 4),
        exit_reason=reason,
        realized_pnl=round(pnl, 4),
        realized_r=realized_r,
        notes=merged_notes,
    )


def update_open_paper_trade(
    trade: PaperTrade,
    decision: SavedDecision,
    candles: Sequence[Candle],
) -> PaperTrade | None:
    """Close a paper trade if latest candles hit stop or targets."""

    if trade.status is not PaperTradeStatus.OPEN:
        return None

    side = _side(decision)
    for candle in candles:
        if candle.timestamp.replace(tzinfo=None) <= trade.entry_date.replace(tzinfo=None):
            continue

        exit_price, reason = _bar_exit(trade, candle, side)
        if exit_price is not None:
            return close_paper_trade(
                trade=trade,
                decision=decision,
                exit_price=exit_price,
                exit_date=candle.timestamp,
                reason=reason,
            )

    return None


def _bar_exit(trade: PaperTrade, candle: Candle, side: str) -> tuple[float | None, str]:
    high = float(candle.high)
    low = float(candle.low)

    if side == "short":
        if trade.stop_loss is not None and high >= trade.stop_loss:
            return trade.stop_loss, "stop_loss"
        if trade.target_2 is not None and low <= trade.target_2:
            return trade.target_2, "target_2"
        if trade.target_1 is not None and low <= trade.target_1:
            return trade.target_1, "target_1"
        return None, ""

    if trade.stop_loss is not None and low <= trade.stop_loss:
        return trade.stop_loss, "stop_loss"
    if trade.target_2 is not None and high >= trade.target_2:
        return trade.target_2, "target_2"
    if trade.target_1 is not None and high >= trade.target_1:
        return trade.target_1, "target_1"
    return None, ""


def _side(decision: SavedDecision) -> str:
    direction = raw_decision_direction(decision.raw_json).upper()
    if direction == "SHORT" or decision.decision == "SHORT_CANDIDATE":
        return "short"
    return "long"


def _pnl(side: str, entry: float, exit_price: float, quantity: float) -> float:
    if side == "short":
        return (entry - exit_price) * quantity
    return (exit_price - entry) * quantity


def _realized_r(
    side: str,
    entry: float,
    stop: float | None,
    quantity: float,
    pnl: float,
) -> float | None:
    if stop is None:
        return None
    risk_per_share = stop - entry if side == "short" else entry - stop
    risk_amount = risk_per_share * quantity
    if risk_amount <= 0:
        return None
    return round(pnl / risk_amount, 4)


def _merge_notes(existing: str | None, new_note: str | None) -> str | None:
    if not existing:
        return new_note
    if not new_note:
        return existing
    return f"{existing}\n{new_note}"
