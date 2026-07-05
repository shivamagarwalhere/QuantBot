"""Deterministic setup detectors."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import pandas as pd

from trade_commander.domain import MarketRegime, SetupCandidate, SetupDirection
from trade_commander.regime import RegimeResult

TriggerMode = Literal["high", "close"]
StopMode = Literal["swing_low", "atr"]


@dataclass(frozen=True, slots=True)
class TrendContinuationLongConfig:
    """Configurable thresholds for trend continuation setups."""

    min_volume_ratio: float = 1.2
    rsi_min: float = 50.0
    rsi_max: float = 70.0
    trigger_mode: TriggerMode = "high"
    trigger_buffer_pct: float = 0.001
    stop_mode: StopMode = "swing_low"
    atr_stop_multiple: float = 2.0
    target_1_r: float = 2.0
    target_2_r: float = 3.0


@dataclass(frozen=True, slots=True)
class BreakoutLongConfig:
    """Configurable thresholds for breakout setups."""

    min_volume_ratio: float = 1.5
    max_atr_pct: float = 0.08
    trigger_buffer_pct: float = 0.001
    atr_stop_multiple: float = 1.5
    target_1_r: float = 2.0
    target_2_r: float = 3.0


@dataclass(frozen=True, slots=True)
class PullbackLongConfig:
    """Configurable thresholds for pullback setups."""

    pullback_lookback: int = 5
    near_ema_threshold_pct: float = 0.02
    rsi_min: float = 40.0
    rsi_max: float = 60.0
    breakdown_volume_ratio: float = 1.8
    trigger_buffer_pct: float = 0.001
    target_1_r: float = 2.0
    target_2_r: float = 3.0


@dataclass(frozen=True, slots=True)
class ReversalLongConfig:
    """Configurable thresholds for high-risk reversal setups."""

    rsi_oversold: float = 30.0
    rsi_recovery: float = 32.0
    rsi_lookback: int = 10
    support_threshold_pct: float = 0.03
    preferred_volume_ratio: float = 1.2
    trigger_buffer_pct: float = 0.001
    stop_buffer_pct: float = 0.002
    target_1_r: float = 1.5
    target_2_r: float = 2.0
    risk_multiplier: float = 0.5


@dataclass(frozen=True, slots=True)
class BreakdownShortOrAvoidConfig:
    """Configurable thresholds for downside breakdown setups."""

    shorting_enabled: bool = False
    max_rsi: float = 45.0
    min_volume_ratio: float = 1.5
    trigger_buffer_pct: float = 0.001
    atr_stop_multiple: float = 1.5
    target_1_r: float = 2.0
    target_2_r: float = 3.0


class TrendContinuationLongStrategy:
    """Detect long continuation setups in established uptrends."""

    name = "TrendContinuationLongStrategy"

    def __init__(self, config: TrendContinuationLongConfig | None = None) -> None:
        self.config = config or TrendContinuationLongConfig()

    def detect(
        self,
        symbol: str,
        candles_with_indicators: pd.DataFrame,
        regime_context: RegimeResult | None,
    ) -> list[SetupCandidate]:
        required_columns = [
            "timestamp",
            "close",
            "high",
            "low",
            "ema_50",
            "ema_200",
            "ema50_slope_5",
            "rsi_14",
            "histogram",
            "histogram_delta_1",
            "volume_ratio_20",
            "atr_14",
            "swing_low_10",
        ]
        if _missing_required_data(candles_with_indicators, required_columns):
            return []

        latest = candles_with_indicators.iloc[-1]
        config = self.config
        close = float(latest["close"])
        ema50 = float(latest["ema_50"])
        ema200 = float(latest["ema_200"])
        histogram = float(latest["histogram"])
        histogram_delta = float(latest["histogram_delta_1"])

        if not (
            close > ema50 > ema200
            and float(latest["ema50_slope_5"]) > 0
            and config.rsi_min <= float(latest["rsi_14"]) <= config.rsi_max
            and (histogram > 0 or histogram_delta > 0)
            and float(latest["volume_ratio_20"]) >= config.min_volume_ratio
        ):
            return []

        trigger_base = float(latest["high"] if config.trigger_mode == "high" else latest["close"])
        trigger = _with_long_buffer(trigger_base, config.trigger_buffer_pct)
        stop = _long_stop(
            latest=latest,
            trigger=trigger,
            preferred_price=float(latest["swing_low_10"]),
            atr_multiple=config.atr_stop_multiple,
            stop_mode=config.stop_mode,
        )
        targets = _long_targets(trigger, stop, config.target_1_r, config.target_2_r)
        if targets is None:
            return []

        reasons = [
            "close > EMA50 > EMA200",
            "EMA50 slope is positive",
            "RSI is in the 50-70 continuation zone",
            "MACD histogram is positive or improving",
            f"volume ratio >= {config.min_volume_ratio}",
        ]
        warnings = _regime_warnings(regime_context)

        return [
            _candidate(
                symbol=symbol,
                strategy_name=self.name,
                direction=SetupDirection.LONG,
                setup_type="trend_continuation_long",
                trigger_price=trigger,
                suggested_stop=stop,
                target_1=targets[0],
                target_2=targets[1],
                invalidation_price=stop,
                raw_score=82,
                reasons=reasons,
                warnings=warnings,
                latest=latest,
                metadata={
                    "trigger_mode": config.trigger_mode,
                    "risk_per_share": trigger - stop,
                },
            ),
        ]


class BreakoutLongStrategy:
    """Detect volume-backed upside breakouts."""

    name = "BreakoutLongStrategy"

    def __init__(self, config: BreakoutLongConfig | None = None) -> None:
        self.config = config or BreakoutLongConfig()

    def detect(
        self,
        symbol: str,
        candles_with_indicators: pd.DataFrame,
        regime_context: RegimeResult | None,
    ) -> list[SetupCandidate]:
        required_columns = [
            "timestamp",
            "close",
            "high",
            "low",
            "rolling_high_20_prev",
            "rolling_high_55_prev",
            "volume_ratio_20",
            "atr_14",
            "atr_pct_14",
        ]
        if _missing_required_data(candles_with_indicators, required_columns):
            return []
        if regime_context is not None and regime_context.regime is MarketRegime.BEARISH:
            return []

        latest = candles_with_indicators.iloc[-1]
        config = self.config
        close = float(latest["close"])
        breakout_20 = close > float(latest["rolling_high_20_prev"])
        breakout_55 = close > float(latest["rolling_high_55_prev"])
        if not (
            (breakout_20 or breakout_55)
            and float(latest["volume_ratio_20"]) >= config.min_volume_ratio
            and float(latest["atr_pct_14"]) <= config.max_atr_pct
        ):
            return []

        trigger = _with_long_buffer(float(latest["high"]), config.trigger_buffer_pct)
        atr_stop = trigger - (float(latest["atr_14"]) * config.atr_stop_multiple)
        stop = min(float(latest["low"]), atr_stop)
        targets = _long_targets(trigger, stop, config.target_1_r, config.target_2_r)
        if targets is None:
            return []

        lookback = 55 if breakout_55 else 20
        reasons = [
            f"close broke above the prior {lookback}-day high",
            f"volume ratio >= {config.min_volume_ratio}",
            "ATR percentage is below the extreme-volatility filter",
            "market regime is not BEARISH",
        ]
        warnings = _regime_warnings(regime_context)

        return [
            _candidate(
                symbol=symbol,
                strategy_name=self.name,
                direction=SetupDirection.LONG,
                setup_type=f"breakout_{lookback}d_long",
                trigger_price=trigger,
                suggested_stop=stop,
                target_1=targets[0],
                target_2=targets[1],
                invalidation_price=stop,
                raw_score=85 if breakout_55 else 78,
                reasons=reasons,
                warnings=warnings,
                latest=latest,
                metadata={
                    "breakout_lookback": lookback,
                    "risk_per_share": trigger - stop,
                },
            ),
        ]


class PullbackLongStrategy:
    """Detect pullbacks inside broader uptrends."""

    name = "PullbackLongStrategy"

    def __init__(self, config: PullbackLongConfig | None = None) -> None:
        self.config = config or PullbackLongConfig()

    def detect(
        self,
        symbol: str,
        candles_with_indicators: pd.DataFrame,
        regime_context: RegimeResult | None,
    ) -> list[SetupCandidate]:
        required_columns = [
            "timestamp",
            "open",
            "close",
            "high",
            "low",
            "ema_20",
            "ema_50",
            "ema_200",
            "rsi_14",
            "volume_ratio_20",
            "swing_low_10",
        ]
        if _missing_required_data(candles_with_indicators, required_columns):
            return []

        latest = candles_with_indicators.iloc[-1]
        config = self.config
        recent = candles_with_indicators.tail(config.pullback_lookback)
        pulled_back = _recently_near_ema(recent, config.near_ema_threshold_pct)
        bearish_volume_breakdown = (
            float(latest["close"]) < float(latest["open"])
            and float(latest["volume_ratio_20"]) >= config.breakdown_volume_ratio
        )

        if not (
            float(latest["close"]) > float(latest["ema_200"])
            and float(latest["ema_50"]) > float(latest["ema_200"])
            and pulled_back
            and config.rsi_min <= float(latest["rsi_14"]) <= config.rsi_max
            and not bearish_volume_breakdown
        ):
            return []

        direction = (
            SetupDirection.LONG
            if _is_bullish_reversal(candles_with_indicators)
            else SetupDirection.WATCH
        )
        trigger = _with_long_buffer(float(latest["high"]), config.trigger_buffer_pct)
        stop = min(float(latest["swing_low_10"]), float(latest["low"]))
        targets = _long_targets(trigger, stop, config.target_1_r, config.target_2_r)
        if targets is None:
            return []

        reasons = [
            "close is above EMA200",
            "EMA50 is above EMA200",
            "price recently pulled back near EMA20 or EMA50",
            "RSI cooled into the 40-60 zone",
            "no large-volume bearish breakdown on the latest candle",
        ]
        warnings = _regime_warnings(regime_context)

        return [
            _candidate(
                symbol=symbol,
                strategy_name=self.name,
                direction=direction,
                setup_type="pullback_long",
                trigger_price=trigger,
                suggested_stop=stop,
                target_1=targets[0],
                target_2=targets[1],
                invalidation_price=stop,
                raw_score=76 if direction is SetupDirection.LONG else 64,
                reasons=reasons,
                warnings=warnings,
                latest=latest,
                metadata={
                    "confirmation": direction is SetupDirection.LONG,
                    "risk_per_share": trigger - stop,
                },
            ),
        ]


class ReversalLongStrategy:
    """Detect high-risk bullish reversal setups."""

    name = "ReversalLongStrategy"

    def __init__(self, config: ReversalLongConfig | None = None) -> None:
        self.config = config or ReversalLongConfig()

    def detect(
        self,
        symbol: str,
        candles_with_indicators: pd.DataFrame,
        regime_context: RegimeResult | None,
    ) -> list[SetupCandidate]:
        required_columns = [
            "timestamp",
            "open",
            "close",
            "high",
            "low",
            "rsi_14",
            "rolling_low_20_prev",
            "volume_ratio_20",
        ]
        if _missing_required_data(candles_with_indicators, required_columns):
            return []
        if len(candles_with_indicators) < 2:
            return []

        latest = candles_with_indicators.iloc[-1]
        previous = candles_with_indicators.iloc[-2]
        config = self.config
        recent_rsi = candles_with_indicators["rsi_14"].tail(config.rsi_lookback)
        rsi_recovering = (
            recent_rsi.min() <= config.rsi_oversold
            and float(latest["rsi_14"]) >= config.rsi_recovery
            and float(latest["rsi_14"]) > float(previous["rsi_14"])
        )
        support = float(latest["rolling_low_20_prev"])
        close_near_support = _pct_distance(float(latest["close"]), support) <= (
            config.support_threshold_pct
        )
        bullish_candle = float(latest["close"]) > float(latest["open"])
        close_above_prior_high = float(latest["close"]) > float(previous["high"])
        if not (
            rsi_recovering
            and close_near_support
            and (bullish_candle or close_above_prior_high)
        ):
            return []

        trigger = _with_long_buffer(float(latest["high"]), config.trigger_buffer_pct)
        stop = min(float(latest["low"]), support) * (1 - config.stop_buffer_pct)
        targets = _long_targets(trigger, stop, config.target_1_r, config.target_2_r)
        if targets is None:
            return []

        warnings = ["high-risk reversal", *_regime_warnings(regime_context)]
        if float(latest["volume_ratio_20"]) < config.preferred_volume_ratio:
            warnings.append("volume confirmation is below preferred threshold")

        return [
            _candidate(
                symbol=symbol,
                strategy_name=self.name,
                direction=SetupDirection.LONG,
                setup_type="reversal_long",
                trigger_price=trigger,
                suggested_stop=stop,
                target_1=targets[0],
                target_2=targets[1],
                invalidation_price=stop,
                raw_score=62,
                reasons=[
                    "RSI was recently oversold and is now recovering",
                    "close is near rolling support",
                    "latest candle is bullish or closed above the prior high",
                ],
                warnings=warnings,
                latest=latest,
                metadata={
                    "risk_multiplier": config.risk_multiplier,
                    "volume_confirmed": float(latest["volume_ratio_20"])
                    >= config.preferred_volume_ratio,
                    "risk_per_share": trigger - stop,
                },
            ),
        ]


class BreakdownShortOrAvoidStrategy:
    """Detect downside breakdowns and avoid-long conditions."""

    name = "BreakdownShortOrAvoidStrategy"

    def __init__(self, config: BreakdownShortOrAvoidConfig | None = None) -> None:
        self.config = config or BreakdownShortOrAvoidConfig()

    def detect(
        self,
        symbol: str,
        candles_with_indicators: pd.DataFrame,
        regime_context: RegimeResult | None,
    ) -> list[SetupCandidate]:
        required_columns = [
            "timestamp",
            "close",
            "high",
            "low",
            "ema_50",
            "ema_200",
            "rsi_14",
            "rolling_low_20_prev",
            "volume_ratio_20",
            "atr_14",
        ]
        if _missing_required_data(candles_with_indicators, required_columns):
            return []

        latest = candles_with_indicators.iloc[-1]
        config = self.config
        if not (
            float(latest["close"]) < float(latest["ema_50"]) < float(latest["ema_200"])
            and float(latest["rsi_14"]) < config.max_rsi
            and float(latest["close"]) < float(latest["rolling_low_20_prev"])
            and float(latest["volume_ratio_20"]) >= config.min_volume_ratio
        ):
            return []

        trigger = float(latest["low"]) * (1 - config.trigger_buffer_pct)
        stop = max(
            float(latest["high"]),
            trigger + (float(latest["atr_14"]) * config.atr_stop_multiple),
        )
        targets = _short_targets(trigger, stop, config.target_1_r, config.target_2_r)
        if targets is None:
            return []

        direction = SetupDirection.SHORT if config.shorting_enabled else SetupDirection.AVOID
        reasons = [
            "close < EMA50 < EMA200",
            f"RSI < {config.max_rsi}",
            "breakdown below prior rolling low with elevated volume",
            "avoid longs",
        ]
        warnings = _regime_warnings(regime_context)
        if not config.shorting_enabled:
            warnings.append("shorting disabled; emitting AVOID instead of SHORT")

        return [
            _candidate(
                symbol=symbol,
                strategy_name=self.name,
                direction=direction,
                setup_type="breakdown_short_or_avoid",
                trigger_price=trigger,
                suggested_stop=stop,
                target_1=targets[0],
                target_2=targets[1],
                invalidation_price=stop,
                raw_score=78 if direction is SetupDirection.SHORT else 70,
                reasons=reasons,
                warnings=warnings,
                latest=latest,
                metadata={
                    "shorting_enabled": config.shorting_enabled,
                    "risk_per_share": stop - trigger,
                },
            ),
        ]


def _missing_required_data(frame: pd.DataFrame, required_columns: list[str]) -> bool:
    if frame.empty or any(column not in frame.columns for column in required_columns):
        return True
    latest = frame.iloc[-1]
    return any(pd.isna(latest[column]) for column in required_columns)


def _candidate(
    symbol: str,
    strategy_name: str,
    direction: SetupDirection,
    setup_type: str,
    trigger_price: float,
    suggested_stop: float,
    target_1: float,
    target_2: float,
    invalidation_price: float,
    raw_score: float,
    reasons: list[str],
    warnings: list[str],
    latest: pd.Series,
    metadata: dict[str, Any],
) -> SetupCandidate:
    return SetupCandidate(
        symbol=symbol.upper(),
        strategy_name=strategy_name,
        direction=direction,
        setup_type=setup_type,
        trigger_price=round(trigger_price, 4),
        suggested_stop=round(suggested_stop, 4),
        target_1=round(target_1, 4),
        target_2=round(target_2, 4),
        invalidation_price=round(invalidation_price, 4),
        raw_score=round(float(max(0, min(100, raw_score))), 2),
        reasons=reasons,
        warnings=warnings,
        created_at=_created_at(latest),
        metadata=metadata,
    )


def _created_at(latest: pd.Series) -> datetime:
    timestamp = latest.get("timestamp")
    if hasattr(timestamp, "to_pydatetime"):
        return timestamp.to_pydatetime()
    if isinstance(timestamp, datetime):
        return timestamp
    return datetime.now(UTC)


def _with_long_buffer(price: float, buffer_pct: float) -> float:
    return price * (1 + buffer_pct)


def _long_stop(
    latest: pd.Series,
    trigger: float,
    preferred_price: float,
    atr_multiple: float,
    stop_mode: StopMode,
) -> float:
    atr_stop = trigger - (float(latest["atr_14"]) * atr_multiple)
    if stop_mode == "atr":
        return atr_stop
    if preferred_price < trigger:
        return preferred_price
    return atr_stop


def _long_targets(
    trigger: float,
    stop: float,
    target_1_r: float,
    target_2_r: float,
) -> tuple[float, float] | None:
    risk = trigger - stop
    if risk <= 0:
        return None
    return trigger + (risk * target_1_r), trigger + (risk * target_2_r)


def _short_targets(
    trigger: float,
    stop: float,
    target_1_r: float,
    target_2_r: float,
) -> tuple[float, float] | None:
    risk = stop - trigger
    if risk <= 0:
        return None
    return trigger - (risk * target_1_r), trigger - (risk * target_2_r)


def _recently_near_ema(recent: pd.DataFrame, threshold_pct: float) -> bool:
    for _, row in recent.iterrows():
        low = float(row["low"])
        close = float(row["close"])
        ema20 = float(row["ema_20"])
        ema50 = float(row["ema_50"])
        if min(
            _pct_distance(low, ema20),
            _pct_distance(close, ema20),
            _pct_distance(low, ema50),
            _pct_distance(close, ema50),
        ) <= threshold_pct:
            return True
    return False


def _is_bullish_reversal(frame: pd.DataFrame) -> bool:
    latest = frame.iloc[-1]
    if len(frame) < 2:
        return float(latest["close"]) > float(latest["open"])
    previous = frame.iloc[-2]
    return float(latest["close"]) > float(latest["open"]) or float(latest["close"]) > float(
        previous["high"],
    )


def _pct_distance(left: float, right: float) -> float:
    if right == 0:
        return float("inf")
    return abs((left / right) - 1)


def _regime_warnings(regime_context: RegimeResult | None) -> list[str]:
    if regime_context is None:
        return []
    if regime_context.regime is MarketRegime.UNKNOWN:
        return [f"market regime unknown: {regime_context.message}"]
    if regime_context.regime is MarketRegime.VOLATILE:
        return ["market regime is VOLATILE"]
    return []
