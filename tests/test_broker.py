from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from trade_commander.broker import (
    Order,
    OrderSide,
    OrderStatus,
    OrderType,
    PaperBroker,
    order_from_saved_decision,
)
from trade_commander.domain import (
    Conviction,
    DecisionAction,
    MarketRegime,
    RiskProfile,
    SetupDirection,
    TradeDecision,
)
from trade_commander.storage import SQLiteStorage

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_paper_order_lifecycle_updates_cash_and_position(tmp_path: Path) -> None:
    broker = _broker(tmp_path, initial_cash=10_000)

    order = broker.place_order(
        Order(
            symbol="RELIANCE",
            side=OrderSide.BUY,
            order_type=OrderType.MARKET,
            quantity=10,
            price=100,
            stop_price=90,
        ),
    )

    assert order.status is OrderStatus.FILLED
    assert broker.get_order_status(order.order_id or "") is OrderStatus.FILLED
    assert broker.get_cash() == 9000
    positions = broker.get_positions()
    assert len(positions) == 1
    assert positions[0].symbol == "RELIANCE"
    assert positions[0].quantity == 10
    assert positions[0].average_price == 100
    assert positions[0].open_risk == 100


def test_paper_position_updates_on_partial_sell(tmp_path: Path) -> None:
    broker = _broker(tmp_path, initial_cash=20_000)
    broker.place_order(
        Order("RELIANCE", OrderSide.BUY, OrderType.MARKET, quantity=10, price=100),
    )
    broker.place_order(
        Order("RELIANCE", OrderSide.BUY, OrderType.MARKET, quantity=10, price=110),
    )

    sell = broker.place_order(
        Order("RELIANCE", OrderSide.SELL, OrderType.MARKET, quantity=5, price=120),
    )

    position = broker.get_positions()[0]
    assert sell.status is OrderStatus.FILLED
    assert sell.realized_pnl == 75
    assert position.quantity == 15
    assert position.average_price == 105
    assert position.realized_pnl == 75


def test_pre_trade_rejection_persists_rejected_order(tmp_path: Path) -> None:
    broker = _broker(tmp_path, initial_cash=1_000)

    order = broker.place_order(
        Order("RELIANCE", OrderSide.BUY, OrderType.MARKET, quantity=100, price=20),
    )

    assert order.status is OrderStatus.REJECTED
    assert "Order value exceeds cash" in (order.rejection_reason or "")
    assert broker.get_positions() == []
    assert broker.list_orders()[0].status is OrderStatus.REJECTED


def test_max_open_risk_rejection(tmp_path: Path) -> None:
    broker = PaperBroker(
        storage=SQLiteStorage.from_path(tmp_path / "broker.sqlite3"),
        risk_profile=RiskProfile(total_capital=10_000, max_total_open_risk_pct=1),
        initial_cash=10_000,
        clock=lambda: datetime(2024, 1, 2, 10, 0),
    )

    order = broker.place_order(
        Order(
            "RELIANCE",
            OrderSide.BUY,
            OrderType.MARKET,
            quantity=20,
            price=100,
            stop_price=90,
        ),
    )

    assert order.status is OrderStatus.REJECTED
    assert "open risk" in (order.rejection_reason or "")


def test_max_daily_loss_rejection(tmp_path: Path) -> None:
    broker = PaperBroker(
        storage=SQLiteStorage.from_path(tmp_path / "broker.sqlite3"),
        risk_profile=RiskProfile(total_capital=10_000, max_daily_loss_pct=1),
        initial_cash=10_000,
        clock=lambda: datetime(2024, 1, 2, 10, 0),
    )
    broker.place_order(
        Order("RELIANCE", OrderSide.BUY, OrderType.MARKET, quantity=10, price=100),
    )
    broker.place_order(
        Order("RELIANCE", OrderSide.SELL, OrderType.MARKET, quantity=10, price=80),
    )

    order = broker.place_order(
        Order("TCS", OrderSide.BUY, OrderType.MARKET, quantity=1, price=100),
    )

    assert order.status is OrderStatus.REJECTED
    assert "Daily loss limit" in (order.rejection_reason or "")


