"""Telegram message formatting."""

from __future__ import annotations

import math
from collections.abc import Sequence

from trade_commander.domain import DecisionAction, PositionSizeResult, TradeDecision
from trade_commander.regime import RegimeResult
from trade_commander.tracking import PaperTrade, PerformanceSummary


def format_help_message() -> str:
    """Return Telegram command help."""

    return "\n".join(
        [
            "Trade Commander",
            "/scan",
            "/scan RELIANCE,TCS,INFY",
            "/decide RELIANCE",
            "/risk capital=100000 risk=1 entry=2500 stop=2450",
            "/paper",
            "/performance",
            "/regime",
        ],
    )


def format_decision_message(decision: TradeDecision, risk_pct: float | None = None) -> str:
    """Format one decision for Telegram."""

    lines = [
        f"{decision.symbol} \u2014 {decision.decision.value.replace('_', ' ')}",
        f"Conviction: {decision.conviction.value.replace('_', ' ').title()}",
        f"Score: {_format_number(decision.score)}/100",
        f"Entry: {_entry_text(decision)}",
        f"SL: {_format_optional(decision.stop_loss)}",
        f"T1: {_format_optional(decision.target_1)}",
        f"T2: {_format_optional(decision.target_2)}",
        f"Qty at {_format_risk_pct(risk_pct)} risk: {_quantity(decision.position_size)}",
        "Why:",
        *_bullet_lines(decision.reasons, empty_text="No supporting reasons supplied."),
    ]
    warning_lines = _bullet_lines(decision.warnings, empty_text="None")
    lines.extend(["Warning:", *warning_lines])
    return "\n".join(lines)


def format_scan_message(decisions: Sequence[TradeDecision], limit: int = 8) -> str:
    """Format ranked scan results."""

    if not decisions:
        return "No symbols scanned."

    lines = ["Scan results"]
    for index, decision in enumerate(decisions[:limit], start=1):
        lines.append(
            f"{index}. {decision.symbol} \u2014 {decision.decision.value.replace('_', ' ')} "
            f"{_format_number(decision.score)}/100"
        )
        if decision.entry_trigger is not None:
            lines.append(
                f"   Entry: {_entry_text(decision)} | "
                f"SL: {_format_optional(decision.stop_loss)}",
            )
        if decision.warnings:
            lines.append(f"   Warning: {decision.warnings[0]}")
    return "\n".join(lines)


def format_daily_alert_message(
    longs: Sequence[TradeDecision],
    avoids: Sequence[TradeDecision],
) -> str:
    """Format after-market watchlist alert."""

    lines = ["Daily Trade Commander Alert", "", "Top LONG / STRONG_LONG:"]
    lines.extend(_daily_rows(longs))
    lines.extend(["", "Top AVOID / SHORT_CANDIDATE:"])
    lines.extend(_daily_rows(avoids))
    return "\n".join(lines)


def format_risk_message(result: PositionSizeResult) -> str:
    """Format manual risk sizing."""

    if not result.accepted:
        reasons = ", ".join(violation.code for violation in result.violations) or "risk rejected"
        return f"Risk sizing rejected: {reasons}"

    return "\n".join(
        [
            "Risk size",
            f"Qty: {_format_number(result.quantity)}",
            f"Entry: {_format_optional(result.entry)}",
            f"Stop: {_format_optional(result.stop)}",
            f"Risk/share: {_format_optional(result.risk_per_share)}",
            f"Actual risk: {_format_number(result.actual_risk_amount)}",
        ],
    )


def format_paper_message(trades: Sequence[PaperTrade]) -> str:
    """Format paper ledger summary."""

    if not trades:
        return "No paper trades found."

    lines = ["Paper trades"]
    for trade in trades[:10]:
        pnl = _format_optional(trade.realized_pnl)
        lines.append(
            f"#{trade.id} {trade.symbol} {trade.status.value} "
            f"qty={_format_number(trade.quantity)} entry={_format_number(trade.entry_price)} "
            f"pnl={pnl}"
        )
    return "\n".join(lines)


def format_performance_message(summary: PerformanceSummary) -> str:
    """Format tracked performance summary."""

    lines = ["Performance"]
    if not summary.by_strategy:
        return "Performance\nNo tracked signals yet."

    lines.append("By strategy:")
    for row in summary.by_strategy[:8]:
        avg_r = "N/A" if row.average_realized_r is None else _format_number(row.average_realized_r)
        lines.append(
            f"- {row.strategy}: signals={row.signals}, win10={_format_number(row.win_rate_10d)}%, "
            f"avg10={_format_number(row.average_outcome_10d)}%, avgR={avg_r}"
        )

    if summary.best_symbols:
        best = summary.best_symbols[0]
        lines.append(f"Best symbol: {best.symbol} {_format_number(best.average_outcome_10d)}%")
    if summary.worst_symbols:
        worst = summary.worst_symbols[0]
        lines.append(f"Worst symbol: {worst.symbol} {_format_number(worst.average_outcome_10d)}%")
    return "\n".join(lines)


def format_regime_message(result: RegimeResult) -> str:
    """Format market regime."""

    return "\n".join(
        [
            f"Market regime: {result.regime.value}",
            f"Benchmark: {result.benchmark_symbol}",
            f"Close: {_format_optional(result.close)}",
            f"ADX: {_format_optional(result.adx14)}",
            f"ATR%: {_format_optional(result.atr_pct)}",
            result.message,
        ],
    )


def _entry_text(decision: TradeDecision) -> str:
    if decision.entry_trigger is None:
        return "N/A"
    if decision.decision is DecisionAction.SHORT_CANDIDATE:
        return f"Below {_format_number(decision.entry_trigger)}"
    if decision.decision in {DecisionAction.AVOID, DecisionAction.WAIT}:
        return f"Not actionable ({_format_number(decision.entry_trigger)})"
    return f"Above {_format_number(decision.entry_trigger)}"


def _quantity(result: PositionSizeResult | None) -> str:
    if result is None:
        return "N/A"
    if not result.accepted:
        return "Rejected"
    return _format_number(result.quantity)


def _daily_rows(decisions: Sequence[TradeDecision]) -> list[str]:
    if not decisions:
        return ["- None"]
    return [
        f"- {decision.symbol}: {decision.decision.value.replace('_', ' ')} "
        f"{_format_number(decision.score)}/100"
        for decision in decisions[:5]
    ]


def _bullet_lines(items: Sequence[str], empty_text: str) -> list[str]:
    lines = [f"- {item}" for item in items if item]
    return lines or [f"- {empty_text}"]


def _format_risk_pct(value: float | None) -> str:
    if value is None:
        return "configured"
    return f"{_format_number(value)}%"


def _format_optional(value: float | None) -> str:
    if value is None:
        return "N/A"
    return _format_number(value)


def _format_number(value: float) -> str:
    number = float(value)
    if math.isinf(number):
        return "inf"
    if math.isnan(number):
        return "NaN"
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")
