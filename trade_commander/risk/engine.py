"""Risk management and position sizing."""

from __future__ import annotations

import math
from dataclasses import replace

from trade_commander.domain import (
    DecisionAction,
    MarketRegime,
    PortfolioExposure,
    PositionSizeResult,
    RiskProfile,
    RiskViolation,
    SetupDirection,
    TradeDecision,
)

HIGH_ATR_PCT_THRESHOLD = 0.06


def size_position(
    symbol: str,
    side: SetupDirection,
    entry: float | None,
    stop: float | None,
    risk_profile: RiskProfile,
    target_1: float | None = None,
    target_2: float | None = None,
    target_3: float | None = None,
    portfolio_exposure: PortfolioExposure | None = None,
    regime: MarketRegime | None = None,
    decision_risk_multiplier: float = 1.0,
    atr_pct: float | None = None,
) -> PositionSizeResult:
    """Calculate strict risk-aware position sizing."""

    exposure = portfolio_exposure or PortfolioExposure()
    violations = _portfolio_violations(symbol, risk_profile, exposure)
    warnings: list[str] = []
    max_risk_amount = _max_risk_amount(risk_profile)
    empty_result = _empty_result(
        symbol=symbol,
        side=side,
        entry=entry,
        stop=stop,
        max_risk_amount=max_risk_amount,
        violations=violations,
        warnings=warnings,
    )

    if entry is None:
        violations.append(RiskViolation("missing_entry", "Entry price is required."))
    if stop is None:
        violations.append(RiskViolation("missing_stop", "Stop loss is required."))
    if entry is None or stop is None:
        return replace(empty_result, violations=violations, accepted=False)

    if entry <= 0:
        violations.append(RiskViolation("invalid_entry", "Entry price must be greater than 0."))
    if stop <= 0:
        violations.append(RiskViolation("invalid_stop", "Stop loss must be greater than 0."))
    if entry <= 0 or stop <= 0:
        return replace(empty_result, violations=violations, accepted=False)

    risk_per_share = _risk_per_share(side, entry, stop)
    if risk_per_share <= 0:
        violations.append(
            RiskViolation(
                "invalid_stop_side",
                "Stop must be below entry for longs and above entry for shorts.",
            ),
        )
    elif risk_per_share / entry < risk_profile.min_stop_distance_pct:
        violations.append(
            RiskViolation(
                "stop_too_close",
                "Stop is too close to entry for reliable position sizing.",
            ),
        )

    violations.extend(_target_violations(side, entry, target_1, target_2, target_3))
    if risk_per_share <= 0 or any(item.severity == "error" for item in violations):
        return replace(
            empty_result,
            risk_per_share=risk_per_share if risk_per_share > 0 else None,
            violations=violations,
            accepted=False,
        )

    risk_multiplier, adjustment_warnings = _risk_multiplier(
        side=side,
        regime=regime,
        decision_risk_multiplier=decision_risk_multiplier,
        atr_pct=atr_pct,
    )
    warnings.extend(adjustment_warnings)

    adjusted_risk_amount = max_risk_amount * risk_multiplier
    risk_quantity = adjusted_risk_amount / risk_per_share
    available_capital = exposure.available_capital or risk_profile.total_capital
    capital_quantity = available_capital / entry
    raw_quantity = min(risk_quantity, capital_quantity)
    if capital_quantity < risk_quantity:
        warnings.append("quantity capped by available capital")

    quantity = raw_quantity if risk_profile.allow_fractional_quantity else math.floor(raw_quantity)
    if quantity <= 0:
        violations.append(
            RiskViolation(
                "quantity_zero",
                "Calculated quantity is zero after risk and capital constraints.",
            ),
        )

    actual_risk_amount = quantity * risk_per_share
    total_open_risk_limit = risk_profile.total_capital * risk_profile.max_total_open_risk_pct / 100
    if exposure.open_risk_amount + actual_risk_amount > total_open_risk_limit:
        violations.append(
            RiskViolation(
                "max_total_open_risk",
                "Position would exceed max total open portfolio risk.",
            ),
        )

    capital_required = quantity * entry
    estimated_slippage = capital_required * risk_profile.slippage_pct / 100
    estimated_brokerage = risk_profile.brokerage_per_order
    total_estimated_cost = capital_required + estimated_slippage + estimated_brokerage

    accepted = not any(item.severity == "error" for item in violations)
    return PositionSizeResult(
        accepted=accepted,
        symbol=symbol.upper(),
        side=side,
        quantity=round(quantity, 6),
        entry=entry,
        stop=stop,
        risk_per_share=round(risk_per_share, 6),
        max_risk_amount=round(max_risk_amount, 2),
        adjusted_risk_amount=round(adjusted_risk_amount, 2),
        capital_required=round(capital_required, 2),
        estimated_slippage=round(estimated_slippage, 2),
        estimated_brokerage=round(estimated_brokerage, 2),
        total_estimated_cost=round(total_estimated_cost, 2),
        actual_risk_amount=round(actual_risk_amount, 2),
        risk_reward_to_t1=_risk_reward(side, entry, stop, target_1),
        risk_reward_to_t2=_risk_reward(side, entry, stop, target_2),
        risk_reward_to_t3=_risk_reward(side, entry, stop, target_3),
        risk_multiplier=round(risk_multiplier, 4),
        violations=violations,
        warnings=warnings,
    )


