"""Command-line interface for trade_commander."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections.abc import Sequence
from datetime import datetime
from numbers import Real
from pathlib import Path

from trade_commander import __version__
from trade_commander.backtesting import (
    BacktestConfig,
    BacktestEntryMode,
    BacktestMetrics,
    BacktestReportPaths,
    BacktestResult,
    backtest_strategy_choices,
    build_backtest_strategies,
    run_backtest_from_storage,
    write_backtest_reports,
)
from trade_commander.bot import run_telegram_bot, send_daily_alert
from trade_commander.broker import (
    BrokerPosition,
    DecisionOrderError,
    Order,
    OrderSide,
    OrderType,
    PaperBroker,
    PaperBrokerError,
    PreTradeCheckResult,
    order_from_saved_decision,
)
from trade_commander.config import AppConfig, load_config
from trade_commander.daily import DailyWorkflowResult, load_daily_report, run_daily_workflow
from trade_commander.dashboard import run_dashboard
from trade_commander.data import (
    DEFAULT_PROVIDER_REGISTRY,
    CandleValidationError,
    CsvDataError,
    CsvDataProvider,
    DataProviderError,
    ProviderRegistration,
    fetch_candles_from_provider,
)
from trade_commander.domain import (
    Candle,
    CandleInterval,
    PositionSizeResult,
    RiskProfile,
    SetupCandidate,
    SetupDirection,
    TradeDecision,
)
from trade_commander.indicators import (
    INDICATOR_FRAME_COLUMNS,
    IndicatorFrame,
    compute_indicators_from_storage,
)
from trade_commander.logging_config import configure_logging
from trade_commander.regime import (
    RegimeConfig,
    RegimeResult,
    RelativeStrengthResult,
    compute_relative_strength_from_storage,
    detect_market_regime_from_storage,
)
from trade_commander.reports import format_trade_decision
from trade_commander.services import (
    build_decision as service_build_decision,
)
from trade_commander.services import (
    build_risk_profile as service_build_risk_profile,
)
from trade_commander.services import (
    market_regime as service_market_regime,
)
from trade_commander.services import (
    performance_summary as service_performance_summary,
)
from trade_commander.services import (
    scan_decisions as service_scan_decisions,
)
from trade_commander.services import (
    size_manual_risk,
)
from trade_commander.services import (
    update_open_paper_trades as service_update_open_paper_trades,
)
from trade_commander.storage import SQLiteStorage, SQLiteStorageError
from trade_commander.strategies import (
    compute_strategy_frame_from_storage,
    default_strategies,
    scan_strategies,
)
from trade_commander.tracking import (
    PaperTrade,
    PaperTradeStatus,
    PerformanceSummary,
    SymbolPerformance,
    close_paper_trade,
    update_signal_outcomes,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""

    parser = argparse.ArgumentParser(
        prog="trade_commander",
        description="Personal quant-style trade decision engine.",
    )
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser("version", help="Show the installed version.")

    data_parser = subparsers.add_parser("data", help="Manage local candle data.")
    data_subparsers = data_parser.add_subparsers(dest="data_command")

    data_subparsers.add_parser("init-db", help="Create SQLite tables.")

    ingest_parser = data_subparsers.add_parser("ingest-csv", help="Ingest candles from a CSV file.")
    ingest_parser.add_argument(
        "--symbol",
        required=True,
        help="Asset symbol, for example RELIANCE.",
    )
    ingest_parser.add_argument(
        "--interval",
        required=True,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )
    ingest_parser.add_argument("--file", required=True, help="Path to CSV file.")

    show_parser = data_subparsers.add_parser("show", help="Show latest candles from SQLite.")
    show_parser.add_argument("--symbol", required=True, help="Asset symbol, for example RELIANCE.")
    show_parser.add_argument(
        "--interval",
        required=True,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )
    show_parser.add_argument("--limit", type=int, default=5, help="Maximum candles to show.")

    fetch_parser = data_subparsers.add_parser(
        "fetch",
        help="Fetch candles from an optional registered free provider.",
    )
    fetch_parser.add_argument("--provider", required=True, help="Provider name.")
    fetch_parser.add_argument("--symbol", required=True, help="Asset symbol, for example RELIANCE.")
    fetch_parser.add_argument(
        "--start",
        type=_parse_cli_date,
        required=True,
        help="Start date, YYYY-MM-DD.",
    )
    fetch_parser.add_argument(
        "--end",
        type=_parse_cli_date,
        required=True,
        help="End date, YYYY-MM-DD.",
    )
    fetch_parser.add_argument(
        "--interval",
        required=True,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    providers_parser = subparsers.add_parser("providers", help="Inspect data provider registry.")
    providers_subparsers = providers_parser.add_subparsers(dest="providers_command")
    providers_subparsers.add_parser("list", help="List registered data providers.")

    indicators_parser = subparsers.add_parser("indicators", help="Compute technical indicators.")
    indicator_subparsers = indicators_parser.add_subparsers(dest="indicator_command")

    compute_parser = indicator_subparsers.add_parser(
        "compute",
        help="Compute indicators from stored candles.",
    )
    compute_parser.add_argument(
        "--symbol",
        required=True,
        help="Asset symbol, for example RELIANCE.",
    )
    compute_parser.add_argument(
        "--interval",
        required=True,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    regime_parser = subparsers.add_parser("regime", help="Inspect market regime.")
    regime_subparsers = regime_parser.add_subparsers(dest="regime_command")

    regime_show_parser = regime_subparsers.add_parser(
        "show",
        help="Show benchmark market regime.",
    )
    regime_show_parser.add_argument("--benchmark", help="Benchmark symbol, defaults to config.")
    regime_show_parser.add_argument(
        "--interval",
        default=CandleInterval.ONE_DAY.value,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    relative_strength_parser = regime_subparsers.add_parser(
        "relative-strength",
        help="Score asset strength against a benchmark.",
    )
    relative_strength_parser.add_argument(
        "--symbol",
        required=True,
        help="Asset symbol, for example RELIANCE.",
    )
    relative_strength_parser.add_argument(
        "--benchmark",
        help="Benchmark symbol, defaults to config.",
    )
    relative_strength_parser.add_argument(
        "--interval",
        default=CandleInterval.ONE_DAY.value,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    strategies_parser = subparsers.add_parser("strategies", help="Scan deterministic strategies.")
    strategy_subparsers = strategies_parser.add_subparsers(dest="strategy_command")

    scan_parser = strategy_subparsers.add_parser(
        "scan",
        help="Scan stored candles for setup candidates.",
    )
    scan_parser.add_argument("--symbol", required=True, help="Asset symbol, for example RELIANCE.")
    scan_parser.add_argument(
        "--benchmark",
        help="Benchmark symbol for regime context, defaults to config.",
    )
    scan_parser.add_argument(
        "--interval",
        default=CandleInterval.ONE_DAY.value,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    decide_parser = subparsers.add_parser("decide", help="Resolve one final trade decision.")
    decide_parser.add_argument(
        "--symbol",
        required=True,
        help="Asset symbol, for example RELIANCE.",
    )
    decide_parser.add_argument("--benchmark", help="Benchmark symbol, defaults to config.")
    decide_parser.add_argument("--capital", type=float, help="Total capital for position sizing.")
    decide_parser.add_argument("--risk-pct", type=float, help="Risk percentage per trade.")
    decide_parser.add_argument("--max-risk-amount", type=float, help="Absolute risk cap per trade.")
    decide_parser.add_argument(
        "--interval",
        default=CandleInterval.ONE_DAY.value,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    ranked_scan_parser = subparsers.add_parser("scan", help="Rank final decisions for many assets.")
    ranked_scan_parser.add_argument(
        "--symbols",
        required=True,
        help="Comma-separated asset symbols, for example RELIANCE,TCS,INFY.",
    )
    ranked_scan_parser.add_argument("--benchmark", help="Benchmark symbol, defaults to config.")
    ranked_scan_parser.add_argument(
        "--capital",
        type=float,
        help="Total capital for position sizing.",
    )
    ranked_scan_parser.add_argument("--risk-pct", type=float, help="Risk percentage per trade.")
    ranked_scan_parser.add_argument(
        "--max-risk-amount",
        type=float,
        help="Absolute risk cap per trade.",
    )
    ranked_scan_parser.add_argument(
        "--interval",
        default=CandleInterval.ONE_DAY.value,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )
    ranked_scan_parser.add_argument(
        "--save",
        action="store_true",
        help="Persist generated decision snapshots for outcome tracking.",
    )

    backtest_parser = subparsers.add_parser(
        "backtest",
        help="Run deterministic historical strategy simulations.",
    )
    backtest_symbols = backtest_parser.add_mutually_exclusive_group(required=True)
    backtest_symbols.add_argument("--symbol", help="Single asset symbol, for example RELIANCE.")
    backtest_symbols.add_argument(
        "--symbols",
        help="Comma-separated asset symbols, for example RELIANCE,TCS,INFY.",
    )
    backtest_parser.add_argument(
        "--strategy",
        required=True,
        choices=backtest_strategy_choices(),
        help="Strategy key to backtest.",
    )
    backtest_parser.add_argument(
        "--start",
        type=_parse_cli_date,
        required=True,
        help="Start date, YYYY-MM-DD.",
    )
    backtest_parser.add_argument("--end", type=_parse_cli_date, help="End date, YYYY-MM-DD.")
    backtest_parser.add_argument(
        "--entry-mode",
        choices=[mode.value for mode in BacktestEntryMode],
        default=BacktestEntryMode.TRIGGER_PRICE.value,
        help="Entry assumption.",
    )
    backtest_parser.add_argument("--capital", type=float, help="Initial capital.")
    backtest_parser.add_argument("--risk-pct", type=float, help="Risk percentage per trade.")
    backtest_parser.add_argument(
        "--max-holding-bars",
        type=int,
        help="Time exit after this many bars.",
    )
    backtest_parser.add_argument(
        "--max-entry-wait-bars",
        type=int,
        help="Expire trigger entries after this many bars.",
    )
    backtest_parser.add_argument("--slippage-pct", type=float, help="Slippage percentage.")
    backtest_parser.add_argument(
        "--transaction-cost",
        type=float,
        help="Fixed transaction cost per order.",
    )
    backtest_parser.add_argument(
        "--output-dir",
        help="Directory for CSV and Markdown reports.",
    )
    backtest_parser.add_argument(
        "--interval",
        default=CandleInterval.ONE_DAY.value,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    outcomes_parser = subparsers.add_parser("outcomes", help="Track saved signal outcomes.")
    outcomes_subparsers = outcomes_parser.add_subparsers(dest="outcomes_command")
    outcomes_update_parser = outcomes_subparsers.add_parser(
        "update",
        help="Update saved decision outcomes from local candles.",
    )
    outcomes_update_parser.add_argument(
        "--interval",
        default=CandleInterval.ONE_DAY.value,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    paper_parser = subparsers.add_parser("paper", help="Manual paper trading ledger.")
    paper_subparsers = paper_parser.add_subparsers(dest="paper_command")

    paper_open_parser = paper_subparsers.add_parser("open", help="Open a paper trade.")
    paper_open_parser.add_argument("--decision-id", type=int, required=True)
    paper_open_parser.add_argument("--entry-price", type=float, required=True)
    paper_open_parser.add_argument("--quantity", type=float, required=True)
    paper_open_parser.add_argument("--entry-date", type=_parse_cli_date)
    paper_open_parser.add_argument("--notes")

    paper_update_parser = paper_subparsers.add_parser(
        "update",
        help="Update open paper trades from local candles.",
    )
    paper_update_parser.add_argument(
        "--interval",
        default=CandleInterval.ONE_DAY.value,
        choices=[interval.value for interval in CandleInterval],
        help="Candle interval.",
    )

    paper_list_parser = paper_subparsers.add_parser("list", help="List paper trades.")
    paper_list_parser.add_argument(
        "--status",
        choices=["ALL", *[status.value for status in PaperTradeStatus]],
        default="ALL",
    )

    paper_close_parser = paper_subparsers.add_parser("close", help="Close a paper trade.")
    paper_close_parser.add_argument("--trade-id", type=int, required=True)
    paper_close_parser.add_argument("--exit-price", type=float, required=True)
    paper_close_parser.add_argument("--reason", required=True)
    paper_close_parser.add_argument("--exit-date", type=_parse_cli_date)
    paper_close_parser.add_argument("--notes")

    performance_parser = subparsers.add_parser(
        "performance",
        help="Summarize tracked signal and paper-trading performance.",
    )
    performance_subparsers = performance_parser.add_subparsers(dest="performance_command")
    performance_subparsers.add_parser("summary", help="Show tracking performance summary.")

    telegram_parser = subparsers.add_parser("telegram", help="Telegram bot interface.")
    telegram_subparsers = telegram_parser.add_subparsers(dest="telegram_command")
    telegram_subparsers.add_parser("run", help="Run the Telegram long-polling bot.")
    telegram_subparsers.add_parser(
        "daily-alert",
        help="Send the configured after-market watchlist alert.",
    )

    daily_parser = subparsers.add_parser("daily", help="Daily EOD workflow.")
    daily_subparsers = daily_parser.add_subparsers(dest="daily_command")
    daily_run_parser = daily_subparsers.add_parser("run", help="Run the full EOD workflow.")
    daily_run_parser.add_argument(
        "--date",
        type=_parse_cli_date,
        help="Workflow date, YYYY-MM-DD. Defaults to today.",
    )
    daily_report_parser = daily_subparsers.add_parser("report", help="Show a daily report.")
    daily_report_parser.add_argument(
        "--date",
        type=_parse_cli_date,
        required=True,
        help="Report date, YYYY-MM-DD.",
    )

    dashboard_parser = subparsers.add_parser("dashboard", help="Local web dashboard.")
    dashboard_subparsers = dashboard_parser.add_subparsers(dest="dashboard_command")
    dashboard_run_parser = dashboard_subparsers.add_parser("run", help="Run the local dashboard.")
    dashboard_run_parser.add_argument("--host", help="Host, defaults to config.")
    dashboard_run_parser.add_argument("--port", type=int, help="Port, defaults to config.")

    broker_parser = subparsers.add_parser("broker", help="Paper broker tools.")
    broker_subparsers = broker_parser.add_subparsers(dest="broker_command")
    paper_broker_parser = broker_subparsers.add_parser(
        "paper",
        help="Local SQLite paper broker.",
    )
    paper_broker_subparsers = paper_broker_parser.add_subparsers(dest="paper_broker_command")

    paper_place_parser = paper_broker_subparsers.add_parser(
        "place",
        help="Place a simulated paper broker order.",
    )
    paper_place_parser.add_argument("--symbol", required=True)
    paper_place_parser.add_argument(
        "--side",
        required=True,
        choices=[side.value for side in OrderSide],
    )
    paper_place_parser.add_argument("--qty", type=float, required=True)
    paper_place_parser.add_argument("--price", type=float, required=True)
    paper_place_parser.add_argument(
        "--type",
        choices=[order_type.value for order_type in OrderType],
        default=OrderType.MARKET.value,
    )
    paper_place_parser.add_argument("--stop", type=float, help="Protective stop for risk checks.")

    paper_broker_subparsers.add_parser("positions", help="Show paper broker positions.")
    paper_broker_subparsers.add_parser("orders", help="Show paper broker orders.")

    paper_decision_parser = paper_broker_subparsers.add_parser(
        "from-decision",
        help="Create a proposed paper order from a saved decision.",
    )
    paper_decision_parser.add_argument("--decision-id", type=int, required=True)
    paper_decision_parser.add_argument("--qty", type=float, required=True)
    paper_decision_parser.add_argument(
        "--price",
        type=float,
        help="Override decision entry trigger.",
    )
    paper_decision_parser.add_argument(
        "--type",
        choices=[order_type.value for order_type in OrderType],
        default=OrderType.MARKET.value,
    )
    paper_decision_parser.add_argument(
        "--confirm",
        action="store_true",
        help="Actually place the proposed paper order.",
    )

    risk_parser = subparsers.add_parser("risk", help="Risk and position sizing tools.")
    risk_subparsers = risk_parser.add_subparsers(dest="risk_command")

    size_parser = risk_subparsers.add_parser("size", help="Calculate risk-aware position size.")
    size_parser.add_argument("--capital", type=float, required=True, help="Total account capital.")
    size_parser.add_argument("--risk-pct", type=float, default=1.0, help="Risk percentage.")
    size_parser.add_argument("--entry", type=float, required=True, help="Entry price.")
    size_parser.add_argument("--stop", type=float, required=True, help="Stop-loss price.")
    size_parser.add_argument("--target-1", type=float, help="Optional target 1.")
    size_parser.add_argument("--target-2", type=float, help="Optional target 2.")
    size_parser.add_argument("--target-3", type=float, help="Optional target 3.")
    size_parser.add_argument(
        "--side",
        choices=["long", "short"],
        default="long",
        help="Position side.",
    )
    size_parser.add_argument(
        "--allow-fractional",
        action="store_true",
        help="Allow fractional quantity.",
    )

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI."""

    config = load_config()
    configure_logging(config.log_level)

    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "version":
        print(f"trade_commander {__version__}")
        return 0

    if args.command == "data":
        try:
            return _handle_data_command(args=args, config=config)
        except (
            CandleValidationError,
            CsvDataError,
            DataProviderError,
            SQLiteStorageError,
        ) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "providers":
        return _handle_providers_command(args)

    if args.command == "indicators":
        try:
            return _handle_indicators_command(args, config.database_url)
        except SQLiteStorageError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "regime":
        try:
            return _handle_regime_command(
                args=args,
                config=config,
            )
        except SQLiteStorageError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "strategies":
        try:
            return _handle_strategies_command(
                args=args,
                database_url=config.database_url,
                default_benchmark_symbol=config.benchmark_symbol,
                atr_pct_threshold=config.regime_atr_pct_threshold,
                shorting_enabled=config.shorting_enabled,
            )
        except SQLiteStorageError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "decide":
        try:
            return _handle_decide_command(
                args=args,
                config=config,
                risk_profile=_risk_profile_from_args(args, config),
            )
        except SQLiteStorageError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "scan":
        try:
            return _handle_ranked_scan_command(
                args=args,
                config=config,
                risk_profile=_risk_profile_from_args(args, config),
            )
        except SQLiteStorageError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "backtest":
        try:
            return _handle_backtest_command(args=args, config=config)
        except (SQLiteStorageError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "outcomes":
        try:
            return _handle_outcomes_command(args=args, database_url=config.database_url)
        except SQLiteStorageError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "paper":
        try:
            return _handle_paper_command(args=args, database_url=config.database_url)
        except (SQLiteStorageError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "performance":
        try:
            return _handle_performance_command(args=args, database_url=config.database_url)
        except SQLiteStorageError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "telegram":
        try:
            return _handle_telegram_command(args=args, config=config)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "daily":
        try:
            return _handle_daily_command(args=args, config=config)
        except (FileNotFoundError, SQLiteStorageError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "dashboard":
        return _handle_dashboard_command(args=args, config=config)

    if args.command == "broker":
        try:
            return _handle_broker_command(args=args, config=config)
        except (DecisionOrderError, PaperBrokerError, SQLiteStorageError, ValueError) as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 1

    if args.command == "risk":
        return _handle_risk_command(args)

    parser.print_help()
    return 0


def _parse_cli_date(value: str) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Use date format YYYY-MM-DD.") from exc


def _symbols_from_backtest_args(args: argparse.Namespace) -> list[str]:
    raw_symbols = args.symbols if args.symbols else args.symbol
    symbols = [symbol.strip().upper() for symbol in raw_symbols.split(",") if symbol.strip()]
    if not symbols:
        raise ValueError("At least one backtest symbol is required.")
    return symbols


def _handle_data_command(args: argparse.Namespace, config: AppConfig) -> int:
    storage = SQLiteStorage(config.database_url)

    if args.data_command == "init-db":
        storage.initialize()
        print(f"Initialized SQLite database: {config.database_url}")
        return 0

    if args.data_command == "ingest-csv":
        storage.initialize()
        interval = CandleInterval(args.interval)
        provider = CsvDataProvider(Path(args.file))
        candles = provider.get_candles(
            symbol=args.symbol,
            start_date=None,
            end_date=None,
            interval=interval,
        )
        inserted_count = storage.upsert_candles(candles)
        print(
            f"Ingested {inserted_count} candle(s) for {args.symbol.upper()} "
            f"({interval.value}) from {args.file}",
        )
        return 0

    if args.data_command == "show":
        storage.initialize()
        interval = CandleInterval(args.interval)
        candles = storage.get_candles(
            symbol=args.symbol,
            interval=interval,
            limit=args.limit,
        )
        _print_candles(candles)
        return 0

    if args.data_command == "fetch":
        storage.initialize()
        interval = CandleInterval(args.interval)
        candles = fetch_candles_from_provider(
            provider_name=args.provider,
            symbol=args.symbol,
            start_date=args.start,
            end_date=args.end,
            interval=interval,
        )
        inserted_count = storage.upsert_candles(candles)
        print(
            f"Fetched and stored {inserted_count} candle(s) for {args.symbol.upper()} "
            f"({interval.value}) from provider {args.provider!r}.",
        )
        print("Provider candles were validated and de-duplicated before storage.")
        return 0

    raise SystemExit("Missing data subcommand. See: python -m trade_commander data --help")


def _handle_providers_command(args: argparse.Namespace) -> int:
    if args.providers_command == "list":
        _print_provider_registrations(DEFAULT_PROVIDER_REGISTRY.list())
        return 0

    raise SystemExit(
        "Missing providers subcommand. See: python -m trade_commander providers --help",
    )


def _handle_indicators_command(args: argparse.Namespace, database_url: str) -> int:
    storage = SQLiteStorage(database_url)
    storage.initialize()

    if args.indicator_command == "compute":
        frame = compute_indicators_from_storage(
            storage=storage,
            symbol=args.symbol,
            interval=CandleInterval(args.interval),
        )
        _print_latest_indicator_row(frame)
        return 0

    raise SystemExit(
        "Missing indicators subcommand. See: python -m trade_commander indicators --help",
    )


def _handle_regime_command(
    args: argparse.Namespace,
    config: AppConfig,
) -> int:
    storage = SQLiteStorage(config.database_url)
    storage.initialize()
    benchmark_symbol = (args.benchmark or config.benchmark_symbol).upper()
    interval = CandleInterval(args.interval)

    if args.regime_command == "show":
        result = service_market_regime(
            storage=storage,
            config=config,
            benchmark_symbol=benchmark_symbol,
            interval=interval,
        )
        _print_regime_result(result)
        return 0

    if args.regime_command == "relative-strength":
        result = compute_relative_strength_from_storage(
            storage=storage,
            symbol=args.symbol,
            benchmark_symbol=benchmark_symbol,
            interval=interval,
        )
        _print_relative_strength_result(result)
        return 0

    raise SystemExit("Missing regime subcommand. See: python -m trade_commander regime --help")


def _handle_strategies_command(
    args: argparse.Namespace,
    database_url: str,
    default_benchmark_symbol: str,
    atr_pct_threshold: float,
    shorting_enabled: bool,
) -> int:
    storage = SQLiteStorage(database_url)
    storage.initialize()
    interval = CandleInterval(args.interval)

    if args.strategy_command == "scan":
        frame = compute_strategy_frame_from_storage(
            storage=storage,
            symbol=args.symbol,
            interval=interval,
        )
        if frame.empty:
            print(f"No candles found for {args.symbol.upper()}.")
            return 0

        benchmark_symbol = (args.benchmark or default_benchmark_symbol).upper()
        regime_context = detect_market_regime_from_storage(
            storage=storage,
            benchmark_symbol=benchmark_symbol,
            interval=interval,
            config=RegimeConfig(atr_pct_threshold=atr_pct_threshold),
        )
        candidates = scan_strategies(
            symbol=args.symbol,
            candles_with_indicators=frame,
            regime_context=regime_context,
            strategies=default_strategies(shorting_enabled=shorting_enabled),
        )
        _print_setup_candidates(candidates)
        return 0

    raise SystemExit(
        "Missing strategies subcommand. See: python -m trade_commander strategies --help",
    )


def _handle_decide_command(
    args: argparse.Namespace,
    config: AppConfig,
    risk_profile: RiskProfile | None,
) -> int:
    storage = SQLiteStorage(config.database_url)
    storage.initialize()
    decision = service_build_decision(
        storage=storage,
        config=config,
        symbol=args.symbol,
        benchmark_symbol=args.benchmark,
        interval=CandleInterval(args.interval),
        risk_profile=risk_profile,
    )
    _print_trade_decision(decision, risk_profile)
    return 0


def _handle_ranked_scan_command(
    args: argparse.Namespace,
    config: AppConfig,
    risk_profile: RiskProfile | None,
) -> int:
    storage = SQLiteStorage(config.database_url)
    storage.initialize()
    symbols = [symbol.strip().upper() for symbol in args.symbols.split(",") if symbol.strip()]
    ranked_decisions = service_scan_decisions(
        storage=storage,
        config=config,
        symbols=symbols,
        benchmark_symbol=args.benchmark,
        interval=CandleInterval(args.interval),
        risk_profile=risk_profile,
    )
    _print_ranked_decisions(ranked_decisions)
    if args.save:
        ids = storage.save_decisions(ranked_decisions)
        print(f"Saved {len(ids)} decision(s): {', '.join(str(item) for item in ids)}")
    return 0


def _handle_backtest_command(args: argparse.Namespace, config: AppConfig) -> int:
    storage = SQLiteStorage(config.database_url)
    storage.initialize()
    symbols = _symbols_from_backtest_args(args)
    strategies = build_backtest_strategies(
        strategy_key=args.strategy,
        shorting_enabled=config.shorting_enabled,
    )
    backtest_config = BacktestConfig(
        start_date=args.start,
        end_date=args.end,
        entry_mode=BacktestEntryMode(args.entry_mode),
        initial_capital=args.capital
        or config.risk_total_capital
        or config.backtest_initial_capital,
        risk_per_trade_pct=args.risk_pct or config.risk_per_trade_pct,
        max_holding_bars=args.max_holding_bars or config.backtest_max_holding_bars,
        max_entry_wait_bars=args.max_entry_wait_bars or config.backtest_max_entry_wait_bars,
        slippage_pct=args.slippage_pct
        if args.slippage_pct is not None
        else config.slippage_pct,
        transaction_cost_per_order=args.transaction_cost
        if args.transaction_cost is not None
        else config.brokerage_per_order,
        allow_fractional_quantity=config.allow_fractional_quantity,
        shorting_enabled=config.shorting_enabled,
    )
    result = run_backtest_from_storage(
        storage=storage,
        symbols=symbols,
        interval=CandleInterval(args.interval),
        strategies=strategies,
        config=backtest_config,
        strategy_key=args.strategy,
    )
    stored_count = storage.save_backtest_trades(result.trades)
    output_dir = (
        Path(args.output_dir).expanduser()
        if args.output_dir
        else config.backtest_report_dir
    )
    report_paths = write_backtest_reports(result, output_dir=output_dir)
    _print_backtest_result(result, report_paths, stored_count)
    return 0


def _handle_outcomes_command(args: argparse.Namespace, database_url: str) -> int:
    storage = SQLiteStorage(database_url)
    storage.initialize()

    if args.outcomes_command == "update":
        result = update_signal_outcomes(
            storage=storage,
            interval=CandleInterval(args.interval),
        )
        print(f"Updated {len(result.updated)} signal outcome(s).")
        if result.skipped:
            print("Skipped:")
            for message in result.skipped:
                print(f"- {message}")
        return 0

    raise SystemExit("Missing outcomes subcommand. See: python -m trade_commander outcomes --help")


def _handle_paper_command(args: argparse.Namespace, database_url: str) -> int:
    storage = SQLiteStorage(database_url)
    storage.initialize()

    if args.paper_command == "open":
        trade = storage.open_paper_trade(
            decision_id=args.decision_id,
            entry_price=args.entry_price,
            quantity=args.quantity,
            entry_date=args.entry_date or datetime.now(),
            notes=args.notes,
        )
        print(
            f"Opened paper trade {trade.id} for {trade.symbol}: "
            f"{_format_indicator_value(trade.quantity)} @ "
            f"{_format_indicator_value(trade.entry_price)}",
        )
        return 0

    if args.paper_command == "update":
        updated = service_update_open_paper_trades(
            storage=storage,
            interval=CandleInterval(args.interval),
        )
        print(f"Updated {updated} open paper trade(s).")
        return 0

    if args.paper_command == "list":
        status = None if args.status == "ALL" else PaperTradeStatus(args.status)
        _print_paper_trades(storage.list_paper_trades(status=status))
        return 0

    if args.paper_command == "close":
        trade = storage.get_paper_trade(args.trade_id)
        if trade is None:
            raise SQLiteStorageError(f"No paper trade found for id {args.trade_id}.")
        if trade.status is not PaperTradeStatus.OPEN:
            raise SQLiteStorageError(f"Paper trade {trade.id} is already {trade.status.value}.")
        decision = storage.get_decision(trade.decision_id)
        if decision is None:
            raise SQLiteStorageError(f"No saved decision found for id {trade.decision_id}.")
        closed = close_paper_trade(
            trade=trade,
            decision=decision,
            exit_price=args.exit_price,
            exit_date=args.exit_date or datetime.now(),
            reason=args.reason,
            notes=args.notes,
        )
        saved = storage.save_paper_trade(closed)
        print(
            f"Closed paper trade {saved.id}: PnL "
            f"{_format_optional_number(saved.realized_pnl)}, R "
            f"{_format_optional_number(saved.realized_r)}",
        )
        return 0

    raise SystemExit("Missing paper subcommand. See: python -m trade_commander paper --help")


def _handle_performance_command(args: argparse.Namespace, database_url: str) -> int:
    storage = SQLiteStorage(database_url)
    storage.initialize()

    if args.performance_command == "summary":
        summary = service_performance_summary(storage)
        _print_performance_summary(summary)
        return 0

    raise SystemExit(
        "Missing performance subcommand. See: python -m trade_commander performance --help",
    )


def _handle_telegram_command(args: argparse.Namespace, config: AppConfig) -> int:
    if args.telegram_command == "run":
        run_telegram_bot(config)
        return 0

    if args.telegram_command == "daily-alert":
        text = send_daily_alert(config)
        print(text)
        return 0

    raise SystemExit("Missing telegram subcommand. See: python -m trade_commander telegram --help")


def _handle_daily_command(args: argparse.Namespace, config: AppConfig) -> int:
    if args.daily_command == "run":
        result = run_daily_workflow(
            config=config,
            run_date=args.date.date() if args.date else None,
        )
        _print_daily_workflow_result(result)
        return 0

    if args.daily_command == "report":
        print(load_daily_report(config, args.date.date()))
        return 0

    raise SystemExit("Missing daily subcommand. See: python -m trade_commander daily --help")


def _handle_dashboard_command(args: argparse.Namespace, config: AppConfig) -> int:
    if args.dashboard_command == "run":
        run_dashboard(config=config, host=args.host, port=args.port)
        return 0

    raise SystemExit(
        "Missing dashboard subcommand. See: python -m trade_commander dashboard --help",
    )


def _handle_broker_command(args: argparse.Namespace, config: AppConfig) -> int:
    if args.broker_command != "paper":
        raise SystemExit("Missing broker subcommand. See: python -m trade_commander broker --help")

    storage = SQLiteStorage(config.database_url)
    broker = _paper_broker_from_config(storage=storage, config=config)

    if args.paper_broker_command == "place":
        order = Order(
            symbol=args.symbol,
            side=OrderSide(args.side),
            order_type=OrderType(args.type),
            quantity=args.qty,
            price=args.price,
            stop_price=args.stop,
        )
        _print_pre_trade_check(broker.check_order(order))
        placed = broker.place_order(order)
        _print_broker_order(placed)
        return 0

    if args.paper_broker_command == "positions":
        _print_broker_positions(broker.get_positions(), broker.get_cash())
        return 0

    if args.paper_broker_command == "orders":
        _print_broker_orders(broker.list_orders())
        return 0

    if args.paper_broker_command == "from-decision":
        storage.initialize()
        decision = storage.get_decision(args.decision_id)
        if decision is None:
            raise SQLiteStorageError(f"No saved decision found for id {args.decision_id}.")
        order = order_from_saved_decision(
            decision=decision,
            quantity=args.qty,
            price=args.price,
            order_type=OrderType(args.type),
        )
        print("Proposed paper order:")
        _print_broker_order(order)
        _print_pre_trade_check(broker.check_order(order))
        if not args.confirm:
            print("Not placed. Re-run with --confirm to place this paper order.")
            return 0
        placed = broker.place_order(order)
        print("Placed paper order:")
        _print_broker_order(placed)
        return 0

    raise SystemExit(
        "Missing paper broker subcommand. See: python -m trade_commander broker paper --help",
    )


def _handle_risk_command(args: argparse.Namespace) -> int:
    if args.risk_command == "size":
        result = size_manual_risk(
            capital=args.capital,
            risk_pct=args.risk_pct,
            entry=args.entry,
            stop=args.stop,
            side=SetupDirection.SHORT if args.side == "short" else SetupDirection.LONG,
            target_1=args.target_1,
            target_2=args.target_2,
            target_3=args.target_3,
            allow_fractional_quantity=args.allow_fractional,
        )
        _print_position_size_result(result)
        return 0

    raise SystemExit("Missing risk subcommand. See: python -m trade_commander risk --help")


def _risk_profile_from_args(args: argparse.Namespace, config: AppConfig) -> RiskProfile | None:
    return service_build_risk_profile(
        config=config,
        capital=getattr(args, "capital", None),
        risk_pct=getattr(args, "risk_pct", None),
        max_risk_amount=getattr(args, "max_risk_amount", None),
    )


def _paper_broker_from_config(storage: SQLiteStorage, config: AppConfig) -> PaperBroker:
    return PaperBroker(
        storage=storage,
        risk_profile=RiskProfile(
            total_capital=config.paper_broker_initial_cash,
            risk_per_trade_pct=config.risk_per_trade_pct,
            max_risk_per_trade_amount=config.max_risk_per_trade_amount,
            max_positions=config.max_positions,
            max_sector_exposure_pct=config.max_sector_exposure_pct,
            max_total_open_risk_pct=config.max_total_open_risk_pct,
            max_daily_loss_pct=config.max_daily_loss_pct,
            allow_fractional_quantity=config.allow_fractional_quantity,
            brokerage_per_order=config.brokerage_per_order,
            slippage_pct=config.slippage_pct,
        ),
        initial_cash=config.paper_broker_initial_cash,
        decision_max_age_days=config.broker_decision_max_age_days,
    )


def _print_provider_registrations(registrations: Sequence[ProviderRegistration]) -> None:
    columns = [
        "name",
        "class",
        "available",
        "required_env",
        "missing_deps",
        "intervals",
        "markets",
        "prices",
        "notes",
    ]
    print("\t".join(columns))
    for registration in registrations:
        missing_dependencies = registration.missing_dependencies()
        missing_env_vars = registration.missing_env_vars(os.environ)
        available = registration.available()
        print(
            "\t".join(
                [
                    registration.name,
                    registration.provider_class.__name__,
                    "YES" if available else "NO",
                    ",".join(registration.required_env_vars) or "none",
                    ",".join(missing_dependencies) or "none",
                    ",".join(interval.value for interval in registration.supported_intervals),
                    ",".join(registration.supported_markets),
                    registration.price_adjustment,
                    _provider_notes(registration, missing_dependencies, missing_env_vars),
                ],
            ),
        )


def _provider_notes(
    registration: ProviderRegistration,
    missing_dependencies: Sequence[str],
    missing_env_vars: Sequence[str],
) -> str:
    notes = [registration.notes] if registration.notes else []
    if missing_dependencies:
        notes.append(f"missing optional dependency: {', '.join(missing_dependencies)}")
    if missing_env_vars:
        notes.append(f"missing env: {', '.join(missing_env_vars)}")
    return " | ".join(notes)


def _print_broker_order(order: Order) -> None:
    print(f"Order ID: {order.order_id or 'PROPOSED'}")
    print(f"Symbol: {order.symbol}")
    print(f"Side: {order.side.value}")
    print(f"Type: {order.order_type.value}")
    print(f"Quantity: {_format_indicator_value(order.quantity)}")
    print(f"Price: {_format_optional_number(order.price)}")
    print(f"Stop: {_format_optional_number(order.stop_price)}")
    print(f"Status: {order.status.value}")
    if order.decision_id is not None:
        print(f"Decision ID: {order.decision_id}")
    if order.filled_at is not None:
        print(f"Filled At: {order.filled_at.isoformat()}")
        print(f"Filled Quantity: {_format_indicator_value(order.filled_quantity)}")
        print(f"Average Fill: {_format_optional_number(order.average_fill_price)}")
    if order.realized_pnl is not None:
        print(f"Realized PnL: {_format_indicator_value(order.realized_pnl)}")
    if order.rejection_reason:
        print(f"Rejection: {order.rejection_reason}")
    if order.notes:
        print(f"Notes: {order.notes}")


def _print_pre_trade_check(result: PreTradeCheckResult) -> None:
    print(f"Pre-trade check: {'PASS' if result.accepted else 'REJECT'}")
    print(f"Order Value: {_format_indicator_value(result.order_value)}")
    print(f"Estimated Open Risk: {_format_optional_number(result.estimated_open_risk)}")
    if result.violations:
        print("Violations:")
        for violation in result.violations:
            print(f"- {violation.code}: {violation.message}")
    if result.warnings:
        print("Warnings:")
        for warning in result.warnings:
            print(f"- {warning}")


def _print_broker_orders(orders: Sequence[Order]) -> None:
    if not orders:
        print("No paper broker orders found.")
        return

    columns = [
        "order_id",
        "symbol",
        "side",
        "type",
        "qty",
        "price",
        "stop",
        "status",
        "decision_id",
        "filled_at",
        "realized_pnl",
        "rejection",
    ]
    print("\t".join(columns))
    for order in orders:
        print(
            "\t".join(
                [
                    order.order_id or "",
                    order.symbol,
                    order.side.value,
                    order.order_type.value,
                    _format_indicator_value(order.quantity),
                    _format_optional_number(order.price),
                    _format_optional_number(order.stop_price),
                    order.status.value,
                    str(order.decision_id) if order.decision_id is not None else "N/A",
                    order.filled_at.isoformat() if order.filled_at else "N/A",
                    _format_optional_number(order.realized_pnl),
                    order.rejection_reason or "",
                ],
            ),
        )


def _print_broker_positions(positions: Sequence[BrokerPosition], cash: float) -> None:
    print(f"Cash: {_format_indicator_value(cash)}")
    if not positions:
        print("No paper broker positions found.")
        return

    columns = ["symbol", "qty", "avg_price", "stop", "open_risk", "realized_pnl"]
    print("\t".join(columns))
    for position in positions:
        print(
            "\t".join(
                [
                    position.symbol,
                    _format_indicator_value(position.quantity),
                    _format_indicator_value(position.average_price),
                    _format_optional_number(position.stop_price),
                    _format_optional_number(position.open_risk),
                    _format_indicator_value(position.realized_pnl),
                ],
            ),
        )


def _print_candles(candles: Sequence[Candle]) -> None:
    if not candles:
        print("No candles found.")
        return

    print("timestamp\tsymbol\tinterval\topen\thigh\tlow\tclose\tvolume\tsource")
    for candle in candles:
        print(
            "\t".join(
                [
                    candle.timestamp.isoformat(),
                    candle.asset_symbol,
                    candle.interval.value,
                    str(candle.open),
                    str(candle.high),
                    str(candle.low),
                    str(candle.close),
                    str(candle.volume),
                    candle.source.value,
                ],
            ),
        )


def _print_latest_indicator_row(frame: IndicatorFrame) -> None:
    if frame.empty:
        print("No candles found.")
        return

    latest = frame.iloc[-1]
    print("\t".join(INDICATOR_FRAME_COLUMNS))
    print("\t".join(_format_indicator_value(latest[column]) for column in INDICATOR_FRAME_COLUMNS))


def _format_indicator_value(value: object) -> str:
    if hasattr(value, "isoformat") and not isinstance(value, Real):
        return str(value.isoformat())

    if isinstance(value, Real):
        number = float(value)
        if math.isnan(number):
            return "NaN"
        if math.isinf(number):
            return "inf" if number > 0 else "-inf"
        if number.is_integer():
            return str(int(number))
        return f"{number:.6f}".rstrip("0").rstrip(".")

    return str(value)


def _print_regime_result(result: RegimeResult) -> None:
    columns = [
        "regime",
        "benchmark",
        "interval",
        "close",
        "ema20",
        "ema50",
        "ema50_slope",
        "adx14",
        "atr_pct",
        "message",
    ]
    values = [
        result.regime.value,
        result.benchmark_symbol,
        result.interval.value,
        _format_optional_number(result.close),
        _format_optional_number(result.ema20),
        _format_optional_number(result.ema50),
        _format_optional_number(result.ema50_slope),
        _format_optional_number(result.adx14),
        _format_optional_number(result.atr_pct),
        result.message,
    ]
    print("\t".join(columns))
    print("\t".join(values))


def _print_relative_strength_result(result: RelativeStrengthResult) -> None:
    columns = [
        "symbol",
        "benchmark",
        "interval",
        "score",
        "asset_return_20",
        "benchmark_return_20",
        "asset_return_60",
        "benchmark_return_60",
        "relative_return_20",
        "relative_return_60",
        "message",
    ]
    values = [
        result.symbol,
        result.benchmark_symbol,
        result.interval.value,
        _format_optional_number(result.score),
        _format_optional_number(result.asset_return_20),
        _format_optional_number(result.benchmark_return_20),
        _format_optional_number(result.asset_return_60),
        _format_optional_number(result.benchmark_return_60),
        _format_optional_number(result.relative_return_20),
        _format_optional_number(result.relative_return_60),
        result.message,
    ]
    print("\t".join(columns))
    print("\t".join(values))


def _format_optional_number(value: float | None) -> str:
    if value is None:
        return "N/A"
    return _format_indicator_value(value)


def _print_setup_candidates(candidates: Sequence[SetupCandidate]) -> None:
    if not candidates:
        print("No setup candidates found.")
        return

    columns = [
        "symbol",
        "strategy",
        "direction",
        "setup_type",
        "trigger_price",
        "suggested_stop",
        "target_1",
        "target_2",
        "invalidation_price",
        "raw_score",
        "reasons",
        "warnings",
        "created_at",
        "metadata",
    ]
    print("\t".join(columns))
    for candidate in candidates:
        print(
            "\t".join(
                [
                    candidate.symbol,
                    candidate.strategy_name,
                    candidate.direction.value,
                    candidate.setup_type,
                    _format_indicator_value(candidate.trigger_price),
                    _format_indicator_value(candidate.suggested_stop),
                    _format_indicator_value(candidate.target_1),
                    _format_indicator_value(candidate.target_2),
                    _format_indicator_value(candidate.invalidation_price),
                    _format_indicator_value(candidate.raw_score),
                    " | ".join(candidate.reasons),
                    " | ".join(candidate.warnings),
                    candidate.created_at.isoformat(),
                    json.dumps(candidate.metadata, sort_keys=True),
                ],
            ),
        )


def _print_trade_decision(
    decision: TradeDecision,
    risk_profile: RiskProfile | None = None,
) -> None:
    print(format_trade_decision(decision, risk_profile=risk_profile))


def _print_ranked_decisions(decisions: Sequence[TradeDecision]) -> None:
    if not decisions:
        print("No symbols supplied.")
        return

    columns = [
        "rank",
        "asset",
        "decision",
        "conviction",
        "score",
        "primary_strategy",
        "entry",
        "sl",
        "target_1",
        "rr_t1",
        "regime",
        "qty",
        "risk",
        "warnings",
    ]
    print("\t".join(columns))
    for rank, decision in enumerate(decisions, start=1):
        print(
            "\t".join(
                [
                    str(rank),
                    decision.symbol,
                    decision.decision.value,
                    decision.conviction.value,
                    _format_indicator_value(decision.score),
                    decision.primary_strategy or "N/A",
                    _format_optional_number(decision.entry_trigger),
                    _format_optional_number(decision.stop_loss),
                    _format_optional_number(decision.target_1),
                    _format_optional_number(decision.risk_reward_to_t1),
                    decision.regime.value,
                    _format_position_quantity(decision.position_size),
                    _format_position_risk(decision.position_size),
                    " | ".join(decision.warnings),
                ],
            ),
        )


def _print_backtest_result(
    result: BacktestResult,
    report_paths: BacktestReportPaths,
    stored_count: int,
) -> None:
    metrics = result.metrics
    print(f"Backtest: {result.strategy_key} on {', '.join(result.symbols) or 'N/A'}")
    print(f"Run ID: {result.run_id}")
    print(f"Trades: {metrics.total_trades}")
    print(f"Win rate: {_format_backtest_percent(metrics.win_rate)}")
    print(f"Expectancy: {_format_indicator_value(metrics.expectancy)}")
    print(f"Profit factor: {_format_backtest_float(metrics.profit_factor)}")
    print(f"Max drawdown: {_format_backtest_percent(metrics.max_drawdown)}")
    print(f"Return on capital: {_format_backtest_percent(metrics.return_on_capital)}")
    if metrics.best_trade is not None:
        print(
            "Best trade: "
            f"{metrics.best_trade.symbol} {metrics.best_trade.strategy} "
            f"{_format_indicator_value(metrics.best_trade.pnl)}",
        )
    if metrics.worst_trade is not None:
        print(
            "Worst trade: "
            f"{metrics.worst_trade.symbol} {metrics.worst_trade.strategy} "
            f"{_format_indicator_value(metrics.worst_trade.pnl)}",
        )
    _print_strategy_metrics(result.metrics_by_strategy)
    print(f"Stored trades: {stored_count}")
    print(f"CSV report: {report_paths.csv_path}")
    print(f"Markdown report: {report_paths.markdown_path}")
    if result.messages:
        print("Messages:")
        for message in result.messages:
            print(f"- {message}")


def _print_daily_workflow_result(result: DailyWorkflowResult) -> None:
    print(f"Daily EOD workflow: {result.run_date.isoformat()}")
    print(f"Watchlist symbols: {len(result.watchlist)}")
    print(f"Market regime: {result.regime.regime.value}")
    print(f"Decisions generated: {len(result.decisions)}")
    print(f"Decisions saved: {len(result.decision_ids)}")
    print(f"Outcomes updated: {result.outcomes_updated}")
    print(f"Paper trades updated: {result.paper_trades_updated}")
    print(f"Telegram summary sent: {'YES' if result.telegram_sent else 'NO'}")
    print(f"Markdown report: {result.report_paths.markdown_path}")
    print(f"CSV report: {result.report_paths.csv_path}")
    if result.messages:
        print("Messages:")
        for message in result.messages:
            print(f"- {message}")


def _print_paper_trades(trades: Sequence[PaperTrade]) -> None:
    if not trades:
        print("No paper trades found.")
        return

    columns = [
        "id",
        "symbol",
        "decision_id",
        "status",
        "entry_date",
        "entry_price",
        "quantity",
        "stop_loss",
        "target_1",
        "target_2",
        "exit_date",
        "exit_price",
        "exit_reason",
        "realized_pnl",
        "realized_r",
        "notes",
    ]
    print("\t".join(columns))
    for trade in trades:
        print(
            "\t".join(
                [
                    str(trade.id),
                    trade.symbol,
                    str(trade.decision_id),
                    trade.status.value,
                    trade.entry_date.isoformat(),
                    _format_indicator_value(trade.entry_price),
                    _format_indicator_value(trade.quantity),
                    _format_optional_number(trade.stop_loss),
                    _format_optional_number(trade.target_1),
                    _format_optional_number(trade.target_2),
                    trade.exit_date.isoformat() if trade.exit_date else "N/A",
                    _format_optional_number(trade.exit_price),
                    trade.exit_reason or "N/A",
                    _format_optional_number(trade.realized_pnl),
                    _format_optional_number(trade.realized_r),
                    trade.notes or "",
                ],
            ),
        )


def _print_performance_summary(summary: PerformanceSummary) -> None:
    print("Performance Summary")
    print("By strategy:")
    if summary.by_strategy:
        print("strategy\tsignals\twin_rate_10d\tavg_outcome_10d\tavg_realized_r\tpaper_trades")
        for row in summary.by_strategy:
            print(
                "\t".join(
                    [
                        row.strategy,
                        str(row.signals),
                        _format_backtest_percent(row.win_rate_10d),
                        _format_indicator_value(row.average_outcome_10d),
                        _format_optional_number(row.average_realized_r),
                        str(row.paper_trades),
                    ],
                ),
            )
    else:
        print("No tracked signals yet.")

    print("Best symbols:")
    _print_symbol_performance(summary.best_symbols)
    print("Worst symbols:")
    _print_symbol_performance(summary.worst_symbols)

    print("Signals by score bucket:")
    print("bucket\tsignals\twin_rate_10d\tavg_outcome_10d")
    for row in summary.by_score_bucket:
        print(
            "\t".join(
                [
                    row.bucket,
                    str(row.signals),
                    _format_backtest_percent(row.win_rate_10d),
                    _format_indicator_value(row.average_outcome_10d),
                ],
            ),
        )


def _print_symbol_performance(rows: Sequence[SymbolPerformance]) -> None:
    row_list = list(rows)
    if not row_list:
        print("symbol\tsignals\tavg_outcome_10d")
        print("N/A\t0\t0")
        return
    print("symbol\tsignals\tavg_outcome_10d")
    for row in row_list:
        print(
            "\t".join(
                [
                    row.symbol,
                    str(row.signals),
                    _format_indicator_value(row.average_outcome_10d),
                ],
            ),
        )


def _print_strategy_metrics(metrics_by_strategy: dict[str, BacktestMetrics]) -> None:
    if len(metrics_by_strategy) <= 1:
        return

    print("Strategy comparison:")
    print("strategy\ttrades\twin_rate\texpectancy\tprofit_factor\treturn")
    for strategy, metrics in sorted(metrics_by_strategy.items()):
        print(
            "\t".join(
                [
                    strategy,
                    str(metrics.total_trades),
                    _format_backtest_percent(metrics.win_rate),
                    _format_indicator_value(metrics.expectancy),
                    _format_backtest_float(metrics.profit_factor),
                    _format_backtest_percent(metrics.return_on_capital),
                ],
            ),
        )


def _format_backtest_percent(value: float) -> str:
    return f"{_format_backtest_float(value)}%"


def _format_backtest_float(value: float) -> str:
    if math.isinf(value):
        return "inf"
    return _format_indicator_value(value)


def _print_position_size_result(result: PositionSizeResult) -> None:
    print(f"Accepted: {'YES' if result.accepted else 'NO'}")
    print(f"Side: {result.side.value}")
    print(f"Quantity: {_format_indicator_value(result.quantity)}")
    print(f"Entry: {_format_optional_number(result.entry)}")
    print(f"Stop: {_format_optional_number(result.stop)}")
    print(f"Risk/Share: {_format_optional_number(result.risk_per_share)}")
    print(f"Max Risk Amount: {_format_indicator_value(result.max_risk_amount)}")
    print(f"Adjusted Risk Amount: {_format_indicator_value(result.adjusted_risk_amount)}")
    print(f"Actual Risk Amount: {_format_indicator_value(result.actual_risk_amount)}")
    print(f"Capital Required: {_format_indicator_value(result.capital_required)}")
    print(f"Total Estimated Cost: {_format_indicator_value(result.total_estimated_cost)}")
    print(
        "Risk-Reward: "
        f"T1 {_format_optional_number(result.risk_reward_to_t1)}, "
        f"T2 {_format_optional_number(result.risk_reward_to_t2)}, "
        f"T3 {_format_optional_number(result.risk_reward_to_t3)}",
    )
    print(f"Risk Multiplier: {_format_indicator_value(result.risk_multiplier)}")
    print("Violations:")
    if result.violations:
        for violation in result.violations:
            print(f"- {violation.code}: {violation.message}")
    else:
        print("- None")
    print("Warnings:")
    if result.warnings:
        for warning in result.warnings:
            print(f"- {warning}")
    else:
        print("- None")


def _print_position_size_block(result: PositionSizeResult) -> None:
    print(f"Position Accepted: {'YES' if result.accepted else 'NO'}")
    print(f"Quantity: {_format_indicator_value(result.quantity)}")
    print(f"Actual Risk Amount: {_format_indicator_value(result.actual_risk_amount)}")
    print(f"Capital Required: {_format_indicator_value(result.capital_required)}")
    print(f"Risk/Share: {_format_optional_number(result.risk_per_share)}")
    print(f"Risk Multiplier: {_format_indicator_value(result.risk_multiplier)}")
    if result.violations:
        print("Risk Violations:")
        for violation in result.violations:
            print(f"- {violation.code}: {violation.message}")


def _format_position_quantity(result: PositionSizeResult | None) -> str:
    if result is None:
        return "N/A"
    return _format_indicator_value(result.quantity)


def _format_position_risk(result: PositionSizeResult | None) -> str:
    if result is None:
        return "N/A"
    return _format_indicator_value(result.actual_risk_amount)
