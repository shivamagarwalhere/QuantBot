"""Indicator augmentation for strategy detectors."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from trade_commander.domain import Candle, CandleInterval
from trade_commander.indicators.calculations import ema, rolling_high, rolling_low
from trade_commander.indicators.pipeline import IndicatorFrame, compute_indicator_frame
from trade_commander.storage import SQLiteStorage

STRATEGY_EXTRA_COLUMNS = [
    "ema_50",
    "ema_200",
    "ema50_slope_5",
    "histogram_delta_1",
    "atr_pct_14",
    "rolling_high_20_prev",
    "rolling_high_55",
    "rolling_high_55_prev",
    "rolling_low_20_prev",
    "rolling_low_55",
    "rolling_low_55_prev",
    "swing_low_10",
    "swing_high_10",
]


def compute_strategy_frame(candles: Sequence[Candle]) -> IndicatorFrame:
    """Compute the indicator frame plus strategy-specific lookback columns."""

    frame = compute_indicator_frame(candles)
    if frame.empty:
        return frame

    strategy_frame = frame.copy()
    strategy_frame["ema_50"] = ema(strategy_frame["close"], window=50)
    strategy_frame["ema_200"] = ema(strategy_frame["close"], window=200)
    strategy_frame["ema50_slope_5"] = strategy_frame["ema_50"] - strategy_frame["ema_50"].shift(5)
    strategy_frame["histogram_delta_1"] = strategy_frame["histogram"] - strategy_frame[
        "histogram"
    ].shift(1)
    strategy_frame["atr_pct_14"] = strategy_frame["atr_14"] / strategy_frame["close"]
    strategy_frame["rolling_high_20_prev"] = strategy_frame["rolling_high_20"].shift(1)
    strategy_frame["rolling_high_55"] = rolling_high(strategy_frame["high"], window=55)
    strategy_frame["rolling_high_55_prev"] = strategy_frame["rolling_high_55"].shift(1)
    strategy_frame["rolling_low_20_prev"] = strategy_frame["rolling_low_20"].shift(1)
    strategy_frame["rolling_low_55"] = rolling_low(strategy_frame["low"], window=55)
    strategy_frame["rolling_low_55_prev"] = strategy_frame["rolling_low_55"].shift(1)
    strategy_frame["swing_low_10"] = rolling_low(strategy_frame["low"], window=10)
    strategy_frame["swing_high_10"] = rolling_high(strategy_frame["high"], window=10)
    return strategy_frame


def compute_strategy_frame_from_storage(
    storage: SQLiteStorage,
    symbol: str,
    interval: CandleInterval,
) -> IndicatorFrame:
    """Load candles from storage and compute strategy detector inputs."""

    candles = storage.list_candles(symbol=symbol, interval=interval)
    return compute_strategy_frame(candles)


def latest_candle_timestamp(frame: pd.DataFrame) -> object:
    """Return the latest candle timestamp from a strategy frame."""

    return frame.iloc[-1]["timestamp"]
