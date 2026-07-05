from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from trade_commander.backtesting import (
    BacktestConfig,
    BacktestEntryMode,
    BacktestExitReason,
    BacktestTrade,
    calculate_metrics,
    run_backtest,
    write_backtest_reports,
)
from trade_commander.domain import Candle, CandleInterval, SetupCandidate, SetupDirection
from trade_commander.storage import SQLiteStorage


@dataclass(frozen=True, slots=True)
class FixtureStrategy:
    name: str = "FixtureStrategy"
    signal_indices: tuple[int, ...] = (0,)
    direction: SetupDirection = SetupDirection.LONG
    trigger: float = 105
    stop: float = 95
    target_1: float = 110
    target_2: float = 120

    def detect(
        self,
        symbol: str,
        candles_with_indicators: pd.DataFrame,
        regime_context: object | None,
    ) -> list[SetupCandidate]:
        del regime_context
        signal_index = len(candles_with_indicators) - 1
        if signal_index not in self.signal_indices:
            return []

        latest = candles_with_indicators.iloc[-1]
        timestamp = latest["timestamp"].to_pydatetime()
        return [
            SetupCandidate(
                symbol=symbol,
                strategy_name=self.name,
                direction=self.direction,
                setup_type="fixture",
                trigger_price=self.trigger,
                suggested_stop=self.stop,
                target_1=self.target_1,
                target_2=self.target_2,
                invalidation_price=self.stop,
                raw_score=80,
                reasons=["fixture signal"],
                warnings=[],
                created_at=timestamp,
                metadata={},
            ),
        ]


def test_backtest_does_not_enter_on_signal_candle() -> None:
    candles = _candles(
        [
            (100, 110, 99, 104),
            (100, 104, 99, 101),
        ],
    )

    result = run_backtest(
        candles=candles,
        symbol="RELIANCE",
        strategies=[FixtureStrategy(trigger=105)],
        config=BacktestConfig(
            entry_mode=BacktestEntryMode.TRIGGER_PRICE,
            max_entry_wait_bars=1,
            start_date=datetime(2024, 1, 1),
        ),
        run_id="test-no-lookahead",
    )

    assert result.trades == []


def test_backtest_stop_hit_before_target() -> None:
    result = run_backtest(
        candles=_candles(
            [
                (100, 104, 99, 103),
                (100, 106, 94, 96),
            ],
        ),
        symbol="RELIANCE",
        strategies=[FixtureStrategy(trigger=100, stop=95, target_1=110, target_2=120)],
        config=BacktestConfig(
            entry_mode=BacktestEntryMode.NEXT_OPEN,
            start_date=datetime(2024, 1, 1),
            initial_capital=10000,
            risk_per_trade_pct=1,
        ),
        run_id="test-stop",
    )

    trade = result.trades[0]
    assert trade.entry_date == datetime(2024, 1, 2)
    assert trade.exit_reason is BacktestExitReason.STOP_LOSS
    assert trade.exit == 95
    assert trade.pnl == -100
    assert trade.r_multiple == -1


def test_backtest_target_hit_before_stop() -> None:
    result = run_backtest(
        candles=_candles(
            [
                (100, 104, 99, 103),
                (100, 111, 96, 110),
            ],
        ),
        symbol="RELIANCE",
        strategies=[FixtureStrategy(trigger=100, stop=95, target_1=110, target_2=120)],
        config=BacktestConfig(
            entry_mode=BacktestEntryMode.NEXT_OPEN,
            start_date=datetime(2024, 1, 1),
            initial_capital=10000,
            risk_per_trade_pct=1,
        ),
        run_id="test-target",
    )

    trade = result.trades[0]
    assert trade.exit_reason is BacktestExitReason.TARGET_1
    assert trade.exit == 110
    assert trade.pnl == 200
    assert trade.r_multiple == 2


