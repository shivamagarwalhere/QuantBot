"""Disabled-by-default real broker adapter skeleton.

This module intentionally contains no broker SDK imports and no network calls.
It exists only to define the safety boundary for a future real integration.
"""

from __future__ import annotations

from collections.abc import Mapping

from trade_commander.broker.models import BrokerPosition, Order, OrderStatus
from trade_commander.config import AppConfig

EXACT_LIVE_ORDER_CONFIRMATION = "I UNDERSTAND THIS IS A LIVE ORDER"


class RealBrokerAdapterError(RuntimeError):
    """Base error for the real broker adapter skeleton."""


class RealBrokerDisabledError(RealBrokerAdapterError):
    """Raised when the real broker adapter is disabled by configuration."""


class LiveOrderRejectedError(RealBrokerAdapterError):
    """Raised when a live order is blocked by safety configuration."""


class ManualConfirmationRequiredError(RealBrokerAdapterError):
    """Raised when the exact live-order confirmation phrase is missing."""


class RealBrokerAdapter:
    """Safe placeholder for a future real broker adapter."""

    def __init__(
        self,
        config: AppConfig,
        credentials: Mapping[str, str] | None = None,
    ) -> None:
        if not config.enable_real_broker:
            raise RealBrokerDisabledError(
                "Real broker adapter is disabled. Set ENABLE_REAL_BROKER=true only "
                "after a separate safety review.",
            )

        self._config = config
        self._credential_names = tuple(sorted((credentials or {}).keys()))

    def __repr__(self) -> str:
        return (
            "RealBrokerAdapter("
            f"enable_live_orders={self._config.enable_live_orders}, "
            f"require_manual_confirmation={self._config.require_manual_confirmation}, "
            f"credential_names={self._credential_names}, "
            "credentials=REDACTED)"
        )

    @property
    def credential_names(self) -> tuple[str, ...]:
        """Return configured credential names without exposing values."""

        return self._credential_names

    def get_positions(self) -> list[BrokerPosition]:
        """Placeholder for future real broker position retrieval."""

        raise NotImplementedError("Real broker positions are not implemented.")

    def get_cash(self) -> float:
        """Placeholder for future real broker cash retrieval."""

        raise NotImplementedError("Real broker cash retrieval is not implemented.")

    def place_order(
        self,
        order: Order,
        confirmation_phrase: str | None = None,
    ) -> Order:
        """Reject or block live order placement; no real order can be sent."""

        del order
        if not self._config.enable_live_orders:
            raise LiveOrderRejectedError(
                "Live orders are disabled. ENABLE_LIVE_ORDERS must be true before "
                "any future real adapter can attempt order placement.",
            )

        if (
            self._config.require_manual_confirmation
            and confirmation_phrase != EXACT_LIVE_ORDER_CONFIRMATION
        ):
            raise ManualConfirmationRequiredError(
                "Manual confirmation is required. Type the exact confirmation phrase "
                f"{EXACT_LIVE_ORDER_CONFIRMATION!r}.",
            )

        raise NotImplementedError(
            "Real broker order placement is not implemented. No broker SDK is connected.",
        )

    def cancel_order(self, order_id: str) -> Order:
        """Placeholder for future real broker cancellation."""

        del order_id
        raise NotImplementedError("Real broker order cancellation is not implemented.")

    def get_order_status(self, order_id: str) -> OrderStatus:
        """Placeholder for future real broker order status retrieval."""

        del order_id
        raise NotImplementedError("Real broker order status is not implemented.")
