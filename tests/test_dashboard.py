from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from starlette.testclient import TestClient

from trade_commander.backtesting import BacktestExitReason, BacktestTrade
from trade_commander.config import AppConfig, load_config
from trade_commander.dashboard import create_dashboard_app
from trade_commander.domain import (
    Candle,
    CandleInterval,
    Conviction,
    DataSource,
    DecisionAction,
    MarketRegime,
    SetupDirection,
    TradeDecision,
)
from trade_commander.storage import SQLiteStorage


def test_dashboard_loads_with_empty_db(tmp_path: Path) -> None:
    client = TestClient(create_dashboard_app(_config(tmp_path)))

    for path in ["/", "/decisions", "/paper", "/backtests", "/risk"]:
        response = client.get(path)

        assert response.status_code == 200
        assert "Trade Commander" in response.text


def test_dashboard_loads_with_sample_db(tmp_path: Path) -> None:
    config = _config(tmp_path)
    storage = SQLiteStorage(config.database_url)
    storage.initialize()
    storage.upsert_candles(_candles("RELIANCE", count=70))
    decision_id = storage.save_decisions([_decision()])[0]
    storage.open_paper_trade(
        decision_id=decision_id,
        entry_price=105,
        quantity=10,
        entry_date=datetime(2024, 3, 15),
    )
    storage.save_backtest_trades([_backtest_trade()])
    client = TestClient(create_dashboard_app(config))

    decisions = client.get("/decisions")
    asset = client.get("/assets/RELIANCE")
    paper = client.get("/paper")
    backtests = client.get("/backtests")

    assert decisions.status_code == 200
    assert "RELIANCE" in decisions.text
    assert "LONG" in decisions.text
    assert asset.status_code == 200
    assert "Latest Indicators" in asset.text
    assert "EMA20" in asset.text
    assert paper.status_code == 200
    assert "Open Trades" in paper.text
    assert backtests.status_code == 200
    assert "run-1" in backtests.text


def test_risk_calculator_route(tmp_path: Path) -> None:
    client = TestClient(create_dashboard_app(_config(tmp_path)))

    response = client.get(
        "/risk",
        params={
            "capital": "100000",
            "risk_pct": "1",
            "entry": "2500",
            "stop": "2450",
            "target_1": "2600",
        },
    )

    assert response.status_code == 200
    assert "Quantity" in response.text
    assert "20" in response.text
    assert "Actual risk" in response.text


def test_dashboard_basic_auth_when_configured(tmp_path: Path) -> None:
    config = _config(
        tmp_path,
        {
            "TRADE_COMMANDER_DASHBOARD_AUTH_USERNAME": "me",
            "TRADE_COMMANDER_DASHBOARD_AUTH_PASSWORD": "secret",
        },
    )
    client = TestClient(create_dashboard_app(config))

    rejected = client.get("/")
    accepted = client.get("/", auth=("me", "secret"))

    assert rejected.status_code == 401
    assert accepted.status_code == 200


def _config(tmp_path: Path, extra: dict[str, str] | None = None) -> AppConfig:
    env = {
        "TRADE_COMMANDER_DATABASE_URL": f"sqlite:///{tmp_path / 'dashboard.sqlite3'}",
        "TRADE_COMMANDER_BACKTEST_REPORT_DIR": str(tmp_path / "backtests"),
        "TRADE_COMMANDER_DAILY_REPORT_DIR": str(tmp_path / "daily"),
    }
    if extra:
        env.update(extra)
    return load_config(env)


def _candles(symbol: str, count: int) -> list[Candle]:
    start = datetime(2024, 1, 1)
    candles = []
    for index in range(count):
        close = 100 + index
        candles.append(
            Candle(
                asset_symbol=symbol,
                timestamp=start + timedelta(days=index),
                interval=CandleInterval.ONE_DAY,
                open=Decimal(str(close - 1)),
                high=Decimal(str(close + 2)),
                low=Decimal(str(close - 2)),
                close=Decimal(str(close)),
                volume=1000 + index,
                source=DataSource.CSV,
            ),
        )
    return candles


def _decision() -> TradeDecision:
    return TradeDecision(
        symbol="RELIANCE",
        as_of_date=datetime(2024, 3, 15),
        decision=DecisionAction.LONG,
        conviction=Conviction.STRONG,
        score=82,
        direction=SetupDirection.LONG,
        primary_strategy="BreakoutLongStrategy",
        entry_trigger=105,
        entry_zone_low=104,
        entry_zone_high=106,
        stop_loss=99,
        target_1=116,
        target_2=123,
        target_3=None,
        risk_reward_to_t1=1.8,
        risk_reward_to_t2=3.0,
        invalidation=99,
        position_risk_multiplier=1.0,
        reasons=["Breakout with volume", "Market regime acceptable"],
        warnings=["RSI warm"],
        supporting_setups=["BreakoutLongStrategy"],
        conflicting_setups=[],
        regime=MarketRegime.BULLISH,
        relative_strength_score=70,
        created_at=datetime(2024, 3, 15, 16, 0),
    )


def _backtest_trade() -> BacktestTrade:
    return BacktestTrade(
        run_id="run-1",
        symbol="RELIANCE",
        strategy="BreakoutLongStrategy",
        direction=SetupDirection.LONG,
        signal_date=datetime(2024, 1, 10),
        entry_date=datetime(2024, 1, 11),
        exit_date=datetime(2024, 1, 15),
        entry=100,
        exit=112,
        stop=95,
        target=112,
        quantity=10,
        pnl=120,
        pnl_pct=12,
        r_multiple=2.4,
        exit_reason=BacktestExitReason.TARGET_1,
        holding_bars=4,
        transaction_cost=0,
    )
