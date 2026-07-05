from __future__ import annotations

from datetime import datetime

from trade_commander.domain import (
    Conviction,
    DecisionAction,
    MarketRegime,
    RiskProfile,
    SetupDirection,
    TradeDecision,
)
from trade_commander.risk import size_position, size_trade_decision


def test_normal_position_size() -> None:
    result = size_position(
        symbol="RELIANCE",
        side=SetupDirection.LONG,
        entry=2500,
        stop=2450,
        risk_profile=RiskProfile(total_capital=100000, risk_per_trade_pct=1),
    )

    assert result.accepted is True
    assert result.quantity == 20
    assert result.risk_per_share == 50
    assert result.actual_risk_amount == 1000
    assert result.capital_required == 50000


def test_stop_too_close_is_rejected() -> None:
    result = size_position(
        symbol="RELIANCE",
        side=SetupDirection.LONG,
        entry=2500,
        stop=2499,
        risk_profile=RiskProfile(total_capital=100000, risk_per_trade_pct=1),
    )

    assert result.accepted is False
    assert any(violation.code == "stop_too_close" for violation in result.violations)


def test_stop_invalid_for_long_is_rejected() -> None:
    result = size_position(
        symbol="RELIANCE",
        side=SetupDirection.LONG,
        entry=2500,
        stop=2520,
        risk_profile=RiskProfile(total_capital=100000, risk_per_trade_pct=1),
    )

    assert result.accepted is False
    assert any(violation.code == "invalid_stop_side" for violation in result.violations)


def test_capital_cap_limits_quantity() -> None:
    result = size_position(
        symbol="RELIANCE",
        side=SetupDirection.LONG,
        entry=2500,
        stop=2450,
        risk_profile=RiskProfile(total_capital=100000, risk_per_trade_pct=50),
    )

    assert result.accepted is True
    assert result.quantity == 40
    assert result.actual_risk_amount == 2000
    assert "quantity capped by available capital" in result.warnings


def test_whole_share_rounding() -> None:
    result = size_position(
        symbol="RELIANCE",
        side=SetupDirection.LONG,
        entry=333,
        stop=320,
        risk_profile=RiskProfile(total_capital=100000, risk_per_trade_pct=1),
    )

    assert result.accepted is True
    assert result.quantity == 76


def test_regime_risk_multiplier_reduces_position_size() -> None:
    result = size_position(
        symbol="RELIANCE",
        side=SetupDirection.LONG,
        entry=2500,
        stop=2450,
        risk_profile=RiskProfile(total_capital=100000, risk_per_trade_pct=1),
        regime=MarketRegime.SIDEWAYS,
    )

    assert result.accepted is True
    assert result.risk_multiplier == 0.65
    assert result.quantity == 13
    assert any("sideways" in warning for warning in result.warnings)


def test_high_atr_reduces_position_size() -> None:
    result = size_position(
        symbol="RELIANCE",
        side=SetupDirection.LONG,
        entry=2500,
        stop=2450,
        risk_profile=RiskProfile(total_capital=100000, risk_per_trade_pct=1),
        atr_pct=0.08,
    )

    assert result.accepted is True
    assert result.risk_multiplier == 0.5
    assert result.quantity == 10
    assert any("high ATR" in warning for warning in result.warnings)


def test_size_trade_decision_attaches_position_size() -> None:
    decision = _decision()

    sized = size_trade_decision(
        decision,
        RiskProfile(total_capital=100000, risk_per_trade_pct=1),
    )

    assert sized.position_size is not None
    assert sized.position_size.accepted is True
    assert sized.position_size.quantity == 20


def _decision() -> TradeDecision:
    return TradeDecision(
        symbol="RELIANCE",
        as_of_date=datetime(2024, 1, 1),
        decision=DecisionAction.LONG,
        conviction=Conviction.STRONG,
        score=80,
        direction=SetupDirection.LONG,
        primary_strategy="TrendContinuationLongStrategy",
        entry_trigger=2500,
        entry_zone_low=2490,
        entry_zone_high=2500,
        stop_loss=2450,
        target_1=2600,
        target_2=2650,
        target_3=2700,
        risk_reward_to_t1=2,
        risk_reward_to_t2=3,
        invalidation=2450,
        position_risk_multiplier=1,
        reasons=["test"],
        warnings=[],
        supporting_setups=[],
        conflicting_setups=[],
        regime=MarketRegime.BULLISH,
        relative_strength_score=80,
        created_at=datetime(2024, 1, 1),
    )
