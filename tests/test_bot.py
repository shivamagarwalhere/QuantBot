from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from trade_commander.bot import (
    TelegramMessage,
    build_daily_alert_text,
    handle_message,
    parse_update,
)
from trade_commander.bot.formatting import format_decision_message
from trade_commander.domain import (
    Conviction,
    DecisionAction,
    MarketRegime,
    PositionSizeResult,
    SetupDirection,
    TradeDecision,
)
from trade_commander.tracking import PerformanceSummary


@dataclass(slots=True)
class FakeServices:
    risk_pct: float | None = 1.0
    scanned_symbols: list[str] = field(default_factory=list)

    def scan(self, symbols: list[str]) -> list[TradeDecision]:
        self.scanned_symbols = symbols
        return [
            _decision(symbol=symbol, decision=DecisionAction.LONG, score=80)
            for symbol in symbols
        ]

    def decide(self, symbol: str) -> TradeDecision:
        return _decision(symbol=symbol, decision=DecisionAction.LONG, score=82)

    def risk(
        self,
        capital: float,
        risk_pct: float,
        entry: float,
        stop: float,
    ) -> PositionSizeResult:
        assert capital == 100000
        assert risk_pct == 1
        assert entry == 2500
        assert stop == 2450
        return PositionSizeResult(
            accepted=True,
            symbol="MANUAL",
            side=SetupDirection.LONG,
            quantity=20,
            entry=entry,
            stop=stop,
            risk_per_share=50,
            max_risk_amount=1000,
            adjusted_risk_amount=1000,
            capital_required=50000,
            estimated_slippage=0,
            estimated_brokerage=0,
            total_estimated_cost=50000,
            actual_risk_amount=1000,
            risk_reward_to_t1=None,
            risk_reward_to_t2=None,
            risk_reward_to_t3=None,
            risk_multiplier=1,
            violations=[],
            warnings=[],
        )

    def paper_trades(self) -> list[object]:
        return []

    def performance(self) -> PerformanceSummary:
        return PerformanceSummary(
            by_strategy=[],
            best_symbols=[],
            worst_symbols=[],
            by_score_bucket=[],
        )

    def regime(self) -> object:
        return type(
            "Regime",
            (),
            {
                "regime": MarketRegime.BULLISH,
                "benchmark_symbol": "NIFTY",
                "close": 22000,
                "adx14": 25,
                "atr_pct": 0.02,
                "message": "bullish fixture",
            },
        )()


def test_parse_update_normalizes_telegram_message() -> None:
    update = {
        "message": {
            "text": "/scan RELIANCE",
            "chat": {"id": 99},
            "from": {"id": 42},
        },
    }

    message = parse_update(update)

    assert message == TelegramMessage(user_id=42, chat_id=99, text="/scan RELIANCE")


def test_unauthorized_user_is_rejected() -> None:
    response = handle_message(
        message=TelegramMessage(user_id=7, chat_id=99, text="/help"),
        allowed_user_ids=frozenset({42}),
        services=FakeServices(),
        watchlist=["RELIANCE"],
    )

    assert response is not None
    assert response.text == "Unauthorized."


def test_scan_command_calls_service_layer() -> None:
    services = FakeServices()

    response = handle_message(
        message=TelegramMessage(user_id=42, chat_id=99, text="/scan RELIANCE,TCS"),
        allowed_user_ids=frozenset({42}),
        services=services,
        watchlist=[],
    )

    assert services.scanned_symbols == ["RELIANCE", "TCS"]
    assert response is not None
    assert "RELIANCE" in response.text
    assert "TCS" in response.text


def test_risk_command_parses_key_value_arguments() -> None:
    response = handle_message(
        message=TelegramMessage(
            user_id=42,
            chat_id=99,
            text="/risk capital=100000 risk=1 entry=2500 stop=2450",
        ),
        allowed_user_ids=frozenset({42}),
        services=FakeServices(),
        watchlist=[],
    )

    assert response is not None
    assert "Qty: 20" in response.text


def test_decision_message_format_is_concise() -> None:
    text = format_decision_message(
        _decision(symbol="RELIANCE", decision=DecisionAction.LONG, score=82),
        risk_pct=1,
    )

    assert "RELIANCE \u2014 LONG" in text
    assert "Conviction: Strong" in text
    assert "Entry: Above 2920" in text
    assert "Qty at 1% risk: 18" in text
    assert "Why:" in text
    assert "Warning:" in text


def test_daily_alert_splits_longs_and_avoids() -> None:
    class AlertServices(FakeServices):
        def scan(self, symbols: list[str]) -> list[TradeDecision]:
            return [
                _decision("RELIANCE", DecisionAction.STRONG_LONG, 90),
                _decision("TCS", DecisionAction.AVOID, 35),
            ]

    text = build_daily_alert_text(AlertServices(), ["RELIANCE", "TCS"])

    assert "Top LONG / STRONG_LONG:" in text
    assert "RELIANCE" in text
    assert "Top AVOID / SHORT_CANDIDATE:" in text
    assert "TCS" in text


def _decision(symbol: str, decision: DecisionAction, score: float) -> TradeDecision:
    return TradeDecision(
        symbol=symbol,
        as_of_date=datetime(2024, 1, 1),
        decision=decision,
        conviction=Conviction.STRONG,
        score=score,
        direction=SetupDirection.LONG,
        primary_strategy="BreakoutLongStrategy",
        entry_trigger=2920,
        entry_zone_low=2910,
        entry_zone_high=2920,
        stop_loss=2865,
        target_1=3005,
        target_2=3070,
        target_3=None,
        risk_reward_to_t1=1.5,
        risk_reward_to_t2=2.8,
        invalidation=2865,
        position_risk_multiplier=1,
        reasons=["Above EMA50/EMA200", "Breakout with volume"],
        warnings=["RSI near overbought"],
        supporting_setups=["BreakoutLongStrategy"],
        conflicting_setups=[],
        regime=MarketRegime.BULLISH,
        relative_strength_score=80,
        created_at=datetime(2024, 1, 1),
        position_size=PositionSizeResult(
            accepted=True,
            symbol=symbol,
            side=SetupDirection.LONG,
            quantity=18,
            entry=2920,
            stop=2865,
            risk_per_share=55,
            max_risk_amount=1000,
            adjusted_risk_amount=1000,
            capital_required=52560,
            estimated_slippage=0,
            estimated_brokerage=0,
            total_estimated_cost=52560,
            actual_risk_amount=990,
            risk_reward_to_t1=1.5,
            risk_reward_to_t2=2.8,
            risk_reward_to_t3=None,
            risk_multiplier=1,
            violations=[],
            warnings=[],
        ),
    )
