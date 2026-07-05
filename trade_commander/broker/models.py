"""Broker abstraction models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from trade_commander.domain import RiskViolation


class OrderSide(StrEnum):
    """Supported paper broker order sides."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    """Supported paper broker order types."""

    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_LOSS = "STOP_LOSS"


class OrderStatus(StrEnum):
    """Paper order lifecycle statuses."""

    PROPOSED = "PROPOSED"
    PENDING = "PENDING"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class Fill:
    """One simulated paper broker fill."""

    order_id: str
    symbol: str
    side: OrderSide
    quantity: float
    price: float
    filled_at: datetime


@dataclass(frozen=True, slots=True)
class Order:
    """Paper broker order request or stored order."""

    symbol: str
    side: OrderSide
    order_type: OrderType
    quantity: float
    price: float | None = None
    stop_price: float | None = None
    order_id: str | None = None
    status: OrderStatus = OrderStatus.PROPOSED
    decision_id: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    filled_at: datetime | None = None
    filled_quantity: float = 0
    average_fill_price: float | None = None
    realized_pnl: float | None = None
    notes: str | None = None
    rejection_reason: str | None = None


@dataclass(frozen=True, slots=True)
class BrokerPosition:
    """Aggregated paper broker position."""

    symbol: str
    quantity: float
    average_price: float
    stop_price: float | None
    realized_pnl: float
    updated_at: datetime

    @property
    def open_risk(self) -> float | None:
        """Return known open risk when a protective stop exists."""

        if self.stop_price is None or self.quantity <= 0:
            return None
        return max(0.0, (self.average_price - self.stop_price) * self.quantity)


@dataclass(frozen=True, slots=True)
class PreTradeCheckResult:
    """Result of paper broker safety checks."""

    accepted: bool
    violations: list[RiskViolation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    order_value: float = 0
    estimated_open_risk: float | None = None
    checked_at: datetime | None = None
