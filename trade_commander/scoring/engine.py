"""Final deterministic scoring and decision resolver."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pandas as pd

from trade_commander.domain import (
    CandleInterval,
    Conviction,
    DecisionAction,
    MarketRegime,
    SetupCandidate,
    SetupDirection,
    TradeDecision,
)
from trade_commander.regime import (
    RegimeConfig,
    RegimeResult,
    RelativeStrengthResult,
    compute_relative_strength_from_storage,
    detect_market_regime_from_storage,
)
from trade_commander.storage import SQLiteStorage
from trade_commander.strategies import (
    compute_strategy_frame_from_storage,
    default_strategies,
    scan_strategies,
)


@dataclass(frozen=True, slots=True)
class ScoringConfig:
    """Configurable thresholds for final decision scoring."""

    min_risk_reward_to_t1: float = 1.5
    max_atr_pct: float = 0.08
    shorting_enabled: bool = False
    entry_zone_buffer_pct: float = 0.003
    overextended_rsi: float = 75.0
    breakout_strong_volume_ratio: float = 2.0
    strong_bearish_conflict_score: float = 70.0
    weak_bullish_conflict_score: float = 70.0
    very_strong_reversal_score: float = 85.0


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    """Internal scored setup candidate."""

    candidate: SetupCandidate
    score: float
    risk_reward_to_t1: float | None
    risk_reward_to_t2: float | None
    reasons: list[str]
    warnings: list[str]
    components: dict[str, float]
    long_disqualified: bool = False


def build_trade_decision_from_storage(
    storage: SQLiteStorage,
    symbol: str,
    benchmark_symbol: str,
    interval: CandleInterval = CandleInterval.ONE_DAY,
    config: ScoringConfig | None = None,
    regime_config: RegimeConfig | None = None,
) -> TradeDecision:
    """Build the final deterministic trade decision from local SQLite data."""

    scoring_config = config or ScoringConfig()
    frame = compute_strategy_frame_from_storage(storage=storage, symbol=symbol, interval=interval)
    regime_context = detect_market_regime_from_storage(
        storage=storage,
        benchmark_symbol=benchmark_symbol,
        interval=interval,
        config=regime_config,
    )
    relative_strength = compute_relative_strength_from_storage(
        storage=storage,
        symbol=symbol,
        benchmark_symbol=benchmark_symbol,
        interval=interval,
    )
    candidates = scan_strategies(
        symbol=symbol,
        candles_with_indicators=frame,
        regime_context=regime_context,
        strategies=default_strategies(shorting_enabled=scoring_config.shorting_enabled),
    )
    return resolve_trade_decision(
        symbol=symbol,
        candidates=candidates,
        candles_with_indicators=frame,
        regime_context=regime_context,
        relative_strength=relative_strength,
        config=scoring_config,
    )


def resolve_trade_decision(
    symbol: str,
    candidates: list[SetupCandidate],
    candles_with_indicators: pd.DataFrame,
    regime_context: RegimeResult | None,
    relative_strength: RelativeStrengthResult | None,
    config: ScoringConfig | None = None,
) -> TradeDecision:
    """Resolve many setup candidates into one final actionable decision."""

    scoring_config = config or ScoringConfig()
    normalized_symbol = symbol.upper()
    if candles_with_indicators.empty:
        return _empty_decision(
            symbol=normalized_symbol,
            reason=f"No local candles found for {normalized_symbol}.",
            regime_context=regime_context,
            relative_strength=relative_strength,
        )

    latest = candles_with_indicators.iloc[-1]
    if not candidates:
        return _empty_decision(
            symbol=normalized_symbol,
            reason="No strategy setup candidates detected.",
            regime_context=regime_context,
            relative_strength=relative_strength,
            as_of_date=_as_datetime(latest.get("timestamp")),
        )

    scored = [
        _score_candidate(candidate, latest, regime_context, relative_strength, scoring_config)
        for candidate in candidates
    ]
    bullish = [
        item
        for item in scored
        if item.candidate.direction in {SetupDirection.LONG, SetupDirection.WATCH}
    ]
    bearish = [
        item
        for item in scored
        if item.candidate.direction in {SetupDirection.SHORT, SetupDirection.AVOID}
    ]
    best_bullish = _best_candidate(bullish)
    best_bearish = _best_candidate(bearish)

    if _bearish_conflict_overrides(best_bullish, best_bearish, scoring_config):
        return _decision_from_bearish(
            symbol=normalized_symbol,
            scored_candidate=best_bearish,
            all_scored=scored,
            regime_context=regime_context,
            relative_strength=relative_strength,
            config=scoring_config,
        )

    if best_bullish is not None:
        return _decision_from_bullish(
            symbol=normalized_symbol,
            scored_candidate=best_bullish,
            all_scored=scored,
            regime_context=regime_context,
            relative_strength=relative_strength,
            config=scoring_config,
        )

    if best_bearish is not None:
        return _decision_from_bearish(
            symbol=normalized_symbol,
            scored_candidate=best_bearish,
            all_scored=scored,
            regime_context=regime_context,
            relative_strength=relative_strength,
            config=scoring_config,
        )

    return _empty_decision(
        symbol=normalized_symbol,
        reason="No usable setup candidates after scoring filters.",
        regime_context=regime_context,
        relative_strength=relative_strength,
        as_of_date=_as_datetime(latest.get("timestamp")),
    )


def _score_candidate(
    candidate: SetupCandidate,
    latest: pd.Series,
    regime_context: RegimeResult | None,
    relative_strength: RelativeStrengthResult | None,
    config: ScoringConfig,
) -> ScoredCandidate:
    direction = _scoring_direction(candidate)
    rr1 = _risk_reward(candidate, candidate.target_1)
    rr2 = _risk_reward(candidate, candidate.target_2)

    components = {
        "trend": _trend_score(latest, direction),
        "momentum": _momentum_score(latest, direction),
        "volume": _volume_score(latest),
        "volatility": _volatility_score(latest, config),
        "market_regime": _regime_score(regime_context, direction),
        "relative_strength": _relative_strength_score(relative_strength, direction),
        "risk_reward": _risk_reward_score(rr1, config),
    }
    warnings = list(candidate.warnings)
    reasons = list(candidate.reasons)
    score = sum(components.values())

    atr_pct = _safe_float(latest.get("atr_pct_14"))
    if atr_pct is not None and atr_pct > config.max_atr_pct:
        score -= 12
        warnings.append("ATR percentage is above the configured max volatility threshold")

    rsi = _safe_float(latest.get("rsi_14"))
    volume_ratio = _safe_float(latest.get("volume_ratio_20")) or 0.0
    if (
        direction is SetupDirection.LONG
        and rsi is not None
        and rsi > config.overextended_rsi
        and not (
            candidate.strategy_name == "BreakoutLongStrategy"
            and volume_ratio >= config.breakout_strong_volume_ratio
        )
    ):
        score -= 10
        warnings.append("RSI is overextended without very strong breakout volume")

    long_disqualified = False
    if direction is SetupDirection.LONG and rr1 is not None and rr1 < config.min_risk_reward_to_t1:
        long_disqualified = True
        warnings.append(
            f"risk-reward to target 1 is below minimum {config.min_risk_reward_to_t1}",
        )

    if (
        direction is SetupDirection.LONG
        and regime_context is not None
        and regime_context.regime is MarketRegime.BEARISH
    ):
        if candidate.strategy_name == "ReversalLongStrategy" and (
            score >= config.very_strong_reversal_score
        ):
            warnings.append("market regime is BEARISH; reversal long remains high risk")
        else:
            long_disqualified = True
            warnings.append("market regime is BEARISH; long setup is disqualified")

    if relative_strength is None or relative_strength.score is None:
        warnings.append("relative strength unavailable; using neutral fallback")
    if regime_context is None or regime_context.regime is MarketRegime.UNKNOWN:
        warnings.append("market regime unavailable or UNKNOWN; using cautious fallback")

    score = float(max(0, min(100, score)))
    reasons.append(_component_reason(components))
    return ScoredCandidate(
        candidate=candidate,
        score=score,
        risk_reward_to_t1=rr1,
        risk_reward_to_t2=rr2,
        reasons=reasons,
        warnings=_dedupe(warnings),
        components=components,
        long_disqualified=long_disqualified,
    )


def _decision_from_bullish(
    symbol: str,
    scored_candidate: ScoredCandidate,
    all_scored: list[ScoredCandidate],
    regime_context: RegimeResult | None,
    relative_strength: RelativeStrengthResult | None,
    config: ScoringConfig,
) -> TradeDecision:
    candidate = scored_candidate.candidate
    score = scored_candidate.score
    decision = _map_bullish_decision(score, scored_candidate, config)
    if scored_candidate.long_disqualified and decision in {
        DecisionAction.STRONG_LONG,
        DecisionAction.LONG,
    }:
        decision = DecisionAction.WATCH if score >= 55 else DecisionAction.WAIT
    if candidate.direction is SetupDirection.WATCH and decision in {
        DecisionAction.STRONG_LONG,
        DecisionAction.LONG,
    }:
        decision = DecisionAction.WATCH

    position_risk_multiplier = _position_risk_multiplier(decision, candidate)
    target_3 = _target_3(candidate)
    entry_low, entry_high = _entry_zone(candidate, config)
    return TradeDecision(
        symbol=symbol,
        as_of_date=candidate.created_at,
        decision=decision,
        conviction=_conviction(score),
        score=round(score, 2),
        direction=candidate.direction,
        primary_strategy=candidate.strategy_name,
        entry_trigger=candidate.trigger_price,
        entry_zone_low=entry_low,
        entry_zone_high=entry_high,
        stop_loss=candidate.suggested_stop,
        target_1=candidate.target_1,
        target_2=candidate.target_2,
        target_3=target_3,
        risk_reward_to_t1=scored_candidate.risk_reward_to_t1,
        risk_reward_to_t2=scored_candidate.risk_reward_to_t2,
        invalidation=candidate.invalidation_price,
        position_risk_multiplier=position_risk_multiplier,
        reasons=_dedupe(scored_candidate.reasons),
        warnings=_dedupe(scored_candidate.warnings),
        supporting_setups=_supporting_setups(scored_candidate, all_scored),
        conflicting_setups=_conflicting_setups(scored_candidate, all_scored),
        regime=_regime_value(regime_context),
        relative_strength_score=_relative_strength_value(relative_strength),
        created_at=datetime.now(UTC),
    )


def _decision_from_bearish(
    symbol: str,
    scored_candidate: ScoredCandidate,
    all_scored: list[ScoredCandidate],
    regime_context: RegimeResult | None,
    relative_strength: RelativeStrengthResult | None,
    config: ScoringConfig,
) -> TradeDecision:
    candidate = scored_candidate.candidate
    bearish_quality = scored_candidate.score
    score = round(max(0, 100 - bearish_quality), 2)
    decision = (
        DecisionAction.SHORT_CANDIDATE
        if config.shorting_enabled and candidate.direction is SetupDirection.SHORT
        else DecisionAction.AVOID
    )
    target_3 = _target_3(candidate)
    entry_low, entry_high = _entry_zone(candidate, config)
    warnings = list(scored_candidate.warnings)
    if decision is DecisionAction.AVOID and not config.shorting_enabled:
        warnings.append("shorting disabled; final decision is AVOID")

    return TradeDecision(
        symbol=symbol,
        as_of_date=candidate.created_at,
        decision=decision,
        conviction=_conviction(score),
        score=score,
        direction=candidate.direction,
        primary_strategy=candidate.strategy_name,
        entry_trigger=candidate.trigger_price,
        entry_zone_low=entry_low,
        entry_zone_high=entry_high,
        stop_loss=candidate.suggested_stop,
        target_1=candidate.target_1,
        target_2=candidate.target_2,
        target_3=target_3,
        risk_reward_to_t1=scored_candidate.risk_reward_to_t1,
        risk_reward_to_t2=scored_candidate.risk_reward_to_t2,
        invalidation=candidate.invalidation_price,
        position_risk_multiplier=0.5 if decision is DecisionAction.SHORT_CANDIDATE else 0.0,
        reasons=_dedupe(scored_candidate.reasons),
        warnings=_dedupe(warnings),
        supporting_setups=_supporting_setups(scored_candidate, all_scored),
        conflicting_setups=_conflicting_setups(scored_candidate, all_scored),
        regime=_regime_value(regime_context),
        relative_strength_score=_relative_strength_value(relative_strength),
        created_at=datetime.now(UTC),
    )


def _empty_decision(
    symbol: str,
    reason: str,
    regime_context: RegimeResult | None,
    relative_strength: RelativeStrengthResult | None,
    as_of_date: datetime | None = None,
) -> TradeDecision:
    warnings: list[str] = []
    if regime_context is not None and regime_context.regime is MarketRegime.UNKNOWN:
        warnings.append(regime_context.message)
    if relative_strength is not None and relative_strength.score is None:
        warnings.append(relative_strength.message)

    return TradeDecision(
        symbol=symbol,
        as_of_date=as_of_date,
        decision=DecisionAction.WAIT,
        conviction=Conviction.WEAK,
        score=50.0,
        direction=SetupDirection.WATCH,
        primary_strategy=None,
        entry_trigger=None,
        entry_zone_low=None,
        entry_zone_high=None,
        stop_loss=None,
        target_1=None,
        target_2=None,
        target_3=None,
        risk_reward_to_t1=None,
        risk_reward_to_t2=None,
        invalidation=None,
        position_risk_multiplier=0.0,
        reasons=[reason],
        warnings=_dedupe(warnings),
        supporting_setups=[],
        conflicting_setups=[],
        regime=_regime_value(regime_context),
        relative_strength_score=_relative_strength_value(relative_strength),
        created_at=datetime.now(UTC),
    )


def _map_bullish_decision(
    score: float,
    scored_candidate: ScoredCandidate,
    config: ScoringConfig,
) -> DecisionAction:
    if scored_candidate.risk_reward_to_t1 is None:
        return DecisionAction.WAIT
    if scored_candidate.risk_reward_to_t1 < config.min_risk_reward_to_t1:
        return DecisionAction.WATCH if score >= 55 else DecisionAction.WAIT
    if score >= 85:
        return DecisionAction.STRONG_LONG
    if score >= 70:
        return DecisionAction.LONG
    if score >= 55:
        return DecisionAction.WATCH
    if score >= 45:
        return DecisionAction.WAIT
    return DecisionAction.AVOID


def _conviction(score: float) -> Conviction:
    if score >= 85:
        return Conviction.VERY_STRONG
    if score >= 70:
        return Conviction.STRONG
    if score >= 55:
        return Conviction.MODERATE
    return Conviction.WEAK


def _best_candidate(scored: list[ScoredCandidate]) -> ScoredCandidate | None:
    if not scored:
        return None
    priority = {
        "BreakoutLongStrategy": 4,
        "TrendContinuationLongStrategy": 3,
        "PullbackLongStrategy": 2,
        "ReversalLongStrategy": 1,
        "BreakdownShortOrAvoidStrategy": 0,
    }
    return max(
        scored,
        key=lambda item: (
            item.score,
            priority.get(item.candidate.strategy_name, -1),
            item.candidate.raw_score,
        ),
    )


def _bearish_conflict_overrides(
    best_bullish: ScoredCandidate | None,
    best_bearish: ScoredCandidate | None,
    config: ScoringConfig,
) -> bool:
    if best_bearish is None:
        return False
    if best_bullish is None:
        return True
    return (
        best_bearish.candidate.raw_score >= config.strong_bearish_conflict_score
        and best_bullish.score < config.weak_bullish_conflict_score
    )


def _trend_score(latest: pd.Series, direction: SetupDirection) -> float:
    close = _safe_float(latest.get("close"))
    ema50 = _safe_float(latest.get("ema_50"))
    ema200 = _safe_float(latest.get("ema_200"))
    ema50_slope = _safe_float(latest.get("ema50_slope_5"))
    if None in {close, ema50, ema200}:
        return 10.0

    if direction in {SetupDirection.SHORT, SetupDirection.AVOID}:
        if close < ema50 < ema200:
            return 30.0
        if close < ema50:
            return 20.0
        return 5.0

    if close > ema50 > ema200 and (ema50_slope is None or ema50_slope > 0):
        return 30.0
    if close > ema50 > ema200:
        return 25.0
    if close > ema200 and ema50 > ema200:
        return 22.0
    if close > ema50:
        return 15.0
    return 5.0


def _momentum_score(latest: pd.Series, direction: SetupDirection) -> float:
    rsi = _safe_float(latest.get("rsi_14"))
    histogram = _safe_float(latest.get("histogram"))
    histogram_delta = _safe_float(latest.get("histogram_delta_1"))
    score = 0.0
    if direction in {SetupDirection.SHORT, SetupDirection.AVOID}:
        if rsi is not None and rsi < 45:
            score += 12
        if (histogram is not None and histogram < 0) or (
            histogram_delta is not None and histogram_delta < 0
        ):
            score += 8
        return score

    if rsi is not None:
        if 50 <= rsi <= 70:
            score += 12
        elif 40 <= rsi < 50 or 70 < rsi <= 75:
            score += 7
        elif 30 <= rsi < 40:
            score += 4
    if (histogram is not None and histogram > 0) or (
        histogram_delta is not None and histogram_delta > 0
    ):
        score += 8
    return score


def _volume_score(latest: pd.Series) -> float:
    volume_ratio = _safe_float(latest.get("volume_ratio_20"))
    if volume_ratio is None:
        return 5.0
    if volume_ratio >= 2.0:
        return 15.0
    if volume_ratio >= 1.5:
        return 12.0
    if volume_ratio >= 1.2:
        return 9.0
    if volume_ratio >= 1.0:
        return 6.0
    return 2.0


def _volatility_score(latest: pd.Series, config: ScoringConfig) -> float:
    atr_pct = _safe_float(latest.get("atr_pct_14"))
    if atr_pct is None:
        return 5.0
    if atr_pct <= config.max_atr_pct * 0.75:
        return 10.0
    if atr_pct <= config.max_atr_pct:
        return 7.0
    return 0.0


def _regime_score(regime_context: RegimeResult | None, direction: SetupDirection) -> float:
    if regime_context is None:
        return 4.0
    regime = regime_context.regime
    if direction in {SetupDirection.SHORT, SetupDirection.AVOID}:
        return {
            MarketRegime.BEARISH: 10.0,
            MarketRegime.SIDEWAYS: 5.0,
            MarketRegime.UNKNOWN: 4.0,
            MarketRegime.VOLATILE: 2.0,
            MarketRegime.BULLISH: 0.0,
        }[regime]
    return {
        MarketRegime.BULLISH: 10.0,
        MarketRegime.SIDEWAYS: 6.0,
        MarketRegime.UNKNOWN: 4.0,
        MarketRegime.VOLATILE: 2.0,
        MarketRegime.BEARISH: 0.0,
    }[regime]


def _relative_strength_score(
    relative_strength: RelativeStrengthResult | None,
    direction: SetupDirection,
) -> float:
    if relative_strength is None or relative_strength.score is None:
        return 4.0
    if direction in {SetupDirection.SHORT, SetupDirection.AVOID}:
        return (100 - relative_strength.score) / 10
    return relative_strength.score / 10


def _risk_reward_score(rr1: float | None, config: ScoringConfig) -> float:
    if rr1 is None:
        return 0.0
    if rr1 >= config.min_risk_reward_to_t1 * 1.5:
        return 5.0
    if rr1 >= config.min_risk_reward_to_t1:
        return 4.0
    if rr1 >= 1.0:
        return 2.0
    return 0.0


def _risk_reward(candidate: SetupCandidate, target: float) -> float | None:
    if candidate.direction in {SetupDirection.SHORT, SetupDirection.AVOID}:
        risk = candidate.suggested_stop - candidate.trigger_price
        reward = candidate.trigger_price - target
    else:
        risk = candidate.trigger_price - candidate.suggested_stop
        reward = target - candidate.trigger_price
    if risk <= 0:
        return None
    return reward / risk


def _position_risk_multiplier(decision: DecisionAction, candidate: SetupCandidate) -> float:
    if decision is DecisionAction.STRONG_LONG:
        base = 1.25
    elif decision is DecisionAction.LONG:
        base = 1.0
    elif decision is DecisionAction.WATCH:
        base = 0.35
    else:
        base = 0.0
    return round(base * float(candidate.metadata.get("risk_multiplier", 1.0)), 3)


def _target_3(candidate: SetupCandidate) -> float | None:
    rr2 = _risk_reward(candidate, candidate.target_2)
    if rr2 is None:
        return None
    if candidate.direction in {SetupDirection.SHORT, SetupDirection.AVOID}:
        risk = candidate.suggested_stop - candidate.trigger_price
        return round(candidate.trigger_price - (risk * 4), 4)
    risk = candidate.trigger_price - candidate.suggested_stop
    return round(candidate.trigger_price + (risk * 4), 4)


def _entry_zone(candidate: SetupCandidate, config: ScoringConfig) -> tuple[float, float]:
    if candidate.direction in {SetupDirection.SHORT, SetupDirection.AVOID}:
        return (
            round(candidate.trigger_price, 4),
            round(candidate.trigger_price * (1 + config.entry_zone_buffer_pct), 4),
        )
    return (
        round(candidate.trigger_price * (1 - config.entry_zone_buffer_pct), 4),
        round(candidate.trigger_price, 4),
    )


def _supporting_setups(
    primary: ScoredCandidate,
    all_scored: list[ScoredCandidate],
) -> list[str]:
    return [
        item.candidate.strategy_name
        for item in all_scored
        if item.candidate.strategy_name != primary.candidate.strategy_name
        and item.candidate.direction == primary.candidate.direction
    ]


def _conflicting_setups(
    primary: ScoredCandidate,
    all_scored: list[ScoredCandidate],
) -> list[str]:
    primary_is_bullish = primary.candidate.direction in {SetupDirection.LONG, SetupDirection.WATCH}
    conflicts: list[str] = []
    for item in all_scored:
        if item.candidate.strategy_name == primary.candidate.strategy_name:
            continue
        item_is_bullish = item.candidate.direction in {SetupDirection.LONG, SetupDirection.WATCH}
        if item_is_bullish != primary_is_bullish:
            conflicts.append(item.candidate.strategy_name)
    return conflicts


def _component_reason(components: dict[str, float]) -> str:
    return (
        "score components: "
        f"trend {components['trend']}/30, "
        f"momentum {components['momentum']}/20, "
        f"volume {components['volume']}/15, "
        f"volatility {components['volatility']}/10, "
        f"regime {components['market_regime']}/10, "
        f"relative strength {components['relative_strength']}/10, "
        f"risk-reward {components['risk_reward']}/5"
    )


def _scoring_direction(candidate: SetupCandidate) -> SetupDirection:
    if candidate.direction is SetupDirection.AVOID and "breakdown" in candidate.setup_type:
        return SetupDirection.SHORT
    return candidate.direction


def _regime_value(regime_context: RegimeResult | None) -> MarketRegime:
    if regime_context is None:
        return MarketRegime.UNKNOWN
    return regime_context.regime


def _relative_strength_value(relative_strength: RelativeStrengthResult | None) -> float | None:
    if relative_strength is None:
        return None
    return relative_strength.score


def _safe_float(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def _as_datetime(value: object) -> datetime | None:
    if value is None or pd.isna(value):
        return None
    if hasattr(value, "to_pydatetime"):
        return value.to_pydatetime()
    if isinstance(value, datetime):
        return value
    return None


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value for value in values if value))
