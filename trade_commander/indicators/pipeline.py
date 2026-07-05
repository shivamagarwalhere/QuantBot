"""Indicator pipeline for stored OHLCV candles.

IndicatorFrame schema:

Base columns:
`timestamp`, `symbol`, `interval`, `open`, `high`, `low`, `close`, `volume`, `source`

Indicator columns:
`sma_20`, `ema_20`, `rsi_14`, `macd_line`, `signal_line`, `histogram`,
`atr_14`, `adx_14`, `plus_di_14`, `minus_di_14`, `bb_middle_20`,
`bb_upper_20`, `bb_lower_20`, `bb_bandwidth_20`, `rolling_high_20`,
`rolling_low_20`, `volume_ratio_20`, `return_1d`, `return_5d`, `return_20d`
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TypeAlias

import pandas as pd

from trade_commander.domain import Candle, CandleInterval
from trade_commander.indicators.calculations import (
    adx,
    atr,
    bollinger_bands,
    ema,
    macd,
    returns,
    rolling_high,
    rolling_low,
    rsi,
    sma,
    volume_ratio,
)
from trade_commander.storage import SQLiteStorage

IndicatorFrame: TypeAlias = pd.DataFrame

BASE_COLUMNS = [
    "timestamp",
    "symbol",
    "interval",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "source",
]

INDICATOR_COLUMNS = [
    "sma_20",
    "ema_20",
    "rsi_14",
    "macd_line",
    "signal_line",
    "histogram",
    "atr_14",
    "adx_14",
    "plus_di_14",
    "minus_di_14",
    "bb_middle_20",
    "bb_upper_20",
    "bb_lower_20",
    "bb_bandwidth_20",
    "rolling_high_20",
    "rolling_low_20",
    "volume_ratio_20",
    "return_1d",
    "return_5d",
    "return_20d",
]

INDICATOR_FRAME_COLUMNS = [*BASE_COLUMNS, *INDICATOR_COLUMNS]


def compute_indicator_frame(candles: Sequence[Candle]) -> IndicatorFrame:
    """Compute all Phase 2 indicators for chronological candle data."""

    frame = candles_to_price_frame(candles)
    if frame.empty:
        return pd.DataFrame(columns=INDICATOR_FRAME_COLUMNS)

    close = frame["close"]
    high = frame["high"]
    low = frame["low"]
    volume = frame["volume"]

    indicator_frame = frame.copy()
    indicator_frame["sma_20"] = sma(close, window=20)
    indicator_frame["ema_20"] = ema(close, window=20)
    indicator_frame["rsi_14"] = rsi(close, period=14)
    indicator_frame = indicator_frame.join(macd(close))
    indicator_frame["atr_14"] = atr(high, low, close, period=14)
    indicator_frame = indicator_frame.join(adx(high, low, close, period=14))
    indicator_frame = indicator_frame.join(bollinger_bands(close, window=20))
    indicator_frame["rolling_high_20"] = rolling_high(high, window=20)
    indicator_frame["rolling_low_20"] = rolling_low(low, window=20)
    indicator_frame["volume_ratio_20"] = volume_ratio(volume, window=20)
    indicator_frame = indicator_frame.join(returns(close, periods=(1, 5, 20)))

    return indicator_frame[INDICATOR_FRAME_COLUMNS]


def compute_indicators_from_storage(
    storage: SQLiteStorage,
    symbol: str,
    interval: CandleInterval,
) -> IndicatorFrame:
    """Load chronological candles from storage and compute the indicator frame."""

    candles = storage.list_candles(symbol=symbol, interval=interval)
    return compute_indicator_frame(candles)


def candles_to_price_frame(candles: Sequence[Candle]) -> pd.DataFrame:
    """Convert domain candles to a chronological OHLCV DataFrame."""

    records = [
        {
            "timestamp": candle.timestamp,
            "symbol": candle.asset_symbol,
            "interval": candle.interval.value,
            "open": float(candle.open),
            "high": float(candle.high),
            "low": float(candle.low),
            "close": float(candle.close),
            "volume": int(candle.volume),
            "source": candle.source.value,
        }
        for candle in candles
    ]
    frame = pd.DataFrame.from_records(records, columns=BASE_COLUMNS)
    if frame.empty:
        return frame

    frame["timestamp"] = pd.to_datetime(frame["timestamp"])
    frame = frame.sort_values("timestamp", kind="mergesort")
    frame = frame.drop_duplicates(subset=["symbol", "interval", "timestamp"], keep="last")
    return frame.reset_index(drop=True)
