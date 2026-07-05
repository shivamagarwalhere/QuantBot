"""Human-readable trade decision formatting."""

from __future__ import annotations

import re
from collections.abc import Iterable

from trade_commander.domain import (
    DecisionAction,
    PositionSizeResult,
    RiskProfile,
    SetupDirection,
    TradeDecision,
)

STRATEGY_LABELS = {
    "TrendContinuationLongStrategy": "Trend continuation",
    "BreakoutLongStrategy": "Breakout + volume expansion",
    "PullbackLongStrategy": "Pullback continuation",
    "ReversalLongStrategy": "High-risk reversal",
    "BreakdownShortOrAvoidStrategy": "Breakdown / avoid longs",
}


def format_trade_decision(
    decision: TradeDecision,
    risk_profile: RiskProfile | None = None,
) -> str:
    """Format a final decision as a sharp, reusable human-readable report."""

    why_lines = _bullet_lines(decision.reasons, empty_text="No supporting reasons supplied.")
    warning_lines = _bullet_lines(_warnings(decision), empty_text="None")

    lines = [
        f"{decision.symbol} \u2014 {_format_decision_action(decision.decision)}",
        f"Conviction: {_humanize_enum(decision.conviction.value)}",
        f"Score: {_format_score(decision.score)}/100",
        f"Setup: {_format_setup(decision.primary_strategy)}",
        f"Entry: {_format_entry(decision)}",
        f"Stop-loss: {_format_price(decision.stop_loss)}",
        f"Targets: {_format_targets(decision)}",
        f"Risk-reward: {_format_risk_reward(decision)}",
        f"Position size: {_format_position_size(decision.position_size, risk_profile)}",
        "",
        "Why:",
        *why_lines,
        "",
        "Warnings:",
        *warning_lines,
        "",
        "Invalidation:",
        _format_invalidation(decision),
    ]
    return "\n".join(lines)


def _format_decision_action(action: DecisionAction) -> str:
    return action.value.replace("_", " ")


def _humanize_enum(value: str) -> str:
    return value.replace("_", " ").title()


def _format_setup(strategy_name: str | None) -> str:
    if not strategy_name:
        return "No actionable setup"
    if strategy_name in STRATEGY_LABELS:
        return STRATEGY_LABELS[strategy_name]

    label = strategy_name.removesuffix("Strategy")
    label = re.sub(r"(?<!^)(?=[A-Z])", " ", label)
    return label.strip() or strategy_name


def _format_entry(decision: TradeDecision) -> str:
    if decision.entry_trigger is None:
        return "N/A"

    entry = _format_price(decision.entry_trigger)
    if (
        decision.decision is DecisionAction.SHORT_CANDIDATE
        or decision.direction is SetupDirection.SHORT
    ):
        return f"Short below {entry}"
    if decision.decision is DecisionAction.AVOID and decision.direction in {
        SetupDirection.AVOID,
        SetupDirection.SHORT,
    }:
        return f"Avoid longs below {entry}"
    if decision.decision is DecisionAction.EXIT or decision.direction is SetupDirection.EXIT:
        return f"Exit around {entry}"
    if decision.decision in {DecisionAction.STRONG_LONG, DecisionAction.LONG}:
        return f"Buy above {entry}"
    if decision.decision is DecisionAction.WATCH:
        return f"Watch above {entry}"
    if decision.decision is DecisionAction.WAIT:
        return f"Wait for confirmation above {entry}"
    if decision.decision is DecisionAction.AVOID:
        return f"No trade; setup trigger was {entry}"
    return "N/A"


def _format_targets(decision: TradeDecision) -> str:
    targets = [
        _format_price(target)
        for target in (decision.target_1, decision.target_2, decision.target_3)
        if target is not None
    ]
    return " / ".join(targets) if targets else "N/A"


def _format_risk_reward(decision: TradeDecision) -> str:
    multiples = [
        _format_r_multiple(value)
        for value in (decision.risk_reward_to_t1, decision.risk_reward_to_t2)
        if value is not None
    ]
    return " / ".join(multiples) if multiples else "N/A"


def _format_position_size(
    result: PositionSizeResult | None,
    risk_profile: RiskProfile | None,
) -> str:
    if result is None:
        return "N/A"

    context = _format_risk_context(risk_profile)
    if not result.accepted:
        reason = ", ".join(violation.code for violation in result.violations) or "risk rejected"
        return f"Rejected{context} ({reason})"

    share_label = "share" if result.quantity == 1 else "shares"
    if context:
        return f"{_format_quantity(result.quantity)} {share_label}{context}"

    return (
        f"{_format_quantity(result.quantity)} {share_label}, "
        f"{_format_money(result.capital_required)} capital required, "
        f"{_format_money(result.actual_risk_amount)} risk"
    )


def _format_risk_context(risk_profile: RiskProfile | None) -> str:
    if risk_profile is None:
        return ""

    return (
        f" at {_format_money(risk_profile.total_capital)} capital "
        f"and {_format_percent(risk_profile.risk_per_trade_pct)} risk"
    )


def _format_invalidation(decision: TradeDecision) -> str:
    if decision.invalidation is None:
        return "N/A"

    level = _format_price(decision.invalidation)
    if (
        decision.decision is DecisionAction.SHORT_CANDIDATE
        or decision.direction is SetupDirection.SHORT
    ):
        return f"Close above {level}"
    return f"Close below {level}"


def _warnings(decision: TradeDecision) -> list[str]:
    warnings = list(decision.warnings)
    if decision.position_size is None:
        return warnings

    warnings.extend(decision.position_size.warnings)
    warnings.extend(
        f"{violation.code}: {violation.message}" for violation in decision.position_size.violations
    )
    return warnings


def _bullet_lines(items: Iterable[str], empty_text: str) -> list[str]:
    lines = [f"- {item}" for item in items if item]
    return lines or [f"- {empty_text}"]


def _format_price(value: float | None) -> str:
    if value is None:
        return "N/A"
    return _format_plain_number(value)


def _format_money(value: float) -> str:
    return f"\u20b9{_format_grouped_number(value)}"


def _format_quantity(value: float) -> str:
    return _format_grouped_number(value)


def _format_score(value: float) -> str:
    return _format_plain_number(value)


def _format_percent(value: float) -> str:
    return f"{_format_plain_number(value)}%"


def _format_r_multiple(value: float) -> str:
    return f"{_format_plain_number(value)}R"


def _format_grouped_number(value: float) -> str:
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _format_plain_number(value: float) -> str:
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")
