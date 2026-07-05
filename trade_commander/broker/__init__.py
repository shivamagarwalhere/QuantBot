"""Broker abstractions and paper broker implementation."""

from trade_commander.broker.base import Broker
from trade_commander.broker.decision_orders import DecisionOrderError, order_from_saved_decision
from trade_commander.broker.models import (
    BrokerPosition,
    Fill,
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    PreTradeCheckResult,
)
from trade_commander.broker.paper import PaperBroker, PaperBrokerError
from trade_commander.broker.real_adapter import (
    EXACT_LIVE_ORDER_CONFIRMATION,
    LiveOrderRejectedError,
    ManualConfirmationRequiredError,
    RealBrokerAdapter,
    RealBrokerAdapterError,
    RealBrokerDisabledError,
)
from trade_commander.broker.safety import run_pre_trade_checks

__all__ = [
    "Broker",
    "BrokerPosition",
    "DecisionOrderError",
    "EXACT_LIVE_ORDER_CONFIRMATION",
    "Fill",
    "LiveOrderRejectedError",
    "ManualConfirmationRequiredError",
    "Order",
    "OrderSide",
    "OrderStatus",
    "OrderType",
    "PaperBroker",
    "PaperBrokerError",
    "PreTradeCheckResult",
    "RealBrokerAdapter",
    "RealBrokerAdapterError",
    "RealBrokerDisabledError",
    "order_from_saved_decision",
    "run_pre_trade_checks",
]