def test_stale_decision_rejection(tmp_path: Path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "broker.sqlite3")
    storage.initialize()
    decision_id = storage.save_decisions([_decision(as_of=datetime(2024, 1, 1))])[0]
    broker = PaperBroker(
        storage=storage,
        risk_profile=RiskProfile(total_capital=100_000),
        initial_cash=100_000,
        decision_max_age_days=5,
        clock=lambda: datetime(2024, 1, 10),
    )
    saved = storage.get_decision(decision_id)
    assert saved is not None

    order = broker.place_order(order_from_saved_decision(saved, quantity=10))

    assert order.status is OrderStatus.REJECTED
    assert "too stale" in (order.rejection_reason or "")


def test_duplicate_exposure_warning_from_pre_trade_check(tmp_path: Path) -> None:
    broker = _broker(tmp_path, initial_cash=20_000)
    broker.place_order(
        Order("RELIANCE", OrderSide.BUY, OrderType.MARKET, quantity=10, price=100),
    )

    result = broker.check_order(
        Order("RELIANCE", OrderSide.BUY, OrderType.MARKET, quantity=1, price=100),
    )

    assert result.accepted is True
    assert "duplicate symbol exposure" in result.warnings


def test_cli_paper_broker_place_and_positions(tmp_path: Path) -> None:
    env = _env(tmp_path)

    placed = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "broker",
            "paper",
            "place",
            "--symbol",
            "RELIANCE",
            "--side",
            "BUY",
            "--qty",
            "10",
            "--price",
            "2500",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    positions = subprocess.run(
        [sys.executable, "-m", "trade_commander", "broker", "paper", "positions"],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "Pre-trade check: PASS" in placed.stdout
    assert "Status: FILLED" in placed.stdout
    assert "RELIANCE" in positions.stdout
    assert "2500" in positions.stdout


def test_cli_from_decision_requires_confirm(tmp_path: Path) -> None:
    env = _env(tmp_path)
    storage = SQLiteStorage(env["TRADE_COMMANDER_DATABASE_URL"])
    storage.initialize()
    decision_id = storage.save_decisions([_decision(as_of=datetime.now())])[0]

    proposed = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "broker",
            "paper",
            "from-decision",
            "--decision-id",
            str(decision_id),
            "--qty",
            "10",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    orders = subprocess.run(
        [sys.executable, "-m", "trade_commander", "broker", "paper", "orders"],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "Proposed paper order" in proposed.stdout
    assert "Not placed. Re-run with --confirm" in proposed.stdout
    assert "No paper broker orders found." in orders.stdout


def _broker(tmp_path: Path, initial_cash: float) -> PaperBroker:
    return PaperBroker(
        storage=SQLiteStorage.from_path(tmp_path / "broker.sqlite3"),
        risk_profile=RiskProfile(
            total_capital=initial_cash,
            max_total_open_risk_pct=5,
            max_daily_loss_pct=3,
        ),
        initial_cash=initial_cash,
        clock=lambda: datetime(2024, 1, 2, 10, 0),
    )


def _env(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(
        {
            "TRADE_COMMANDER_DATABASE_URL": f"sqlite:///{tmp_path / 'broker_cli.sqlite3'}",
            "TRADE_COMMANDER_PAPER_BROKER_INITIAL_CASH": "100000",
        },
    )
    return env


def _decision(as_of: datetime) -> TradeDecision:
    return TradeDecision(
        symbol="RELIANCE",
        as_of_date=as_of,
        decision=DecisionAction.LONG,
        conviction=Conviction.STRONG,
        score=80,
        direction=SetupDirection.LONG,
        primary_strategy="BreakoutLongStrategy",
        entry_trigger=100,
        entry_zone_low=99,
        entry_zone_high=101,
        stop_loss=95,
        target_1=110,
        target_2=120,
        target_3=None,
        risk_reward_to_t1=2,
        risk_reward_to_t2=4,
        invalidation=95,
        position_risk_multiplier=1,
        reasons=["fixture"],
        warnings=[],
        supporting_setups=["BreakoutLongStrategy"],
        conflicting_setups=[],
        regime=MarketRegime.BULLISH,
        relative_strength_score=70,
        created_at=as_of,
    )
