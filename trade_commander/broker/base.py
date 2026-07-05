"""Broker interface definitions."""

from __future__ import annotations

from typing import Protocol

from trade_commander.broker.models import BrokerPosition, Order, OrderStatus


class Broker(Protocol):
    """Interface for broker implementations."""

    def get_positions(self) -> list[BrokerPosition]:
        """Return current broker positions."""

    def get_cash(self) -> float:
        """Return available cash."""

    def place_order(self, order: Order) -> Order:
        """Place an order through the broker."""

    def cancel_order(self, order_id: str) -> Order:
        """Cancel a pending order."""

    def get_order_status(self, order_id: str) -> OrderStatus:
        """Return an order status."""
