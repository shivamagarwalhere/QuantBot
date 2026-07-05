"""Backtesting models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from trade_commander.domain import SetupDirection


class BacktestEntryMode(StrEnum):
    """Supported backtest entry assumptions."""

    NEXT_OPEN = "next_open"
    TRIGGER_PRICE = "trigger_price"


class BacktestExitReason(StrEnum):
    """Reasons a simulated trade can close."""

    STOP_LOSS = "stop_loss"
    TARGET_1 = "target_1"
    TARGET_2 = "target_2"
    INVALIDATION = "invalidation"
    TIME_EXIT = "time_exit"
    END_OF_DATA = "end_of_data"


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    """Simulation assumptions for deterministic historical tests."""

    start_date: datetime | None = None
    end_date: datetime | None = None
    entry_mode: BacktestEntryMode = BacktestEntryMode.TRIGGER_PRICE
    initial_capital: float = 100000.0
    risk_per_trade_pct: float = 1.0
    max_holding_bars: int = 20
    max_entry_wait_bars: int = 5
    slippage_pct: float = 0.0
    transaction_cost_per_order: float = 0.0
    allow_fractional_quantity: bool = False
    shorting_enabled: bool = False


@dataclass(frozen=True, slots=True)
class BacktestTrade:
    """One completed simulated trade."""

    run_id: str
    symbol: str
    strategy: str
    direction: SetupDirection
    signal_date: datetime
    entry_date: datetime
    exit_date: datetime
    entry: float
    exit: float
    stop: float
    target: float
    quantity: float
    pnl: float
    pnl_pct: float
    r_multiple: float
    exit_reason: BacktestExitReason
    holding_bars: int
    transaction_cost: float


@dataclass(frozen=True, slots=True)
class BacktestMetrics:
    """Performance summary for a set of simulated trades."""

    total_trades: int
    win_rate: float
    average_win: float
    average_loss: float
    expectancy: float
    profit_factor: float
    max_drawdown: float
    average_holding_period: float
    best_trade: BacktestTrade | None
    worst_trade: BacktestTrade | None
    return_on_capital: float


@dataclass(frozen=True, slots=True)
class BacktestResult:
    """Completed backtest output."""

    run_id: str
    symbols: list[str]
    strategy_key: str
    config: BacktestConfig
    trades: list[BacktestTrade]
    metrics: BacktestMetrics
    metrics_by_strategy: dict[str, BacktestMetrics] = field(default_factory=dict)
    messages: list[str] = field(default_factory=list)
