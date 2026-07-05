from __future__ import annotations

from datetime import datetime

import pandas as pd

from trade_commander.domain import (
    CandleInterval,
    DecisionAction,
    MarketRegime,
    SetupCandidate,
    SetupDirection,
)
from trade_commander.regime import RegimeResult, RelativeStrengthResult
from trade_commander.scoring import resolve_trade_decision


def test_strong_long_case() -> None:
    decision = resolve_trade_decision(
        symbol="RELIANCE",
        candidates=[_candidate()],
        candles_with_indicators=_frame(),
        regime_context=_regime(MarketRegime.BULLISH),
        relative_strength=_relative_strength(80),
    )

    assert decision.decision is DecisionAction.STRONG_LONG
    assert decision.score >= 85
    assert decision.primary_strategy == "TrendContinuationLongStrategy"
    assert decision.risk_reward_to_t1 == 2.0
    assert decision.position_risk_multiplier > 1
    assert decision.reasons


def test_watch_case_from_watch_setup() -> None:
    decision = resolve_trade_decision(
        symbol="RELIANCE",
        candidates=[
            _candidate(strategy_name="PullbackLongStrategy", direction=SetupDirection.WATCH),
        ],
        candles_with_indicators=_frame(),
        regime_context=_regime(MarketRegime.BULLISH),
        relative_strength=_relative_strength(75),
    )

    assert decision.decision is DecisionAction.WATCH
    assert decision.direction is SetupDirection.WATCH


def test_avoid_case_from_bearish_breakdown_when_shorting_disabled() -> None:
    decision = resolve_trade_decision(
        symbol="RELIANCE",
        candidates=[
            _candidate(
                strategy_name="BreakdownShortOrAvoidStrategy",
                direction=SetupDirection.AVOID,
                setup_type="breakdown_short_or_avoid",
                trigger_price=80,
                suggested_stop=84,
                target_1=72,
                target_2=68,
                reasons=["avoid longs"],
                raw_score=78,
            ),
        ],
        candles_with_indicators=_frame(
            close=80,
            ema_50=90,
            ema_200=100,
            ema50_slope_5=-2,
            rsi_14=40,
            histogram=-0.2,
            histogram_delta_1=-0.1,
            volume_ratio_20=1.7,
        ),
        regime_context=_regime(MarketRegime.BEARISH),
        relative_strength=_relative_strength(20),
    )

    assert decision.decision is DecisionAction.AVOID
    assert decision.score < 30
    assert "avoid longs" in decision.reasons


def test_bearish_regime_penalizes_long() -> None:
    decision = resolve_trade_decision(
        symbol="RELIANCE",
        candidates=[_candidate()],
        candles_with_indicators=_frame(),
        regime_context=_regime(MarketRegime.BEARISH),
        relative_strength=_relative_strength(80),
    )

    assert decision.decision is DecisionAction.WATCH
    assert any("BEARISH" in warning for warning in decision.warnings)


def test_poor_risk_reward_rejects_long() -> None:
    decision = resolve_trade_decision(
        symbol="RELIANCE",
        candidates=[_candidate(target_1=104, target_2=106)],
        candles_with_indicators=_frame(),
        regime_context=_regime(MarketRegime.BULLISH),
        relative_strength=_relative_strength(80),
    )

    assert decision.decision is DecisionAction.WATCH
    assert decision.risk_reward_to_t1 is not None
    assert decision.risk_reward_to_t1 < 1.5
    assert any("risk-reward" in warning for warning in decision.warnings)


def test_conflict_resolution_prefers_avoid_over_weak_bullish_setup() -> None:
    decision = resolve_trade_decision(
        symbol="RELIANCE",
        candidates=[
            _candidate(
                strategy_name="PullbackLongStrategy",
                direction=SetupDirection.LONG,
                raw_score=60,
            ),
            _candidate(
                strategy_name="BreakdownShortOrAvoidStrategy",
                direction=SetupDirection.AVOID,
                setup_type="breakdown_short_or_avoid",
                trigger_price=80,
                suggested_stop=84,
                target_1=72,
                target_2=68,
                reasons=["avoid longs"],
                raw_score=78,
            ),
        ],
        candles_with_indicators=_frame(
            close=101,
            ema_50=100,
            ema_200=99,
            ema50_slope_5=0,
            rsi_14=46,
            histogram=-0.1,
            histogram_delta_1=-0.1,
            volume_ratio_20=1.0,
        ),
        regime_context=_regime(MarketRegime.SIDEWAYS),
        relative_strength=_relative_strength(45),
    )

    assert decision.decision is DecisionAction.AVOID
    assert decision.primary_strategy == "BreakdownShortOrAvoidStrategy"
    assert "PullbackLongStrategy" in decision.conflicting_setups


def test_missing_benchmark_fallback_is_explainable() -> None:
    decision = resolve_trade_decision(
        symbol="RELIANCE",
        candidates=[_candidate()],
        candles_with_indicators=_frame(),
        regime_context=_regime(
            MarketRegime.UNKNOWN,
            message="No candles found for benchmark NIFTY.",
        ),
        relative_strength=_relative_strength(None),
    )

    assert decision.regime is MarketRegime.UNKNOWN
    assert decision.relative_strength_score is None
    assert any("UNKNOWN" in warning for warning in decision.warnings)
    assert any("relative strength unavailable" in warning for warning in decision.warnings)


def _candidate(
    strategy_name: str = "TrendContinuationLongStrategy",
    direction: SetupDirection = SetupDirection.LONG,
    setup_type: str = "trend_continuation_long",
    trigger_price: float = 102,
    suggested_stop: float = 98,
    target_1: float = 110,
    target_2: float = 114,
    reasons: list[str] | None = None,
    raw_score: float = 82,
) -> SetupCandidate:
    return SetupCandidate(
        symbol="RELIANCE",
        strategy_name=strategy_name,
        direction=direction,
        setup_type=setup_type,
        trigger_price=trigger_price,
        suggested_stop=suggested_stop,
        target_1=target_1,
        target_2=target_2,
        invalidation_price=suggested_stop,
        raw_score=raw_score,
        reasons=reasons or ["test setup reason"],
        warnings=[],
        created_at=datetime(2024, 1, 1),
        metadata={"risk_per_share": abs(trigger_price - suggested_stop)},
    )


def _frame(
    close: float = 105,
    ema_50: float = 100,
    ema_200: float = 90,
    ema50_slope_5: float = 2,
    rsi_14: float = 60,
    histogram: float = 0.2,
    histogram_delta_1: float = 0.1,
    volume_ratio_20: float = 2.1,
    atr_pct_14: float = 0.02,
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "timestamp": datetime(2024, 1, 1),
                "close": close,
                "ema_50": ema_50,
                "ema_200": ema_200,
                "ema50_slope_5": ema50_slope_5,
                "rsi_14": rsi_14,
                "histogram": histogram,
                "histogram_delta_1": histogram_delta_1,
                "volume_ratio_20": volume_ratio_20,
                "atr_pct_14": atr_pct_14,
            },
        ],
    )


def _regime(
    regime: MarketRegime,
    message: str = "test regime",
) -> RegimeResult:
    return RegimeResult(
        regime=regime,
        benchmark_symbol="NIFTY",
        interval=CandleInterval.ONE_DAY,
        message=message,
    )


def _relative_strength(score: float | None) -> RelativeStrengthResult:
    return RelativeStrengthResult(
        symbol="RELIANCE",
        benchmark_symbol="NIFTY",
        interval=CandleInterval.ONE_DAY,
        message="test relative strength",
        score=score,
    )
