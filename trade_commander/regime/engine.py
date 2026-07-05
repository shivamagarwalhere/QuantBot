"""Market regime and relative strength calculations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import pandas as pd

from trade_commander.domain import Candle, CandleInterval, MarketRegime
from trade_commander.indicators.calculations import adx, atr, ema
from trade_commander.indicators.pipeline import candles_to_price_frame
from trade_commander.storage import SQLiteStorage

MIN_REGIME_CANDLES = 60
RELATIVE_STRENGTH_LOOKBACKS = (20, 60)


@dataclass(frozen=True, slots=True)
class RegimeConfig:
    """Thresholds used by the deterministic regime detector."""

    atr_pct_threshold: float = 0.03
    near_ema_threshold_pct: float = 0.015
    ema_alignment_threshold_pct: float = 0.01
    low_adx_threshold: float = 20.0
    weak_slope_threshold_pct: float = 0.001
    ema_slope_lookback: int = 5


@dataclass(frozen=True, slots=True)
class RegimeResult:
    """Structured market regime output for CLI and future scoring modules."""

    regime: MarketRegime
    benchmark_symbol: str
    interval: CandleInterval
    message: str
    close: float | None = None
    ema20: float | None = None
    ema50: float | None = None
    ema50_slope: float | None = None
    adx14: float | None = None
    atr_pct: float | None = None


@dataclass(frozen=True, slots=True)
class RelativeStrengthResult:
    """Relative strength score comparing an asset against a benchmark."""

    symbol: str
    benchmark_symbol: str
    interval: CandleInterval
    message: str
    score: float | None = None
    asset_return_20: float | None = None
    benchmark_return_20: float | None = None
    asset_return_60: float | None = None
    benchmark_return_60: float | None = None
    relative_return_20: float | None = None
    relative_return_60: float | None = None


def detect_market_regime(
    candles: Sequence[Candle],
    benchmark_symbol: str,
    interval: CandleInterval = CandleInterval.ONE_DAY,
    config: RegimeConfig | None = None,
) -> RegimeResult:
    """Detect broad market regime from benchmark candles."""

    regime_config = config or RegimeConfig()
    symbol = benchmark_symbol.upper()
    frame = candles_to_price_frame(candles)
    if frame.empty:
        return RegimeResult(
            regime=MarketRegime.UNKNOWN,
            benchmark_symbol=symbol,
            interval=interval,
            message=f"No candles found for benchmark {symbol}.",
        )
    if len(frame) < MIN_REGIME_CANDLES:
        return RegimeResult(
            regime=MarketRegime.UNKNOWN,
            benchmark_symbol=symbol,
            interval=interval,
            message=(
                f"Need at least {MIN_REGIME_CANDLES} candles for regime detection; "
                f"found {len(frame)}."
            ),
        )

    analysis = _build_regime_analysis_frame(frame)
    latest = analysis.iloc[-1]
    slope_row = analysis.iloc[-1 - regime_config.ema_slope_lookback]

    required_values = [
        latest["close"],
        latest["ema20"],
        latest["ema50"],
        latest["atr14"],
        slope_row["ema50"],
    ]
    if any(pd.isna(value) for value in required_values):
        return RegimeResult(
            regime=MarketRegime.UNKNOWN,
            benchmark_symbol=symbol,
            interval=interval,
            message="Insufficient indicator history for regime detection.",
        )

    close = float(latest["close"])
    ema20 = float(latest["ema20"])
    ema50 = float(latest["ema50"])
    ema50_slope = ema50 - float(slope_row["ema50"])
    ema50_slope_pct = ema50_slope / ema50 if ema50 else 0.0
    atr_pct = float(latest["atr14"]) / close if close else np.nan
    adx14 = _optional_float(latest["adx_14"])

    base_result = {
        "benchmark_symbol": symbol,
        "interval": interval,
        "close": close,
        "ema20": ema20,
        "ema50": ema50,
        "ema50_slope": ema50_slope,
        "adx14": adx14,
        "atr_pct": atr_pct,
    }

    if not pd.isna(atr_pct) and atr_pct > regime_config.atr_pct_threshold:
        return RegimeResult(
            regime=MarketRegime.VOLATILE,
            message="ATR percentage is above the configured volatility threshold.",
            **base_result,
        )

    if close > ema20 > ema50 and ema50_slope > 0:
        return RegimeResult(
            regime=MarketRegime.BULLISH,
            message="Close is above EMA20, EMA20 is above EMA50, and EMA50 slope is positive.",
            **base_result,
        )

    if close < ema20 < ema50 and ema50_slope < 0:
        return RegimeResult(
            regime=MarketRegime.BEARISH,
            message="Close is below EMA20, EMA20 is below EMA50, and EMA50 slope is negative.",
            **base_result,
        )

    if _is_sideways(close, ema20, ema50, ema50_slope_pct, adx14, regime_config):
        return RegimeResult(
            regime=MarketRegime.SIDEWAYS,
            message="Price is near key EMAs and trend strength is weak.",
            **base_result,
        )

    return RegimeResult(
        regime=MarketRegime.SIDEWAYS,
        message="No bullish or bearish alignment; treating market as sideways.",
        **base_result,
    )


def detect_market_regime_from_storage(
    storage: SQLiteStorage,
    benchmark_symbol: str,
    interval: CandleInterval = CandleInterval.ONE_DAY,
    config: RegimeConfig | None = None,
) -> RegimeResult:
    """Load benchmark candles from SQLite and detect market regime."""

    candles = storage.list_candles(symbol=benchmark_symbol, interval=interval)
    return detect_market_regime(
        candles=candles,
        benchmark_symbol=benchmark_symbol,
        interval=interval,
        config=config,
    )


def compute_relative_strength(
    asset_candles: Sequence[Candle],
    benchmark_candles: Sequence[Candle],
    symbol: str,
    benchmark_symbol: str,
    interval: CandleInterval = CandleInterval.ONE_DAY,
) -> RelativeStrengthResult:
    """Score asset strength versus benchmark from 0 to 100.

    The score starts at 50. Relative 20-session outperformance contributes 40%
    and relative 60-session outperformance contributes 60%. A 20 percentage
    point combined outperformance maps to 100; equivalent underperformance maps
    to 0.
    """

    normalized_symbol = symbol.upper()
    normalized_benchmark = benchmark_symbol.upper()
    merged = _build_relative_strength_frame(asset_candles, benchmark_candles)
    if merged.empty:
        return RelativeStrengthResult(
            symbol=normalized_symbol,
            benchmark_symbol=normalized_benchmark,
            interval=interval,
            message="No overlapping candles found for relative strength calculation.",
        )

    min_required_rows = max(RELATIVE_STRENGTH_LOOKBACKS) + 1
    if len(merged) < min_required_rows:
        return RelativeStrengthResult(
            symbol=normalized_symbol,
            benchmark_symbol=normalized_benchmark,
            interval=interval,
            message=(
                f"Need at least {min_required_rows} overlapping candles; found {len(merged)}."
            ),
        )

    asset_return_20 = _period_return(merged["asset_close"], 20)
    benchmark_return_20 = _period_return(merged["benchmark_close"], 20)
    asset_return_60 = _period_return(merged["asset_close"], 60)
    benchmark_return_60 = _period_return(merged["benchmark_close"], 60)
    values = [asset_return_20, benchmark_return_20, asset_return_60, benchmark_return_60]
    if any(pd.isna(value) for value in values):
        return RelativeStrengthResult(
            symbol=normalized_symbol,
            benchmark_symbol=normalized_benchmark,
            interval=interval,
            message="Relative strength inputs contain missing or invalid prices.",
        )

    relative_20 = asset_return_20 - benchmark_return_20
    relative_60 = asset_return_60 - benchmark_return_60
    combined_relative = (0.4 * relative_20) + (0.6 * relative_60)
    score = float(np.clip(50 + (combined_relative * 250), 0, 100))

    return RelativeStrengthResult(
        symbol=normalized_symbol,
        benchmark_symbol=normalized_benchmark,
        interval=interval,
        message="Relative strength calculated from 20-session and 60-session returns.",
        score=score,
        asset_return_20=asset_return_20,
        benchmark_return_20=benchmark_return_20,
        asset_return_60=asset_return_60,
        benchmark_return_60=benchmark_return_60,
        relative_return_20=relative_20,
        relative_return_60=relative_60,
    )


def compute_relative_strength_from_storage(
    storage: SQLiteStorage,
    symbol: str,
    benchmark_symbol: str,
    interval: CandleInterval = CandleInterval.ONE_DAY,
) -> RelativeStrengthResult:
    """Load asset and benchmark candles from SQLite and compute relative strength."""

    asset_candles = storage.list_candles(symbol=symbol, interval=interval)
    benchmark_candles = storage.list_candles(symbol=benchmark_symbol, interval=interval)
    return compute_relative_strength(
        asset_candles=asset_candles,
        benchmark_candles=benchmark_candles,
        symbol=symbol,
        benchmark_symbol=benchmark_symbol,
        interval=interval,
    )


def _build_regime_analysis_frame(frame: pd.DataFrame) -> pd.DataFrame:
    analysis = frame.copy()
    analysis["ema20"] = ema(analysis["close"], window=20)
    analysis["ema50"] = ema(analysis["close"], window=50)
    analysis["atr14"] = atr(analysis["high"], analysis["low"], analysis["close"], period=14)
    analysis = analysis.join(adx(analysis["high"], analysis["low"], analysis["close"], period=14))
    return analysis


def _is_sideways(
    close: float,
    ema20: float,
    ema50: float,
    ema50_slope_pct: float,
    adx14: float | None,
    config: RegimeConfig,
) -> bool:
    price_near_ema20 = _pct_distance(close, ema20) <= config.near_ema_threshold_pct
    price_near_ema50 = _pct_distance(close, ema50) <= config.near_ema_threshold_pct
    emas_near = _pct_distance(ema20, ema50) <= config.ema_alignment_threshold_pct
    adx_low = adx14 is not None and adx14 <= config.low_adx_threshold
    weak_slope = abs(ema50_slope_pct) <= config.weak_slope_threshold_pct
    return price_near_ema20 and price_near_ema50 and emas_near and (adx_low or weak_slope)


def _build_relative_strength_frame(
    asset_candles: Sequence[Candle],
    benchmark_candles: Sequence[Candle],
) -> pd.DataFrame:
    asset_frame = candles_to_price_frame(asset_candles)
    benchmark_frame = candles_to_price_frame(benchmark_candles)
    if asset_frame.empty or benchmark_frame.empty:
        return pd.DataFrame(columns=["timestamp", "asset_close", "benchmark_close"])

    asset_close = asset_frame[["timestamp", "close"]].rename(columns={"close": "asset_close"})
    benchmark_close = benchmark_frame[["timestamp", "close"]].rename(
        columns={"close": "benchmark_close"},
    )
    merged = asset_close.merge(benchmark_close, on="timestamp", how="inner")
    return merged.sort_values("timestamp", kind="mergesort").reset_index(drop=True)


def _period_return(close: pd.Series, lookback: int) -> float:
    current = float(close.iloc[-1])
    previous = float(close.iloc[-1 - lookback])
    if previous <= 0:
        return np.nan
    return (current / previous) - 1


def _pct_distance(left: float, right: float) -> float:
    if right == 0:
        return np.inf
    return abs((left / right) - 1)


def _optional_float(value: object) -> float | None:
    if pd.isna(value):
        return None
    return float(value)
