from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from trade_commander.domain import Candle, CandleInterval, DataSource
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
from trade_commander.indicators.pipeline import INDICATOR_COLUMNS, compute_indicator_frame


def test_sma() -> None:
    result = sma(pd.Series([1, 2, 3, 4]), window=3)

    np.testing.assert_allclose(result.to_numpy(), [np.nan, np.nan, 2.0, 3.0], equal_nan=True)


def test_ema() -> None:
    result = ema(pd.Series([10, 20, 30, 40]), window=3)

    np.testing.assert_allclose(
        result.to_numpy(),
        [np.nan, np.nan, 22.5, 31.25],
        equal_nan=True,
    )


def test_rsi() -> None:
    result = rsi(pd.Series([1, 2, 3, 4, 5]), period=3)

    assert pd.isna(result.iloc[0])
    assert pd.isna(result.iloc[1])
    assert pd.isna(result.iloc[2])
    assert result.iloc[3] == pytest.approx(100.0)
    assert result.iloc[4] == pytest.approx(100.0)


def test_macd() -> None:
    close = pd.Series(range(1, 11))
    result = macd(close, fast_period=3, slow_period=6, signal_period=3)
    expected_macd_line = (
        close.ewm(span=3, adjust=False, min_periods=3).mean()
        - close.ewm(span=6, adjust=False, min_periods=6).mean()
    )
    expected_signal_line = expected_macd_line.ewm(
        span=3,
        adjust=False,
        min_periods=3,
    ).mean()

    assert list(result.columns) == ["macd_line", "signal_line", "histogram"]
    np.testing.assert_allclose(
        result["macd_line"].to_numpy(),
        expected_macd_line.to_numpy(),
        equal_nan=True,
    )
    np.testing.assert_allclose(
        result["signal_line"].to_numpy(),
        expected_signal_line.to_numpy(),
        equal_nan=True,
    )
    np.testing.assert_allclose(
        result["histogram"].to_numpy(),
        (expected_macd_line - expected_signal_line).to_numpy(),
        equal_nan=True,
    )


def test_atr() -> None:
    result = atr(
        high=pd.Series([10, 12, 13]),
        low=pd.Series([8, 10, 11]),
        close=pd.Series([9, 11, 12]),
        period=2,
    )

    np.testing.assert_allclose(result.to_numpy(), [np.nan, 2.5, 2.25], equal_nan=True)


def test_adx_wilder_style_approximation() -> None:
    result = adx(
        high=pd.Series([10, 11, 12, 13, 14, 15, 16]),
        low=pd.Series([8, 9, 10, 11, 12, 13, 14]),
        close=pd.Series([9, 10, 11, 12, 13, 14, 15]),
        period=3,
    )

    assert list(result.columns) == ["adx_3", "plus_di_3", "minus_di_3"]
    assert 0 <= result["adx_3"].iloc[-1] <= 100
    assert result["plus_di_3"].iloc[-1] > result["minus_di_3"].iloc[-1]


def test_bollinger_bands() -> None:
    result = bollinger_bands(pd.Series([1, 2, 3]), window=3, num_std=2)
    std = np.sqrt(2 / 3)

    assert result["bb_middle_3"].iloc[-1] == pytest.approx(2.0)
    assert result["bb_upper_3"].iloc[-1] == pytest.approx(2.0 + (2 * std))
    assert result["bb_lower_3"].iloc[-1] == pytest.approx(2.0 - (2 * std))
    assert result["bb_bandwidth_3"].iloc[-1] == pytest.approx((4 * std) / 2.0)


def test_rolling_high_low_volume_ratio_and_returns() -> None:
    assert rolling_high(pd.Series([1, 4, 3, 2]), window=3).iloc[-1] == pytest.approx(4)
    assert rolling_low(pd.Series([5, 4, 2, 3]), window=3).iloc[-1] == pytest.approx(2)
    assert volume_ratio(pd.Series([10, 20, 30]), window=3).iloc[-1] == pytest.approx(1.5)

    result = returns(pd.Series([100, 110, 121]), periods=(1, 2))

    assert result["return_1d"].iloc[-1] == pytest.approx(0.1)
    assert result["return_2d"].iloc[-1] == pytest.approx(0.21)


def test_indicator_pipeline_has_no_look_ahead_bias() -> None:
    candles = _make_candles(60)
    full_frame = compute_indicator_frame(candles)
    partial_frame = compute_indicator_frame(candles[:35])

    full_row = full_frame.iloc[34]
    partial_row = partial_frame.iloc[-1]

    for column in INDICATOR_COLUMNS:
        full_value = full_row[column]
        partial_value = partial_row[column]
        if pd.isna(full_value) and pd.isna(partial_value):
            continue
        assert full_value == pytest.approx(partial_value), column


def test_indicator_pipeline_insufficient_history() -> None:
    frame = compute_indicator_frame(_make_candles(5))
    latest = frame.iloc[-1]

    assert pd.isna(latest["sma_20"])
    assert pd.isna(latest["ema_20"])
    assert pd.isna(latest["rsi_14"])
    assert pd.isna(latest["atr_14"])
    assert pd.isna(latest["bb_middle_20"])
    assert pd.isna(latest["volume_ratio_20"])
    assert pd.isna(latest["return_5d"])
    expected_return = frame["close"].iloc[-1] / frame["close"].iloc[-2] - 1
    assert latest["return_1d"] == pytest.approx(expected_return)


def test_indicator_nan_handling() -> None:
    close = pd.Series([1.0, np.nan, 3.0, 4.0])

    sma_result = sma(close, window=2)

    assert sma_result.iloc[:3].isna().all()
    assert sma_result.iloc[-1] == pytest.approx(3.5)
    assert pd.isna(returns(close, periods=(1,))["return_1d"].iloc[1])
    assert rsi(close, period=2).isna().sum() >= 2


def _make_candles(count: int) -> list[Candle]:
    start = datetime(2024, 1, 1)
    candles: list[Candle] = []
    for index in range(count):
        close = Decimal("100") + Decimal(index) + Decimal(index % 5) / Decimal("10")
        candles.append(
            Candle(
                asset_symbol="RELIANCE",
                timestamp=start + timedelta(days=index),
                interval=CandleInterval.ONE_DAY,
                open=close - Decimal("1"),
                high=close + Decimal("2"),
                low=close - Decimal("2"),
                close=close,
                volume=1000 + (index * 10),
                source=DataSource.CSV,
            ),
        )
    return candles
