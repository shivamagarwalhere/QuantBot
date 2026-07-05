"""Build proposed paper orders from saved trade decisions."""

from __future__ import annotations

from trade_commander.broker.models import Order, OrderSide, OrderType
from trade_commander.domain import DecisionAction
from trade_commander.tracking import SavedDecision


class DecisionOrderError(ValueError):
    """Raised when a saved decision cannot become a paper order."""


def order_from_saved_decision(
    decision: SavedDecision,
    quantity: float,
    price: float | None = None,
    order_type: OrderType = OrderType.MARKET,
) -> Order:
    """Create a proposed paper order from a saved decision snapshot."""

    action = DecisionAction(decision.decision)
    if action in {DecisionAction.STRONG_LONG, DecisionAction.LONG}:
        side = OrderSide.BUY
    elif action is DecisionAction.SHORT_CANDIDATE:
        side = OrderSide.SELL
    else:
        raise DecisionOrderError(
            f"Decision {decision.id} is {decision.decision}; only actionable decisions "
            "can become paper orders.",
        )

    fill_price = price if price is not None else decision.entry_trigger
    if fill_price is None:
        raise DecisionOrderError(f"Decision {decision.id} has no entry trigger.")

    return Order(
        symbol=decision.symbol,
        side=side,
        order_type=order_type,
        quantity=quantity,
        price=fill_price,
        stop_price=decision.stop_loss,
        decision_id=decision.id,
        notes=f"Proposed from saved decision {decision.id}",
    )
