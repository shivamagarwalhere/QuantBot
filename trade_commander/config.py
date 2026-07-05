"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Runtime configuration with local-first, safe defaults."""

    environment: str
    default_market: str
    database_url: str
    data_dir: Path
    log_level: str
    benchmark_symbol: str
    regime_atr_pct_threshold: float
    shorting_enabled: bool
    min_risk_reward_to_t1: float
    scoring_max_atr_pct: float
    risk_total_capital: float | None
    risk_per_trade_pct: float
    max_risk_per_trade_amount: float | None
    max_positions: int
    max_sector_exposure_pct: float
    max_total_open_risk_pct: float
    max_daily_loss_pct: float
    allow_fractional_quantity: bool
    brokerage_per_order: float
    slippage_pct: float
    backtest_initial_capital: float
    backtest_max_holding_bars: int
    backtest_max_entry_wait_bars: int
    backtest_report_dir: Path
    telegram_enabled: bool
    telegram_bot_token: str | None
    telegram_allowed_user_ids: frozenset[int]
    watchlist_path: Path
    daily_report_dir: Path
    external_data_enabled: bool
    dashboard_host: str
    dashboard_port: int
    dashboard_auth_username: str | None
    dashboard_auth_password: str | None
    paper_broker_initial_cash: float
    broker_decision_max_age_days: int
    enable_real_broker: bool
    enable_live_orders: bool
    require_manual_confirmation: bool


def _env_bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw_value = env.get(key)
    if raw_value is None:
        return default

    return raw_value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_float(env: Mapping[str, str], key: str, default: float) -> float:
    raw_value = env.get(key)
    if raw_value is None:
        return default

    try:
        return float(raw_value)
    except ValueError:
        return default


def _env_optional_float(env: Mapping[str, str], key: str) -> float | None:
    raw_value = env.get(key)
    if raw_value is None or not raw_value.strip():
        return None

    try:
        return float(raw_value)
    except ValueError:
        return None


def _env_int(env: Mapping[str, str], key: str, default: int) -> int:
    raw_value = env.get(key)
    if raw_value is None:
        return default

    try:
        return int(raw_value)
    except ValueError:
        return default


def _env_int_set(env: Mapping[str, str], key: str) -> frozenset[int]:
    raw_value = env.get(key)
    if raw_value is None or not raw_value.strip():
        return frozenset()

    values: set[int] = set()
    for item in raw_value.split(","):
        stripped = item.strip()
        if not stripped:
            continue
        try:
            values.add(int(stripped))
        except ValueError:
            continue
    return frozenset(values)


