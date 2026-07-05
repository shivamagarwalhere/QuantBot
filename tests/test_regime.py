from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from trade_commander.domain import Candle, CandleInterval, DataSource, MarketRegime
from trade_commander.regime.engine import (
    RegimeConfig,
    _build_regime_analysis_frame,
    compute_relative_strength,
    detect_market_regime,
    detect_market_regime_from_storage,
)
from trade_commander.storage import SQLiteStorage


def test_bullish_regime_fixture() -> None:
    result = detect_market_regime(
        _make_linear_candles(symbol="NIFTY", count=80, start_close=100, daily_change=1),
        benchmark_symbol="NIFTY",
    )

    assert result.regime is MarketRegime.BULLISH
    assert result.ema20 is not None
    assert result.ema50 is not None
    assert result.ema50_slope is not None
    assert result.close > result.ema20 > result.ema50
    assert result.ema50_slope > 0


def test_bearish_regime_fixture() -> None:
    result = detect_market_regime(
        _make_linear_candles(symbol="NIFTY", count=80, start_close=200, daily_change=-1),
        benchmark_symbol="NIFTY",
    )

    assert result.regime is MarketRegime.BEARISH
    assert result.close is not None
    assert result.ema20 is not None
    assert result.ema50 is not None
    assert result.ema50_slope is not None
    assert result.close < result.ema20 < result.ema50
    assert result.ema50_slope < 0


def test_sideways_regime_fixture() -> None:
    result = detect_market_regime(
        _make_linear_candles(symbol="NIFTY", count=80, start_close=100, daily_change=0),
        benchmark_symbol="NIFTY",
    )

    assert result.regime is MarketRegime.SIDEWAYS
    assert "weak" in result.message.lower()


def test_volatile_regime_fixture() -> None:
    result = detect_market_regime(
        _make_linear_candles(
            symbol="NIFTY",
            count=80,
            start_close=100,
            daily_change=0.5,
            high_low_spread=30,
        ),
        benchmark_symbol="NIFTY",
        config=RegimeConfig(atr_pct_threshold=0.03),
    )

    assert result.regime is MarketRegime.VOLATILE
    assert result.atr_pct is not None
    assert result.atr_pct > 0.03


def test_missing_benchmark_data_returns_unknown(tmp_path: Path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "market.sqlite3")
    storage.initialize()

    result = detect_market_regime_from_storage(storage, "NIFTY")

    assert result.regime is MarketRegime.UNKNOWN
    assert "No candles found" in result.message


def test_regime_unknown_with_insufficient_data() -> None:
    result = detect_market_regime(
        _make_linear_candles(symbol="NIFTY", count=10, start_close=100, daily_change=1),
        benchmark_symbol="NIFTY",
    )

    assert result.regime is MarketRegime.UNKNOWN
    assert "Need at least" in result.message


def test_relative_strength_scoring_behavior() -> None:
    benchmark = _make_linear_candles(symbol="NIFTY", count=70, start_close=100, daily_change=0.2)
    stronger = _make_linear_candles(symbol="RELIANCE", count=70, start_close=100, daily_change=0.4)
    weaker = _make_linear_candles(symbol="WEAK", count=70, start_close=100, daily_change=0.05)

    strong_result = compute_relative_strength(stronger, benchmark, "RELIANCE", "NIFTY")
    weak_result = compute_relative_strength(weaker, benchmark, "WEAK", "NIFTY")

    assert strong_result.score is not None
    assert weak_result.score is not None
    assert 50 < strong_result.score <= 100
    assert 0 <= weak_result.score < 50
    assert strong_result.relative_return_20 is not None
    assert strong_result.relative_return_20 > 0
    assert weak_result.relative_return_60 is not None
    assert weak_result.relative_return_60 < 0


def test_relative_strength_requires_overlapping_history() -> None:
    result = compute_relative_strength(
        _make_linear_candles(symbol="RELIANCE", count=20, start_close=100, daily_change=1),
        _make_linear_candles(symbol="NIFTY", count=20, start_close=100, daily_change=1),
        "RELIANCE",
        "NIFTY",
    )

    assert result.score is None
    assert "Need at least 61" in result.message


def test_regime_indicator_inputs_have_no_look_ahead_bias() -> None:
    candles = _make_linear_candles(symbol="NIFTY", count=80, start_close=100, daily_change=1)
    prefix_frame = _build_regime_analysis_frame(_price_frame(candles[:65]))
    full_frame = _build_regime_analysis_frame(_price_frame(candles))

    prefix_latest = prefix_frame.iloc[-1]
    full_same_row = full_frame.iloc[64]

    for column in ["ema20", "ema50", "atr14", "adx_14"]:
        prefix_value = prefix_latest[column]
        full_value = full_same_row[column]
        if pd.isna(prefix_value) and pd.isna(full_value):
            continue
        assert prefix_value == pytest.approx(full_value), column


def _make_linear_candles(
    symbol: str,
    count: int,
    start_close: float,
    daily_change: float,
    high_low_spread: float = 2.0,
) -> list[Candle]:
    start = datetime(2024, 1, 1)
    candles: list[Candle] = []
    for index in range(count):
        close = start_close + (index * daily_change)
        candles.append(
            Candle(
                asset_symbol=symbol,
                timestamp=start + timedelta(days=index),
                interval=CandleInterval.ONE_DAY,
                open=Decimal(str(close - 0.25)),
                high=Decimal(str(close + high_low_spread / 2)),
                low=Decimal(str(close - high_low_spread / 2)),
                close=Decimal(str(close)),
                volume=1_000_000 + index,
                source=DataSource.CSV,
            ),
        )
    return candles


def _price_frame(candles: list[Candle]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "timestamp": candle.timestamp,
                "symbol": candle.asset_symbol,
                "interval": candle.interval.value,
                "open": float(candle.open),
                "high": float(candle.high),
                "low": float(candle.low),
                "close": float(candle.close),
                "volume": candle.volume,
                "source": candle.source.value,
            }
            for candle in candles
        ],
    )