def size_trade_decision(
    decision: TradeDecision,
    risk_profile: RiskProfile,
    portfolio_exposure: PortfolioExposure | None = None,
    atr_pct: float | None = None,
) -> TradeDecision:
    """Attach position sizing to a final decision when it is actionable."""

    if decision.decision not in {
        DecisionAction.STRONG_LONG,
        DecisionAction.LONG,
        DecisionAction.SHORT_CANDIDATE,
    }:
        return replace(decision, position_size=None)

    side = (
        SetupDirection.SHORT
        if decision.decision is DecisionAction.SHORT_CANDIDATE
        else SetupDirection.LONG
    )
    result = size_position(
        symbol=decision.symbol,
        side=side,
        entry=decision.entry_trigger,
        stop=decision.stop_loss,
        risk_profile=risk_profile,
        target_1=decision.target_1,
        target_2=decision.target_2,
        target_3=decision.target_3,
        portfolio_exposure=portfolio_exposure,
        regime=decision.regime,
        decision_risk_multiplier=decision.position_risk_multiplier,
        atr_pct=atr_pct,
    )
    return replace(decision, position_size=result)


def _max_risk_amount(profile: RiskProfile) -> float:
    risk_amount = profile.total_capital * profile.risk_per_trade_pct / 100
    if profile.max_risk_per_trade_amount is not None:
        risk_amount = min(risk_amount, profile.max_risk_per_trade_amount)
    return risk_amount


def _risk_per_share(side: SetupDirection, entry: float, stop: float) -> float:
    if side is SetupDirection.SHORT:
        return stop - entry
    return entry - stop


def _target_violations(
    side: SetupDirection,
    entry: float,
    target_1: float | None,
    target_2: float | None,
    target_3: float | None,
) -> list[RiskViolation]:
    violations: list[RiskViolation] = []
    targets = [("target_1", target_1), ("target_2", target_2), ("target_3", target_3)]
    for name, target in targets:
        if target is None:
            continue
        if side is SetupDirection.SHORT and target >= entry:
            violations.append(RiskViolation(f"invalid_{name}", f"{name} must be below entry."))
        if side is not SetupDirection.SHORT and target <= entry:
            violations.append(RiskViolation(f"invalid_{name}", f"{name} must be above entry."))
    return violations


def _risk_multiplier(
    side: SetupDirection,
    regime: MarketRegime | None,
    decision_risk_multiplier: float,
    atr_pct: float | None,
) -> tuple[float, list[str]]:
    multiplier = max(0.0, decision_risk_multiplier)
    warnings: list[str] = []

    if regime is MarketRegime.SIDEWAYS:
        multiplier *= 0.65
        warnings.append("sideways regime risk reduction applied")
    elif regime is MarketRegime.BEARISH and side is SetupDirection.LONG:
        multiplier *= 0.25
        warnings.append("bearish regime long exposure reduction applied")
    elif regime is MarketRegime.BEARISH and side is SetupDirection.SHORT:
        multiplier *= 0.9
        warnings.append("bearish regime short exposure allowed with modest reduction")
    elif regime is MarketRegime.VOLATILE:
        multiplier *= 0.5
        warnings.append("volatile regime risk reduction applied")
    elif regime is MarketRegime.UNKNOWN:
        multiplier *= 0.5
        warnings.append("unknown regime risk reduction applied")

    if atr_pct is not None and atr_pct > HIGH_ATR_PCT_THRESHOLD:
        multiplier *= 0.5
        warnings.append("high ATR percentage risk reduction applied")

    return multiplier, warnings


def _risk_reward(
    side: SetupDirection,
    entry: float,
    stop: float,
    target: float | None,
) -> float | None:
    if target is None:
        return None
    risk = _risk_per_share(side, entry, stop)
    if risk <= 0:
        return None
    reward = entry - target if side is SetupDirection.SHORT else target - entry
    return round(reward / risk, 4)


def _portfolio_violations(
    symbol: str,
    profile: RiskProfile,
    exposure: PortfolioExposure,
) -> list[RiskViolation]:
    violations: list[RiskViolation] = []
    if exposure.open_positions >= profile.max_positions:
        violations.append(
            RiskViolation("max_positions", "Portfolio already has the maximum open positions."),
        )
    if symbol.upper() in {item.upper() for item in exposure.duplicate_symbols}:
        violations.append(
            RiskViolation("duplicate_symbol", "Portfolio already has exposure to this symbol."),
        )
    if exposure.sector_exposure_pct > profile.max_sector_exposure_pct:
        violations.append(
            RiskViolation("max_sector_exposure", "Sector exposure is above the configured limit."),
        )
    daily_loss_limit = profile.total_capital * profile.max_daily_loss_pct / 100
    if exposure.daily_loss_amount >= daily_loss_limit:
        violations.append(RiskViolation("max_daily_loss", "Daily loss limit has been reached."))
    return violations


def _empty_result(
    symbol: str,
    side: SetupDirection,
    entry: float | None,
    stop: float | None,
    max_risk_amount: float,
    violations: list[RiskViolation],
    warnings: list[str],
) -> PositionSizeResult:
    return PositionSizeResult(
        accepted=False,
        symbol=symbol.upper(),
        side=side,
        quantity=0,
        entry=entry,
        stop=stop,
        risk_per_share=None,
        max_risk_amount=round(max_risk_amount, 2),
        adjusted_risk_amount=0,
        capital_required=0,
        estimated_slippage=0,
        estimated_brokerage=0,
        total_estimated_cost=0,
        actual_risk_amount=0,
        risk_reward_to_t1=None,
        risk_reward_to_t2=None,
        risk_reward_to_t3=None,
        risk_multiplier=0,
        violations=violations,
        warnings=warnings,
    )
