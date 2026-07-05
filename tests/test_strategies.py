from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pandas as pd
import pytest

from trade_commander.domain import Candle, CandleInterval, DataSource, MarketRegime, SetupDirection
from trade_commander.regime import RegimeResult
from trade_commander.strategies import (
    BreakdownShortOrAvoidConfig,
    BreakdownShortOrAvoidStrategy,
    BreakoutLongStrategy,
    PullbackLongStrategy,
    ReversalLongStrategy,
    TrendContinuationLongStrategy,
    compute_strategy_frame,
)


def test_trend_continuation_detects_setup_and_targets() -> None:
    frame = _strategy_frame(
        {
            "close": 125.0,
            "high": 126.0,
            "low": 121.0,
            "ema_50": 118.0,
            "ema_200": 100.0,
            "ema50_slope_5": 2.0,
            "rsi_14": 60.0,
            "histogram": 0.4,
            "histogram_delta_1": 0.1,
            "volume_ratio_20": 1.4,
            "atr_14": 2.0,
            "swing_low_10": 118.0,
        },
    )

    candidates = TrendContinuationLongStrategy().detect("RELIANCE", frame, _regime())

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.direction is SetupDirection.LONG
    assert candidate.trigger_price == pytest.approx(126.126)
    assert candidate.suggested_stop == pytest.approx(118.0)
    assert candidate.target_1 == pytest.approx(142.378)
    assert candidate.target_2 == pytest.approx(150.504)
    assert candidate.invalidation_price == candidate.suggested_stop
    assert candidate.reasons


def test_trend_continuation_not_detected_when_rsi_too_hot() -> None:
    frame = _strategy_frame({"rsi_14": 78.0})

    candidates = TrendContinuationLongStrategy().detect("RELIANCE", frame, _regime())

    assert candidates == []


def test_breakout_detects_setup_and_targets() -> None:
    frame = _strategy_frame(
        {
            "close": 130.0,
            "high": 131.0,
            "low": 124.0,
            "rolling_high_20_prev": 129.0,
            "rolling_high_55_prev": 140.0,
            "volume_ratio_20": 1.6,
            "atr_14": 2.0,
            "atr_pct_14": 0.02,
        },
    )

    candidates = BreakoutLongStrategy().detect("RELIANCE", frame, _regime())

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.direction is SetupDirection.LONG
    assert candidate.setup_type == "breakout_20d_long"
    assert candidate.trigger_price == pytest.approx(131.131)
    assert candidate.suggested_stop == pytest.approx(124.0)
    assert candidate.target_1 == pytest.approx(145.393)
    assert candidate.target_2 == pytest.approx(152.524)


def test_breakout_not_detected_in_bearish_market_regime() -> None:
    frame = _strategy_frame(
        {
            "close": 130.0,
            "high": 131.0,
            "low": 124.0,
            "rolling_high_20_prev": 129.0,
            "volume_ratio_20": 1.6,
            "atr_pct_14": 0.02,
        },
    )

    candidates = BreakoutLongStrategy().detect("RELIANCE", frame, _regime(MarketRegime.BEARISH))

    assert candidates == []


def test_pullback_detects_long_setup() -> None:
    frame = _strategy_frame(
        {
            "open": 121.0,
            "close": 122.0,
            "high": 123.0,
            "low": 119.0,
            "ema_20": 120.0,
            "ema_50": 118.0,
            "ema_200": 100.0,
            "rsi_14": 50.0,
            "volume_ratio_20": 1.1,
            "swing_low_10": 116.0,
        },
    )

    candidates = PullbackLongStrategy().detect("RELIANCE", frame, _regime())

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.direction is SetupDirection.LONG
    assert candidate.trigger_price == pytest.approx(123.123)
    assert candidate.suggested_stop == pytest.approx(116.0)
    assert candidate.target_1 == pytest.approx(137.369)
    assert candidate.target_2 == pytest.approx(144.492)


def test_pullback_not_detected_on_large_volume_breakdown() -> None:
    frame = _strategy_frame(
        {
            "open": 124.0,
            "close": 122.0,
            "low": 119.0,
            "ema_20": 120.0,
            "ema_50": 118.0,
            "ema_200": 100.0,
            "rsi_14": 50.0,
            "volume_ratio_20": 2.0,
        },
    )

    candidates = PullbackLongStrategy().detect("RELIANCE", frame, _regime())

    assert candidates == []


def test_reversal_detects_high_risk_setup() -> None:
    frame = _strategy_frame(
        {
            "open": 101.0,
            "close": 102.0,
            "high": 103.0,
            "low": 99.5,
            "rsi_14": 35.0,
            "rolling_low_20_prev": 100.0,
            "volume_ratio_20": 1.0,
        },
    )
    frame.loc[frame.index[-2], "rsi_14"] = 28.0
    frame.loc[frame.index[-2], "high"] = 101.5

    candidates = ReversalLongStrategy().detect("RELIANCE", frame, _regime(MarketRegime.SIDEWAYS))

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.direction is SetupDirection.LONG
    assert "high-risk reversal" in candidate.warnings
    assert candidate.metadata["risk_multiplier"] == pytest.approx(0.5)
    assert candidate.trigger_price == pytest.approx(103.103)
    assert candidate.suggested_stop == pytest.approx(99.301)
    assert candidate.target_1 == pytest.approx(108.806)
    assert candidate.target_2 == pytest.approx(110.707)