def load_config(env: Mapping[str, str] | None = None) -> AppConfig:
    """Load app configuration from environment variables.

    Defaults favor local development and CSV/SQLite workflows. External data
    access is opt-in so the trading app remains deterministic by default.
    """

    source = os.environ if env is None else env

    return AppConfig(
        environment=source.get("TRADE_COMMANDER_ENV", "local"),
        default_market=source.get("TRADE_COMMANDER_DEFAULT_MARKET", "IN_EQUITY"),
        database_url=source.get("TRADE_COMMANDER_DATABASE_URL", "sqlite:///trade_commander.sqlite3"),
        data_dir=Path(source.get("TRADE_COMMANDER_DATA_DIR", "sample_data")).expanduser(),
        log_level=source.get("TRADE_COMMANDER_LOG_LEVEL", "INFO").upper(),
        benchmark_symbol=source.get("TRADE_COMMANDER_BENCHMARK_SYMBOL", "NIFTY").upper(),
        regime_atr_pct_threshold=_env_float(
            source,
            "TRADE_COMMANDER_REGIME_ATR_PCT_THRESHOLD",
            0.03,
        ),
        shorting_enabled=_env_bool(source, "TRADE_COMMANDER_SHORTING_ENABLED", False),
        min_risk_reward_to_t1=_env_float(
            source,
            "TRADE_COMMANDER_MIN_RISK_REWARD_TO_T1",
            1.5,
        ),
        scoring_max_atr_pct=_env_float(source, "TRADE_COMMANDER_SCORING_MAX_ATR_PCT", 0.08),
        risk_total_capital=_env_optional_float(source, "TRADE_COMMANDER_TOTAL_CAPITAL"),
        risk_per_trade_pct=_env_float(source, "TRADE_COMMANDER_RISK_PER_TRADE_PCT", 1.0),
        max_risk_per_trade_amount=_env_optional_float(
            source,
            "TRADE_COMMANDER_MAX_RISK_PER_TRADE_AMOUNT",
        ),
        max_positions=_env_int(source, "TRADE_COMMANDER_MAX_POSITIONS", 5),
        max_sector_exposure_pct=_env_float(
            source,
            "TRADE_COMMANDER_MAX_SECTOR_EXPOSURE_PCT",
            25.0,
        ),
        max_total_open_risk_pct=_env_float(
            source,
            "TRADE_COMMANDER_MAX_TOTAL_OPEN_RISK_PCT",
            5.0,
        ),
        max_daily_loss_pct=_env_float(source, "TRADE_COMMANDER_MAX_DAILY_LOSS_PCT", 3.0),
        allow_fractional_quantity=_env_bool(
            source,
            "TRADE_COMMANDER_ALLOW_FRACTIONAL_QUANTITY",
            False,
        ),
        brokerage_per_order=_env_float(source, "TRADE_COMMANDER_BROKERAGE_PER_ORDER", 0.0),
        slippage_pct=_env_float(source, "TRADE_COMMANDER_SLIPPAGE_PCT", 0.0),
        backtest_initial_capital=_env_float(
            source,
            "TRADE_COMMANDER_BACKTEST_INITIAL_CAPITAL",
            100000.0,
        ),
        backtest_max_holding_bars=_env_int(
            source,
            "TRADE_COMMANDER_BACKTEST_MAX_HOLDING_BARS",
            20,
        ),
        backtest_max_entry_wait_bars=_env_int(
            source,
            "TRADE_COMMANDER_BACKTEST_MAX_ENTRY_WAIT_BARS",
            5,
        ),
        backtest_report_dir=Path(
            source.get("TRADE_COMMANDER_BACKTEST_REPORT_DIR", "reports/backtests"),
        ).expanduser(),
        telegram_enabled=_env_bool(source, "TRADE_COMMANDER_TELEGRAM_ENABLED", False),
        telegram_bot_token=source.get("TELEGRAM_BOT_TOKEN") or None,
        telegram_allowed_user_ids=_env_int_set(source, "TELEGRAM_ALLOWED_USER_IDS"),
        watchlist_path=Path(source.get("TRADE_COMMANDER_WATCHLIST_FILE", "watchlist.yaml")),
        daily_report_dir=Path(
            source.get("TRADE_COMMANDER_DAILY_REPORT_DIR", "reports/daily"),
        ).expanduser(),
        external_data_enabled=_env_bool(source, "TRADE_COMMANDER_EXTERNAL_DATA_ENABLED", False),
        dashboard_host=source.get("TRADE_COMMANDER_DASHBOARD_HOST", "127.0.0.1"),
        dashboard_port=_env_int(source, "TRADE_COMMANDER_DASHBOARD_PORT", 8000),
        dashboard_auth_username=source.get("TRADE_COMMANDER_DASHBOARD_AUTH_USERNAME") or None,
        dashboard_auth_password=source.get("TRADE_COMMANDER_DASHBOARD_AUTH_PASSWORD") or None,
        paper_broker_initial_cash=_env_float(
            source,
            "TRADE_COMMANDER_PAPER_BROKER_INITIAL_CASH",
            100000.0,
        ),
        broker_decision_max_age_days=_env_int(
            source,
            "TRADE_COMMANDER_BROKER_DECISION_MAX_AGE_DAYS",
            5,
        ),
        enable_real_broker=_env_bool(source, "ENABLE_REAL_BROKER", False),
        enable_live_orders=_env_bool(source, "ENABLE_LIVE_ORDERS", False),
        require_manual_confirmation=_env_bool(source, "REQUIRE_MANUAL_CONFIRMATION", True),
    )
