from __future__ import annotations

import pytest

from trade_commander.broker import (
    EXACT_LIVE_ORDER_CONFIRMATION,
    LiveOrderRejectedError,
    ManualConfirmationRequiredError,
    Order,
    OrderSide,
    OrderType,
    RealBrokerAdapter,
    RealBrokerDisabledError,
)
from trade_commander.config import load_config


def test_real_adapter_disabled_by_default() -> None:
    config = load_config({})

    with pytest.raises(RealBrokerDisabledError):
        RealBrokerAdapter(config)


def test_live_order_rejected_when_live_orders_disabled() -> None:
    config = load_config({"ENABLE_REAL_BROKER": "true"})
    adapter = RealBrokerAdapter(config)

    with pytest.raises(LiveOrderRejectedError, match="Live orders are disabled"):
        adapter.place_order(_order())


def test_manual_confirmation_required_when_live_orders_enabled() -> None:
    config = load_config(
        {
            "ENABLE_REAL_BROKER": "true",
            "ENABLE_LIVE_ORDERS": "true",
        },
    )
    adapter = RealBrokerAdapter(config)

    with pytest.raises(ManualConfirmationRequiredError, match="Manual confirmation"):
        adapter.place_order(_order(), confirmation_phrase="wrong phrase")


def test_exact_confirmation_still_reaches_not_implemented() -> None:
    config = load_config(
        {
            "ENABLE_REAL_BROKER": "true",
            "ENABLE_LIVE_ORDERS": "true",
            "REQUIRE_MANUAL_CONFIRMATION": "true",
        },
    )
    adapter = RealBrokerAdapter(config)

    with pytest.raises(NotImplementedError, match="No broker SDK is connected"):
        adapter.place_order(_order(), confirmation_phrase=EXACT_LIVE_ORDER_CONFIRMATION)


def test_real_broker_live_methods_are_not_implemented() -> None:
    config = load_config({"ENABLE_REAL_BROKER": "true"})
    adapter = RealBrokerAdapter(config)

    with pytest.raises(NotImplementedError, match="positions"):
        adapter.get_positions()
    with pytest.raises(NotImplementedError, match="cash"):
        adapter.get_cash()
    with pytest.raises(NotImplementedError, match="cancellation"):
        adapter.cancel_order("order-1")
    with pytest.raises(NotImplementedError, match="status"):
        adapter.get_order_status("order-1")


def test_credentials_are_not_exposed_in_repr_or_errors() -> None:
    secret = "super-secret-token"
    config = load_config({"ENABLE_REAL_BROKER": "true"})
    adapter = RealBrokerAdapter(config, credentials={"api_key": secret})

    assert adapter.credential_names == ("api_key",)
    assert secret not in repr(adapter)

    with pytest.raises(LiveOrderRejectedError) as exc_info:
        adapter.place_order(_order())

    assert secret not in str(exc_info.value)


def _order() -> Order:
    return Order(
        symbol="RELIANCE",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=1,
        price=100,
    )