def test_backtest_no_entry_if_trigger_not_reached() -> None:
    result = run_backtest(
        candles=_candles(
            [
                (100, 101, 99, 100),
                (100, 104, 99, 101),
                (101, 104, 99, 100),
            ],
        ),
        symbol="RELIANCE",
        strategies=[FixtureStrategy(trigger=105)],
        config=BacktestConfig(
            entry_mode=BacktestEntryMode.TRIGGER_PRICE,
            max_entry_wait_bars=2,
            start_date=datetime(2024, 1, 1),
        ),
        run_id="test-no-entry",
    )

    assert result.trades == []


def test_backtest_metrics_math() -> None:
    trades = [
        _trade(pnl=100, holding_bars=2),
        _trade(pnl=-50, holding_bars=4),
    ]

    metrics = calculate_metrics(trades, initial_capital=1000)

    assert metrics.total_trades == 2
    assert metrics.win_rate == 50
    assert metrics.average_win == 100
    assert metrics.average_loss == -50
    assert metrics.expectancy == 25
    assert metrics.profit_factor == 2
    assert metrics.max_drawdown == pytest.approx(4.5455)
    assert metrics.average_holding_period == 3
    assert metrics.best_trade is trades[0]
    assert metrics.worst_trade is trades[1]
    assert metrics.return_on_capital == 5


def test_backtest_reports_are_generated(tmp_path) -> None:
    result = run_backtest(
        candles=_candles(
            [
                (100, 104, 99, 103),
                (100, 111, 96, 110),
            ],
        ),
        symbol="RELIANCE",
        strategies=[FixtureStrategy(trigger=100, stop=95, target_1=110, target_2=120)],
        config=BacktestConfig(
            entry_mode=BacktestEntryMode.NEXT_OPEN,
            start_date=datetime(2024, 1, 1),
            initial_capital=10000,
            risk_per_trade_pct=1,
        ),
        run_id="test-report",
    )

    paths = write_backtest_reports(result, tmp_path)

    assert paths.csv_path.exists()
    assert paths.markdown_path.exists()
    assert "target_1" in paths.csv_path.read_text(encoding="utf-8")
    assert "Assumptions And Limitations" in paths.markdown_path.read_text(encoding="utf-8")


def test_backtest_trades_are_stored_in_sqlite(tmp_path) -> None:
    db_path = tmp_path / "backtest.sqlite3"
    storage = SQLiteStorage.from_path(db_path)
    storage.initialize()
    trade = _trade(pnl=100)

    assert storage.save_backtest_trades([trade]) == 1

    with sqlite3.connect(db_path) as connection:
        row = connection.execute(
            "SELECT run_id, symbol, strategy, pnl FROM backtest_trades",
        ).fetchone()

    assert row == ("run", "RELIANCE", "FixtureStrategy", 100)


def _candles(values: list[tuple[float, float, float, float]]) -> list[Candle]:
    start = datetime(2024, 1, 1)
    return [
        Candle(
            asset_symbol="RELIANCE",
            timestamp=start + timedelta(days=index),
            interval=CandleInterval.ONE_DAY,
            open=Decimal(str(open_price)),
            high=Decimal(str(high)),
            low=Decimal(str(low)),
            close=Decimal(str(close)),
            volume=1000,
        )
        for index, (open_price, high, low, close) in enumerate(values)
    ]


def _trade(pnl: float, holding_bars: int = 1) -> BacktestTrade:
    return BacktestTrade(
        run_id="run",
        symbol="RELIANCE",
        strategy="FixtureStrategy",
        direction=SetupDirection.LONG,
        signal_date=datetime(2024, 1, 1),
        entry_date=datetime(2024, 1, 2),
        exit_date=datetime(2024, 1, 3),
        entry=100,
        exit=110 if pnl > 0 else 95,
        stop=95,
        target=110,
        quantity=10,
        pnl=pnl,
        pnl_pct=pnl / 1000 * 100,
        r_multiple=pnl / 50,
        exit_reason=BacktestExitReason.TARGET_1
        if pnl > 0
        else BacktestExitReason.STOP_LOSS,
        holding_bars=holding_bars,
        transaction_cost=0,
    )
