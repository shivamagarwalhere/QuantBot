"""Daily EOD report generation."""

from __future__ import annotations

import csv
from collections.abc import Sequence
from datetime import date
from pathlib import Path

from trade_commander.daily.models import DailyReportPaths
from trade_commander.domain import DecisionAction, TradeDecision
from trade_commander.regime import RegimeResult
from trade_commander.tracking import PaperTrade, PerformanceSummary


def daily_report_paths(report_dir: Path, run_date: date) -> DailyReportPaths:
    """Return deterministic daily report paths."""

    return DailyReportPaths(
        markdown_path=report_dir / f"{run_date.isoformat()}_daily.md",
        csv_path=report_dir / f"{run_date.isoformat()}_decisions.csv",
    )


def write_daily_reports(
    report_dir: Path,
    run_date: date,
    watchlist: Sequence[str],
    regime: RegimeResult,
    decisions: Sequence[TradeDecision],
    open_paper_trades: Sequence[PaperTrade],
    performance: PerformanceSummary,
    messages: Sequence[str],
) -> DailyReportPaths:
    """Write daily Markdown and CSV reports."""

    report_dir.mkdir(parents=True, exist_ok=True)
    paths = daily_report_paths(report_dir=report_dir, run_date=run_date)
    _write_decision_csv(paths.csv_path, decisions)
    paths.markdown_path.write_text(
        _markdown_report(
            run_date=run_date,
            watchlist=watchlist,
            regime=regime,
            decisions=decisions,
            open_paper_trades=open_paper_trades,
            performance=performance,
            messages=messages,
        ),
        encoding="utf-8",
    )
    return paths


def _write_decision_csv(path: Path, decisions: Sequence[TradeDecision]) -> None:
    columns = [
        "symbol",
        "decision",
        "conviction",
        "score",
        "primary_strategy",
        "entry_trigger",
        "stop_loss",
        "target_1",
        "target_2",
        "risk_reward_to_t1",
        "regime",
        "relative_strength_score",
        "warnings",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for decision in decisions:
            writer.writerow(
                {
                    "symbol": decision.symbol,
                    "decision": decision.decision.value,
                    "conviction": decision.conviction.value,
                    "score": _format_number(decision.score),
                    "primary_strategy": decision.primary_strategy or "",
                    "entry_trigger": _format_optional(decision.entry_trigger),
                    "stop_loss": _format_optional(decision.stop_loss),
                    "target_1": _format_optional(decision.target_1),
                    "target_2": _format_optional(decision.target_2),
                    "risk_reward_to_t1": _format_optional(decision.risk_reward_to_t1),
                    "regime": decision.regime.value,
                    "relative_strength_score": _format_optional(decision.relative_strength_score),
                    "warnings": " | ".join(decision.warnings),
                },
            )


def _markdown_report(
    run_date: date,
    watchlist: Sequence[str],
    regime: RegimeResult,
    decisions: Sequence[TradeDecision],
    open_paper_trades: Sequence[PaperTrade],
    performance: PerformanceSummary,
    messages: Sequence[str],
) -> str:
    strong_longs = [
        decision for decision in decisions if decision.decision is DecisionAction.STRONG_LONG
    ]
    tradeable_longs = [
        decision for decision in decisions if decision.decision is DecisionAction.LONG
    ]
    watch_only = [decision for decision in decisions if decision.decision is DecisionAction.WATCH]
    avoid_or_short = [
        decision
        for decision in decisions
        if decision.decision in {DecisionAction.AVOID, DecisionAction.SHORT_CANDIDATE}
    ]

    lines = [
        f"# Daily EOD Report - {run_date.isoformat()}",
        "",
        "## Market Regime",
        "",
        f"- Regime: {regime.regime.value}",
        f"- Benchmark: {regime.benchmark_symbol}",
        f"- Message: {regime.message}",
        "",
        "## Watchlist",
        "",
        ", ".join(watchlist) if watchlist else "No watchlist symbols.",
        "",
        "## Top Strong Longs",
        "",
        *_decision_lines(strong_longs[:5]),
        "",
        "## Tradeable Longs",
        "",
        *_decision_lines(tradeable_longs[:10]),
        "",
        "## Watchlist Only",
        "",
        *_decision_lines(watch_only[:10]),
        "",
        "## Avoid / Short Candidates",
        "",
        *_decision_lines(sorted(avoid_or_short, key=lambda item: item.score)[:10]),
        "",
        "## Open Paper Trades",
        "",
        *_paper_lines(open_paper_trades),
        "",
        "## Recent Performance Summary",
        "",
        *_performance_lines(performance),
        "",
        "## Risk Warnings",
        "",
        *_risk_warning_lines(decisions, messages),
        "",
    ]
    return "\n".join(lines)


def _decision_lines(decisions: Sequence[TradeDecision]) -> list[str]:
    if not decisions:
        return ["- None"]
    return [
        "- "
        f"{decision.symbol}: {decision.decision.value} "
        f"{_format_number(decision.score)}/100, "
        f"entry {_format_optional(decision.entry_trigger)}, "
        f"SL {_format_optional(decision.stop_loss)}, "
        f"T1 {_format_optional(decision.target_1)}"
        for decision in decisions
    ]


def _paper_lines(trades: Sequence[PaperTrade]) -> list[str]:
    if not trades:
        return ["- None"]
    return [
        "- "
        f"#{trade.id} {trade.symbol}: qty {_format_number(trade.quantity)} "
        f"entry {_format_number(trade.entry_price)} "
        f"SL {_format_optional(trade.stop_loss)}"
        for trade in trades
    ]


def _performance_lines(summary: PerformanceSummary) -> list[str]:
    if not summary.by_strategy:
        return ["- No tracked performance yet."]

    rows = []
    for item in summary.by_strategy[:8]:
        avg_r = (
            "N/A"
            if item.average_realized_r is None
            else _format_number(item.average_realized_r)
        )
        strategy = "No strategy" if item.strategy == "NoStrategy" else item.strategy
        rows.append(
            "- "
            f"{strategy}: signals {item.signals}, "
            f"win10 {_format_number(item.win_rate_10d)}%, "
            f"avg10 {_format_number(item.average_outcome_10d)}%, "
            f"avgR {avg_r}"
        )
    return rows


def _risk_warning_lines(
    decisions: Sequence[TradeDecision],
    messages: Sequence[str],
) -> list[str]:
    warnings = list(messages)
    for decision in decisions:
        warnings.extend(f"{decision.symbol}: {warning}" for warning in decision.warnings)
        if decision.position_size is not None:
            warnings.extend(
                f"{decision.symbol}: {warning}" for warning in decision.position_size.warnings
            )
            warnings.extend(
                f"{decision.symbol}: {violation.code}: {violation.message}"
                for violation in decision.position_size.violations
            )
    return [f"- {warning}" for warning in warnings if warning] or ["- None"]


def _format_optional(value: float | None) -> str:
    if value is None:
        return ""
    return _format_number(value)


def _format_number(value: float) -> str:
    number = float(value)
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")