def test_reversal_not_detected_without_recent_oversold_rsi() -> None:
    frame = _strategy_frame(
        {
            "open": 101.0,
            "close": 102.0,
            "high": 103.0,
            "low": 99.5,
            "rsi_14": 35.0,
            "rolling_low_20_prev": 100.0,
        },
    )

    candidates = ReversalLongStrategy().detect("RELIANCE", frame, _regime())

    assert candidates == []


def test_breakdown_emits_avoid_when_shorting_disabled() -> None:
    frame = _strategy_frame(
        {
            "close": 80.0,
            "high": 84.0,
            "low": 79.0,
            "ema_50": 90.0,
            "ema_200": 100.0,
            "rsi_14": 40.0,
            "rolling_low_20_prev": 82.0,
            "volume_ratio_20": 1.7,
            "atr_14": 2.0,
        },
    )

    candidates = BreakdownShortOrAvoidStrategy().detect("RELIANCE", frame, _regime())

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.direction is SetupDirection.AVOID
    assert "avoid longs" in candidate.reasons
    assert candidate.trigger_price == pytest.approx(78.921)
    assert candidate.suggested_stop == pytest.approx(84.0)
    assert candidate.target_1 == pytest.approx(68.763)
    assert candidate.target_2 == pytest.approx(63.684)


def test_breakdown_not_detected_without_elevated_volume() -> None:
    frame = _strategy_frame(
        {
            "close": 80.0,
            "ema_50": 90.0,
            "ema_200": 100.0,
            "rsi_14": 40.0,
            "rolling_low_20_prev": 82.0,
            "volume_ratio_20": 1.1,
        },
    )

    candidates = BreakdownShortOrAvoidStrategy().detect("RELIANCE", frame, _regime())

    assert candidates == []


def test_breakdown_emits_short_when_shorting_enabled() -> None:
    frame = _strategy_frame(
        {
            "close": 80.0,
            "high": 84.0,
            "low": 79.0,
            "ema_50": 90.0,
            "ema_200": 100.0,
            "rsi_14": 40.0,
            "rolling_low_20_prev": 82.0,
            "volume_ratio_20": 1.7,
            "atr_14": 2.0,
        },
    )
    strategy = BreakdownShortOrAvoidStrategy(BreakdownShortOrAvoidConfig(shorting_enabled=True))

    candidates = strategy.detect("RELIANCE", frame, _regime())

    assert len(candidates) == 1
    assert candidates[0].direction is SetupDirection.SHORT


def test_strategy_returns_empty_when_indicators_are_missing() -> None:
    frame = _strategy_frame({"close": 125.0}).drop(columns=["ema_200"])

    candidates = TrendContinuationLongStrategy().detect("RELIANCE", frame, _regime())

    assert candidates == []


def test_strategy_frame_has_no_look_ahead_bias() -> None:
    candles = _make_candles(230)
    prefix = compute_strategy_frame(candles[:210])
    full = compute_strategy_frame(candles)

    prefix_latest = prefix.iloc[-1]
    full_same_row = full.iloc[209]

    for column in ["ema_50", "ema_200", "ema50_slope_5", "rolling_high_55_prev"]:
        assert prefix_latest[column] == pytest.approx(full_same_row[column]), column


def _strategy_frame(latest_overrides: dict[str, float]) -> pd.DataFrame:
    rows: list[dict[str, object]] = []
    start = datetime(2024, 1, 1)
    for index in range(12):
        rows.append(
            {
                "timestamp": start + timedelta(days=index),
                "symbol": "RELIANCE",
                "interval": "1d",
                "open": 120.0,
                "high": 126.0,
                "low": 119.0,
                "close": 125.0,
                "volume": 1_000_000,
                "source": "csv",
                "ema_20": 122.0,
                "ema_50": 118.0,
                "ema_200": 100.0,
                "ema50_slope_5": 2.0,
                "rsi_14": 60.0,
                "histogram": 0.4,
                "histogram_delta_1": 0.1,
                "volume_ratio_20": 1.4,
                "atr_14": 2.0,
                "atr_pct_14": 0.02,
                "rolling_high_20_prev": 130.0,
                "rolling_high_55_prev": 140.0,
                "rolling_low_20_prev": 100.0,
                "rolling_low_55_prev": 95.0,
                "swing_low_10": 118.0,
                "swing_high_10": 126.0,
            },
        )
    frame = pd.DataFrame(rows)
    for column, value in latest_overrides.items():
        frame.loc[frame.index[-1], column] = value
    return frame


def _regime(regime: MarketRegime = MarketRegime.BULLISH) -> RegimeResult:
    return RegimeResult(
        regime=regime,
        benchmark_symbol="NIFTY",
        interval=CandleInterval.ONE_DAY,
        message="test regime",
    )


def _make_candles(count: int) -> list[Candle]:
    start = datetime(2024, 1, 1)
    candles: list[Candle] = []
    for index in range(count):
        close = Decimal("100") + Decimal(index) / Decimal("2")
        candles.append(
            Candle(
                asset_symbol="RELIANCE",
                timestamp=start + timedelta(days=index),
                interval=CandleInterval.ONE_DAY,
                open=close - Decimal("1"),
                high=close + Decimal("2"),
                low=close - Decimal("2"),
                close=close,
                volume=1_000_000 + index,
                source=DataSource.CSV,
            ),
        )
    return candles
