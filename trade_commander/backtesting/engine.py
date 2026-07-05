"""Deterministic no-look-ahead backtesting engine."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

import pandas as pd

from trade_commander.domain import (
    Candle,
    CandleInterval,
    RiskProfile,
    SetupCandidate,
    SetupDirection,
)
from trade_commander.risk import size_position
from trade_commander.storage import SQLiteStorage
from trade_commander.strategies import Strategy, compute_strategy_frame

from .models import (
    BacktestConfig,
    BacktestEntryMode,
    BacktestExitReason,
    BacktestMetrics,
    BacktestResult,
    BacktestTrade,
)


@dataclass(frozen=True, slots=True)
class _Entry:
    index: int
    price: float


@dataclass(frozen=True, slots=True)
class _Exit:
    index: int
    price: float
    reason: BacktestExitReason


def run_backtest_from_storage(
    storage: SQLiteStorage,
    symbols: Sequence[str],
    interval: CandleInterval,
    strategies: Sequence[Strategy],
    config: BacktestConfig,
    strategy_key: str,
    run_id: str | None = None,
) -> BacktestResult:
    """Load candles from SQLite and run a combined backtest."""

    normalized_symbols = [symbol.strip().upper() for symbol in symbols if symbol.strip()]
    actual_run_id = run_id or _make_run_id(normalized_symbols, strategy_key)
    trades: list[BacktestTrade] = []
    messages: list[str] = []

    for symbol in normalized_symbols:
        candles = storage.list_candles(symbol=symbol, interval=interval)
        if not candles:
            messages.append(f"No candles found for {symbol} ({interval.value}).")
            continue
        result = run_backtest(
            candles=candles,
            symbol=symbol,
            strategies=strategies,
            config=config,
            strategy_key=strategy_key,
            run_id=actual_run_id,
        )
        trades.extend(result.trades)
        messages.extend(result.messages)

    return _build_result(
        run_id=actual_run_id,
        symbols=normalized_symbols,
        strategy_key=strategy_key,
        config=config,
        trades=trades,
        messages=messages,
        strategy_names=_strategy_names(strategies),
    )


def run_backtest(
    candles: Sequence[Candle],
    symbol: str,
    strategies: Sequence[Strategy],
    config: BacktestConfig,
    strategy_key: str = "custom",
    run_id: str | None = None,
) -> BacktestResult:
    """Run strategies over historical candles without using future bars for signals."""

    _validate_config(config)
    normalized_symbol = symbol.upper()
    actual_run_id = run_id or _make_run_id([normalized_symbol], strategy_key)
    frame = compute_strategy_frame(candles)
    if frame.empty:
        return _build_result(
            run_id=actual_run_id,
            symbols=[normalized_symbol],
            strategy_key=strategy_key,
            config=config,
            trades=[],
            messages=[f"No candles found for {normalized_symbol}."],
            strategy_names=_strategy_names(strategies),
        )

    trades: list[BacktestTrade] = []
    for strategy in strategies:
        trades.extend(
            _run_strategy(
                frame=frame,
                symbol=normalized_symbol,
                strategy=strategy,
                config=config,
                run_id=actual_run_id,
            ),
        )

    return _build_result(
        run_id=actual_run_id,
        symbols=[normalized_symbol],
        strategy_key=strategy_key,
        config=config,
        trades=trades,
        messages=[],
        strategy_names=_strategy_names(strategies),
    )


def calculate_metrics(
    trades: Sequence[BacktestTrade],
    initial_capital: float,
) -> BacktestMetrics:
    """Calculate deterministic backtest performance metrics."""

    if not trades:
        return BacktestMetrics(
            total_trades=0,
            win_rate=0.0,
            average_win=0.0,
            average_loss=0.0,
            expectancy=0.0,
            profit_factor=0.0,
            max_drawdown=0.0,
            average_holding_period=0.0,
            best_trade=None,
            worst_trade=None,
            return_on_capital=0.0,
        )

    pnl_values = [trade.pnl for trade in trades]
    wins = [pnl for pnl in pnl_values if pnl > 0]
    losses = [pnl for pnl in pnl_values if pnl < 0]
    gross_wins = sum(wins)
    gross_losses = abs(sum(losses))
    profit_factor = gross_wins / gross_losses if gross_losses else (float("inf") if wins else 0.0)
    total_pnl = sum(pnl_values)

    return BacktestMetrics(
        total_trades=len(trades),
        win_rate=_round(len(wins) / len(trades) * 100),
        average_win=_round(sum(wins) / len(wins)) if wins else 0.0,
        average_loss=_round(sum(losses) / len(losses)) if losses else 0.0,
        expectancy=_round(total_pnl / len(trades)),
        profit_factor=_round(profit_factor),
        max_drawdown=_round(_max_drawdown_pct(pnl_values, initial_capital)),
        average_holding_period=_round(
            sum(trade.holding_bars for trade in trades) / len(trades),
        ),
        best_trade=max(trades, key=lambda trade: trade.pnl),
        worst_trade=min(trades, key=lambda trade: trade.pnl),
        return_on_capital=_round(total_pnl / initial_capital * 100),
    )


def _run_strategy(
    frame: pd.DataFrame,
    symbol: str,
    strategy: Strategy,
    config: BacktestConfig,
    run_id: str,
) -> list[BacktestTrade]:
    trades: list[BacktestTrade] = []
    strategy_name = getattr(strategy, "name", strategy.__class__.__name__)
    index = 0
    while index < len(frame) - 1:
        timestamp = _row_datetime(frame.iloc[index])
        if config.start_date is not None and timestamp < config.start_date:
            index += 1
            continue
        if config.end_date is not None and timestamp > config.end_date:
            break

        history = frame.iloc[: index + 1].copy()
        candidates = strategy.detect(symbol, history, regime_context=None)
        candidate = _first_actionable_candidate(candidates, config)
        if candidate is None:
            index += 1
            continue

        trade_with_exit = _simulate_candidate(
            frame=frame,
            signal_index=index,
            candidate=candidate,
            strategy_name=strategy_name,
            config=config,
            run_id=run_id,
        )
        if trade_with_exit is None:
            index += 1
            continue

        trade, exit_index = trade_with_exit
        trades.append(trade)
        index = exit_index + 1

    return trades


def _first_actionable_candidate(
    candidates: Sequence[SetupCandidate],
    config: BacktestConfig,
) -> SetupCandidate | None:
    for candidate in candidates:
        if candidate.direction is SetupDirection.LONG:
            return candidate
        if candidate.direction is SetupDirection.SHORT and config.shorting_enabled:
            return candidate
    return None


def _simulate_candidate(
    frame: pd.DataFrame,
    signal_index: int,
    candidate: SetupCandidate,
    strategy_name: str,
    config: BacktestConfig,
    run_id: str,
) -> tuple[BacktestTrade, int] | None:
    entry = _find_entry(frame, signal_index, candidate, config)
    if entry is None:
        return None

    size = size_position(
        symbol=candidate.symbol,
        side=candidate.direction,
        entry=entry.price,
        stop=candidate.suggested_stop,
        risk_profile=RiskProfile(
            total_capital=config.initial_capital,
            risk_per_trade_pct=config.risk_per_trade_pct,
            allow_fractional_quantity=config.allow_fractional_quantity,
        ),
        target_1=candidate.target_1,
        target_2=candidate.target_2,
        regime=None,
        decision_risk_multiplier=_risk_multiplier(candidate),
        atr_pct=_safe_float(frame.iloc[signal_index].get("atr_pct_14")),
    )
    if not size.accepted or size.quantity <= 0:
        return None

    exit_result = _find_exit(frame, entry.index, candidate, config)
    exit_price = _apply_exit_slippage(candidate.direction, exit_result.price, config.slippage_pct)
    transaction_cost = config.transaction_cost_per_order * 2
    pnl = _pnl(candidate.direction, entry.price, exit_price, size.quantity) - transaction_cost
    risk_amount = abs(entry.price - candidate.suggested_stop) * size.quantity
    target = (
        candidate.target_2
        if exit_result.reason is BacktestExitReason.TARGET_2
        else candidate.target_1
    )
    trade = BacktestTrade(
        run_id=run_id,
        symbol=candidate.symbol,
        strategy=strategy_name,
        direction=candidate.direction,
        signal_date=_row_datetime(frame.iloc[signal_index]),
        entry_date=_row_datetime(frame.iloc[entry.index]),
        exit_date=_row_datetime(frame.iloc[exit_result.index]),
        entry=_round(entry.price),
        exit=_round(exit_price),
        stop=_round(candidate.suggested_stop),
        target=_round(target),
        quantity=size.quantity,
        pnl=_round(pnl),
        pnl_pct=_round(pnl / (entry.price * size.quantity) * 100),
        r_multiple=_round(pnl / risk_amount) if risk_amount > 0 else 0.0,
        exit_reason=exit_result.reason,
        holding_bars=exit_result.index - entry.index + 1,
        transaction_cost=_round(transaction_cost),
    )
    return trade, exit_result.index


def _find_entry(
    frame: pd.DataFrame,
    signal_index: int,
    candidate: SetupCandidate,
    config: BacktestConfig,
) -> _Entry | None:
    first_entry_index = signal_index + 1
    if first_entry_index >= len(frame):
        return None

    if config.entry_mode is BacktestEntryMode.NEXT_OPEN:
        row = frame.iloc[first_entry_index]
        if _after_end(row, config):
            return None
        price = _apply_entry_slippage(
            candidate.direction,
            float(row["open"]),
            config.slippage_pct,
        )
        return _Entry(index=first_entry_index, price=price)

    last_entry_index = min(
        len(frame) - 1,
        signal_index + config.max_entry_wait_bars,
    )
    for entry_index in range(first_entry_index, last_entry_index + 1):
        row = frame.iloc[entry_index]
        if _after_end(row, config):
            return None
        trigger = candidate.trigger_price
        if candidate.direction is SetupDirection.LONG and float(row["high"]) >= trigger:
            raw_price = max(trigger, float(row["open"]))
            return _Entry(
                index=entry_index,
                price=_apply_entry_slippage(candidate.direction, raw_price, config.slippage_pct),
            )
        if candidate.direction is SetupDirection.SHORT and float(row["low"]) <= trigger:
            raw_price = min(trigger, float(row["open"]))
            return _Entry(
                index=entry_index,
                price=_apply_entry_slippage(candidate.direction, raw_price, config.slippage_pct),
            )
    return None


def _find_exit(
    frame: pd.DataFrame,
    entry_index: int,
    candidate: SetupCandidate,
    config: BacktestConfig,
) -> _Exit:
    final_index = min(len(frame) - 1, entry_index + config.max_holding_bars - 1)
    while config.end_date is not None and _row_datetime(frame.iloc[final_index]) > config.end_date:
        final_index -= 1
        if final_index <= entry_index:
            break

    for index in range(entry_index, final_index + 1):
        exit_result = _bar_exit(frame.iloc[index], index, candidate)
        if exit_result is not None:
            return exit_result

        if index == final_index:
            reason = (
                BacktestExitReason.TIME_EXIT
                if index == entry_index + config.max_holding_bars - 1
                else BacktestExitReason.END_OF_DATA
            )
            return _Exit(index=index, price=float(frame.iloc[index]["close"]), reason=reason)

    return _Exit(
        index=final_index,
        price=float(frame.iloc[final_index]["close"]),
        reason=BacktestExitReason.END_OF_DATA,
    )


def _bar_exit(row: pd.Series, index: int, candidate: SetupCandidate) -> _Exit | None:
    high = float(row["high"])
    low = float(row["low"])
    close = float(row["close"])

    if candidate.direction is SetupDirection.LONG:
        if low <= candidate.suggested_stop:
            return _Exit(
                index=index,
                price=candidate.suggested_stop,
                reason=BacktestExitReason.STOP_LOSS,
            )
        if high >= candidate.target_2:
            return _Exit(index=index, price=candidate.target_2, reason=BacktestExitReason.TARGET_2)
        if high >= candidate.target_1:
            return _Exit(index=index, price=candidate.target_1, reason=BacktestExitReason.TARGET_1)
        if close <= candidate.invalidation_price:
            return _Exit(
                index=index,
                price=close,
                reason=BacktestExitReason.INVALIDATION,
            )
        return None

    if high >= candidate.suggested_stop:
        return _Exit(
            index=index,
            price=candidate.suggested_stop,
            reason=BacktestExitReason.STOP_LOSS,
        )
    if low <= candidate.target_2:
        return _Exit(index=index, price=candidate.target_2, reason=BacktestExitReason.TARGET_2)
    if low <= candidate.target_1:
        return _Exit(index=index, price=candidate.target_1, reason=BacktestExitReason.TARGET_1)
    if close >= candidate.invalidation_price:
        return _Exit(index=index, price=close, reason=BacktestExitReason.INVALIDATION)
    return None


def _build_result(
    run_id: str,
    symbols: list[str],
    strategy_key: str,
    config: BacktestConfig,
    trades: list[BacktestTrade],
    messages: list[str],
    strategy_names: Sequence[str] | None = None,
) -> BacktestResult:
    grouped = _group_by_strategy(trades)
    metric_names = list(strategy_names) if strategy_names is not None else list(grouped)
    return BacktestResult(
        run_id=run_id,
        symbols=symbols,
        strategy_key=strategy_key,
        config=config,
        trades=trades,
        metrics=calculate_metrics(trades, config.initial_capital),
        metrics_by_strategy={
            strategy: calculate_metrics(grouped.get(strategy, []), config.initial_capital)
            for strategy in metric_names
        },
        messages=messages,
    )


def _group_by_strategy(trades: Sequence[BacktestTrade]) -> dict[str, list[BacktestTrade]]:
    grouped: dict[str, list[BacktestTrade]] = {}
    for trade in trades:
        grouped.setdefault(trade.strategy, []).append(trade)
    return grouped


def _strategy_names(strategies: Sequence[Strategy]) -> list[str]:
    return [getattr(strategy, "name", strategy.__class__.__name__) for strategy in strategies]


def _max_drawdown_pct(pnl_values: Sequence[float], initial_capital: float) -> float:
    peak = initial_capital
    equity = initial_capital
    max_drawdown = 0.0
    for pnl in pnl_values:
        equity += pnl
        peak = max(peak, equity)
        if peak > 0:
            max_drawdown = max(max_drawdown, (peak - equity) / peak * 100)
    return max_drawdown


def _validate_config(config: BacktestConfig) -> None:
    if config.initial_capital <= 0:
        raise ValueError("Backtest initial capital must be greater than 0.")
    if config.risk_per_trade_pct <= 0:
        raise ValueError("Backtest risk percentage must be greater than 0.")
    if config.max_holding_bars <= 0:
        raise ValueError("Backtest max holding bars must be greater than 0.")
    if config.max_entry_wait_bars <= 0:
        raise ValueError("Backtest max entry wait bars must be greater than 0.")
    if (
        config.start_date is not None
        and config.end_date is not None
        and config.end_date < config.start_date
    ):
        raise ValueError("Backtest end date must be on or after start date.")


def _after_end(row: pd.Series, config: BacktestConfig) -> bool:
    return config.end_date is not None and _row_datetime(row) > config.end_date


def _row_datetime(row: pd.Series) -> datetime:
    value = row["timestamp"]
    if hasattr(value, "to_pydatetime"):
        return value.to_pydatetime().replace(tzinfo=None)
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return datetime.fromisoformat(str(value)).replace(tzinfo=None)


def _apply_entry_slippage(side: SetupDirection, price: float, slippage_pct: float) -> float:
    slippage = slippage_pct / 100
    if side is SetupDirection.SHORT:
        return price * (1 - slippage)
    return price * (1 + slippage)


def _apply_exit_slippage(side: SetupDirection, price: float, slippage_pct: float) -> float:
    slippage = slippage_pct / 100
    if side is SetupDirection.SHORT:
        return price * (1 + slippage)
    return price * (1 - slippage)


def _pnl(side: SetupDirection, entry: float, exit_price: float, quantity: float) -> float:
    if side is SetupDirection.SHORT:
        return (entry - exit_price) * quantity
    return (exit_price - entry) * quantity


def _risk_multiplier(candidate: SetupCandidate) -> float:
    raw_value = candidate.metadata.get("risk_multiplier", 1.0)
    return float(raw_value) if isinstance(raw_value, int | float) else 1.0


def _safe_float(value: object) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def _round(value: float) -> float:
    return round(float(value), 4)


def _make_run_id(symbols: Sequence[str], strategy_key: str) -> str:
    symbol_part = "-".join(symbols) if symbols else "no-symbols"
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"{timestamp}_{strategy_key}_{symbol_part}".replace(",", "-").lower()
