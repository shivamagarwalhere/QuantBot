"""Paper broker pre-trade safety checks."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from trade_commander.broker.models import BrokerPosition, Order, OrderSide, PreTradeCheckResult
from trade_commander.domain import RiskProfile, RiskViolation
from trade_commander.tracking import SavedDecision


def run_pre_trade_checks(
    order: Order,
    cash: float,
    positions: Sequence[BrokerPosition],
    risk_profile: RiskProfile,
    daily_loss_amount: float,
    decision: SavedDecision | None = None,
    checked_at: datetime | None = None,
    decision_max_age_days: int = 5,
) -> PreTradeCheckResult:
    """Run deterministic safety checks before a paper broker order can fill."""

    now = checked_at or datetime.now()
    violations: list[RiskViolation] = []
    warnings: list[str] = []
    price = order.price or 0
    order_value = max(0.0, order.quantity * price)
    estimated_open_risk = _new_order_risk(order)
    existing_known_risk = sum(position.open_risk or 0 for position in positions)
    unknown_risk_symbols = [
        position.symbol
        for position in positions
        if position.quantity > 0 and position.open_risk is None
    ]

    if order.quantity <= 0:
        violations.append(
            RiskViolation("invalid_quantity", "Order quantity must be greater than 0."),
        )
    if price <= 0:
        violations.append(RiskViolation("missing_fill_price", "A supplied fill price is required."))

    daily_loss_limit = risk_profile.total_capital * risk_profile.max_daily_loss_pct / 100
    if daily_loss_amount >= daily_loss_limit:
        violations.append(RiskViolation("max_daily_loss", "Daily loss limit has been reached."))

    position = _position_for_symbol(positions, order.symbol)
    open_positions = sum(1 for item in positions if item.quantity > 0)
    if order.side is OrderSide.BUY:
        if order_value > cash:
            violations.append(RiskViolation("insufficient_cash", "Order value exceeds cash."))
        if position is not None and position.quantity > 0:
            warnings.append("duplicate symbol exposure")
        elif open_positions >= risk_profile.max_positions:
            violations.append(
                RiskViolation("max_positions", "Portfolio already has max open positions."),
            )
    elif position is None or position.quantity < order.quantity:
        violations.append(
            RiskViolation("insufficient_position", "SELL quantity exceeds current long position."),
        )

    if estimated_open_risk is None and order.side is OrderSide.BUY:
        warnings.append("open risk cannot be fully checked without a stop price")
    if unknown_risk_symbols:
        warnings.append(
            "open risk unknown for existing position(s): "
            + ", ".join(sorted(unknown_risk_symbols)),
        )
    if estimated_open_risk is not None:
        max_open_risk = risk_profile.total_capital * risk_profile.max_total_open_risk_pct / 100
        if existing_known_risk + estimated_open_risk > max_open_risk:
            violations.append(
                RiskViolation("max_open_risk", "Order would exceed max total open risk."),
            )

    if decision is not None and now - decision.as_of_date > timedelta(days=decision_max_age_days):
        violations.append(
            RiskViolation("stale_decision", "Decision is too stale for a paper order."),
        )

    return PreTradeCheckResult(
        accepted=not any(violation.severity == "error" for violation in violations),
        violations=violations,
        warnings=warnings,
        order_value=round(order_value, 2),
        estimated_open_risk=None if estimated_open_risk is None else round(estimated_open_risk, 2),
        checked_at=now,
    )


def _new_order_risk(order: Order) -> float | None:
    if order.side is not OrderSide.BUY or order.price is None or order.stop_price is None:
        return None
    risk_per_share = order.price - order.stop_price
    if risk_per_share <= 0:
        return None
    return risk_per_share * order.quantity


def _position_for_symbol(
    positions: Sequence[BrokerPosition],
    symbol: str,
) -> BrokerPosition | None:
    symbol_key = symbol.upper()
    for position in positions:
        if position.symbol == symbol_key:
            return position
    return None
