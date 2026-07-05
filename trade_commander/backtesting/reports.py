"""Backtest report writers."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from .models import BacktestMetrics, BacktestResult, BacktestTrade


@dataclass(frozen=True, slots=True)
class BacktestReportPaths:
    """Generated report file paths."""

    csv_path: Path
    markdown_path: Path


def write_backtest_reports(
    result: BacktestResult,
    output_dir: Path,
) -> BacktestReportPaths:
    """Write CSV trades and Markdown summary reports."""

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / f"{result.run_id}_trades.csv"
    markdown_path = output_dir / f"{result.run_id}_summary.md"
    _write_csv(result.trades, csv_path)
    _write_markdown(result, markdown_path)
    return BacktestReportPaths(csv_path=csv_path, markdown_path=markdown_path)


def _write_csv(trades: list[BacktestTrade], path: Path) -> None:
    columns = [
        "run_id",
        "symbol",
        "strategy",
        "direction",
        "signal_date",
        "entry_date",
        "exit_date",
        "entry",
        "exit",
        "stop",
        "target",
        "quantity",
        "pnl",
        "pnl_pct",
        "r_multiple",
        "exit_reason",
        "holding_bars",
        "transaction_cost",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for trade in trades:
            writer.writerow(_trade_row(trade))


def _write_markdown(result: BacktestResult, path: Path) -> None:
    lines = [
        f"# Backtest Summary: {result.strategy_key}",
        "",
        f"- Run ID: `{result.run_id}`",
        f"- Symbols: {', '.join(result.symbols) if result.symbols else 'N/A'}",
        f"- Entry mode: `{result.config.entry_mode.value}`",
        f"- Initial capital: {result.config.initial_capital:.2f}",
        f"- Risk per trade: {result.config.risk_per_trade_pct:.2f}%",
        f"- Max holding bars: {result.config.max_holding_bars}",
        f"- Max entry wait bars: {result.config.max_entry_wait_bars}",
        f"- Slippage: {result.config.slippage_pct:.2f}%",
        f"- Transaction cost per order: {result.config.transaction_cost_per_order:.2f}",
        "",
        "## Overall Metrics",
        "",
        _metrics_table(result.metrics),
    ]

    if result.metrics_by_strategy:
        lines.extend(
            [
                "",
                "## Strategy Comparison",
                "",
                _strategy_table(result.metrics_by_strategy),
            ],
        )

    if result.messages:
        lines.extend(["", "## Messages", ""])
        lines.extend(f"- {message}" for message in result.messages)

    lines.extend(
        [
            "",
            "## Assumptions And Limitations",
            "",
            "- Signals are generated after the close of bar N; entries can only occur "
            "on bar N+1 or later.",
            "- Intrabar order is unknown from OHLCV data, so same-bar stop/target "
            "conflicts use the conservative stop-first assumption.",
            "- Trigger entries expire after the configured max entry wait bars.",
            "- Position sizing uses fixed capital and does not compound by default.",
            "- Slippage and transaction costs are fixed assumptions; taxes, liquidity, "
            "market impact, and borrow costs are not modeled.",
            "- Results use local SQLite candle history only and do not validate data "
            "against any external provider.",
            "",
        ],
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def _metrics_table(metrics: BacktestMetrics) -> str:
    rows = [
        ("Total trades", str(metrics.total_trades)),
        ("Win rate", f"{metrics.win_rate:.2f}%"),
        ("Average win", f"{metrics.average_win:.2f}"),
        ("Average loss", f"{metrics.average_loss:.2f}"),
        ("Expectancy", f"{metrics.expectancy:.2f}"),
        ("Profit factor", _format_float(metrics.profit_factor)),
        ("Max drawdown", f"{metrics.max_drawdown:.2f}%"),
        ("Average holding period", f"{metrics.average_holding_period:.2f} bars"),
        ("Best trade", _format_trade_pnl(metrics.best_trade)),
        ("Worst trade", _format_trade_pnl(metrics.worst_trade)),
        ("Return on capital", f"{metrics.return_on_capital:.2f}%"),
    ]
    return "\n".join(["| Metric | Value |", "|---|---|", *[f"| {k} | {v} |" for k, v in rows]])


def _strategy_table(metrics_by_strategy: dict[str, BacktestMetrics]) -> str:
    lines = [
        "| Strategy | Trades | Win Rate | Expectancy | Profit Factor | Return |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for strategy, metrics in sorted(metrics_by_strategy.items()):
        lines.append(
            "| "
            f"{strategy} | {metrics.total_trades} | {metrics.win_rate:.2f}% | "
            f"{metrics.expectancy:.2f} | {_format_float(metrics.profit_factor)} | "
            f"{metrics.return_on_capital:.2f}% |",
        )
    return "\n".join(lines)


def _trade_row(trade: BacktestTrade) -> dict[str, object]:
    return {
        "run_id": trade.run_id,
        "symbol": trade.symbol,
        "strategy": trade.strategy,
        "direction": trade.direction.value,
        "signal_date": trade.signal_date.isoformat(),
        "entry_date": trade.entry_date.isoformat(),
        "exit_date": trade.exit_date.isoformat(),
        "entry": trade.entry,
        "exit": trade.exit,
        "stop": trade.stop,
        "target": trade.target,
        "quantity": trade.quantity,
        "pnl": trade.pnl,
        "pnl_pct": trade.pnl_pct,
        "r_multiple": trade.r_multiple,
        "exit_reason": trade.exit_reason.value,
        "holding_bars": trade.holding_bars,
        "transaction_cost": trade.transaction_cost,
    }


def _format_trade_pnl(trade: BacktestTrade | None) -> str:
    if trade is None:
        return "N/A"
    return f"{trade.symbol} {trade.strategy}: {trade.pnl:.2f}"


def _format_float(value: float) -> str:
    if value == float("inf"):
        return "inf"
    return f"{value:.2f}"
