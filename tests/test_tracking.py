from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

from trade_commander.domain import (
    Candle,
    CandleInterval,
    Conviction,
    DecisionAction,
    MarketRegime,
    SetupDirection,
    TradeDecision,
)
from trade_commander.storage import SQLiteStorage
from trade_commander.tracking import (
    PaperTradeStatus,
    build_performance_summary,
    close_paper_trade,
    update_open_paper_trade,
    update_signal_outcomes,
)


def test_save_decisions_persists_snapshot(tmp_path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "tracking.sqlite3")
    storage.initialize()

    ids = storage.save_decisions([_decision()])
    saved = storage.get_decision(ids[0])

    assert ids == [1]
    assert saved is not None
    assert saved.symbol == "RELIANCE"
    assert saved.decision == "LONG"
    assert saved.score == 82
    assert saved.entry_trigger == 101
    assert '"primary_strategy": "BreakoutLongStrategy"' in saved.raw_json


def test_update_signal_outcomes_uses_deterministic_future_candles(tmp_path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "outcomes.sqlite3")
    storage.initialize()
    storage.upsert_candles(_outcome_candles())
    decision_id = storage.save_decisions([_decision()])[0]

    result = update_signal_outcomes(storage)
    outcome = storage.get_signal_outcome(decision_id)

    assert len(result.updated) == 1
    assert result.skipped == []
    assert outcome is not None
    assert outcome.outcome_1d == 2
    assert outcome.outcome_5d == 10
    assert outcome.outcome_10d == 15
    assert outcome.max_favorable_excursion == 19.802
    assert outcome.max_adverse_excursion == -2.9703
    assert outcome.target_1_hit is True
    assert outcome.target_2_hit is True
    assert outcome.stop_hit is False
    assert outcome.invalidated is False


def test_open_and_close_paper_trade_calculates_pnl_and_r(tmp_path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "paper-close.sqlite3")
    storage.initialize()
    decision_id = storage.save_decisions([_decision()])[0]
    opened = storage.open_paper_trade(
        decision_id=decision_id,
        entry_price=101,
        quantity=10,
        entry_date=datetime(2024, 1, 2),
        notes="paper entry",
    )
    decision = storage.get_decision(decision_id)
    assert decision is not None

    closed = close_paper_trade(
        trade=opened,
        decision=decision,
        exit_price=111,
        exit_date=datetime(2024, 1, 6),
        reason="manual",
        notes="manual exit",
    )
    saved = storage.save_paper_trade(closed)

    assert opened.status is PaperTradeStatus.OPEN
    assert saved.status is PaperTradeStatus.CLOSED
    assert saved.realized_pnl == 100
    assert saved.realized_r == 1.6667
    assert saved.notes == "paper entry\nmanual exit"


def test_paper_update_closes_trade_when_target_hits(tmp_path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "paper-update.sqlite3")
    storage.initialize()
    storage.upsert_candles(
        [
            _candle(0, 100, 103, 99, 100),
            _candle(1, 102, 111, 100, 110),
        ],
    )
    decision_id = storage.save_decisions([_decision()])[0]
    opened = storage.open_paper_trade(
        decision_id=decision_id,
        entry_price=101,
        quantity=10,
        entry_date=datetime(2024, 1, 1),
    )
    decision = storage.get_decision(decision_id)
    assert decision is not None

    closed = update_open_paper_trade(
        trade=opened,
        decision=decision,
        candles=storage.list_candles("RELIANCE", CandleInterval.ONE_DAY),
    )

    assert closed is not None
    assert closed.exit_reason == "target_1"
    assert closed.exit_price == 110
    assert closed.realized_pnl == 90
    assert closed.realized_r == 1.5


def test_performance_summary_groups_strategy_symbol_and_score_bucket(tmp_path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "performance.sqlite3")
    storage.initialize()
    storage.upsert_candles(_outcome_candles())
    decision_id = storage.save_decisions([_decision()])[0]
    update_signal_outcomes(storage)
    opened = storage.open_paper_trade(
        decision_id=decision_id,
        entry_price=101,
        quantity=10,
        entry_date=datetime(2024, 1, 2),
    )
    decision = storage.get_decision(decision_id)
    assert decision is not None
    storage.save_paper_trade(
        close_paper_trade(
            trade=opened,
            decision=decision,
            exit_price=111,
            exit_date=datetime(2024, 1, 6),
            reason="manual",
        ),
    )

    summary = build_performance_summary(
        decision_outcomes=storage.list_decision_outcomes(),
        paper_trades=storage.list_paper_trades(),
    )

    assert summary.by_strategy[0].strategy == "BreakoutLongStrategy"
    assert summary.by_strategy[0].signals == 1
    assert summary.by_strategy[0].win_rate_10d == 100
    assert summary.by_strategy[0].average_realized_r == 1.6667
    assert summary.by_strategy[0].paper_trades == 1
    assert summary.best_symbols[0].symbol == "RELIANCE"
    assert summary.by_score_bucket[1].bucket == "70-84"
    assert summary.by_score_bucket[1].signals == 1


def _decision() -> TradeDecision:
    return TradeDecision(
        symbol="RELIANCE",
        as_of_date=datetime(2024, 1, 1),
        decision=DecisionAction.LONG,
        conviction=Conviction.STRONG,
        score=82,
        direction=SetupDirection.LONG,
        primary_strategy="BreakoutLongStrategy",
        entry_trigger=101,
        entry_zone_low=100,
        entry_zone_high=101,
        stop_loss=95,
        target_1=110,
        target_2=120,
        target_3=None,
        risk_reward_to_t1=1.5,
        risk_reward_to_t2=3.0,
        invalidation=95,
        position_risk_multiplier=1,
        reasons=["fixture"],
        warnings=[],
        supporting_setups=["BreakoutLongStrategy"],
        conflicting_setups=[],
        regime=MarketRegime.BULLISH,
        relative_strength_score=80,
        created_at=datetime(2024, 1, 1),
    )


def _outcome_candles() -> list[Candle]:
    values = [
        (100, 103, 99, 100),
        (101, 103, 99, 102),
        (102, 104, 100, 103),
        (103, 106, 101, 104),
        (104, 109, 100, 108),
        (108, 111, 98, 110),
        (110, 112, 102, 111),
        (111, 115, 105, 112),
        (112, 118, 106, 113),
        (113, 119, 107, 114),
        (114, 121, 108, 115),
    ]
    return [
        _candle(index, open_, high, low, close)
        for index, (open_, high, low, close) in enumerate(values)
    ]


def _candle(
    day_offset: int,
    open_: float,
    high: float,
    low: float,
    close: float,
) -> Candle:
    return Candle(
        asset_symbol="RELIANCE",
        timestamp=datetime(2024, 1, 1) + timedelta(days=day_offset),
        interval=CandleInterval.ONE_DAY,
        open=Decimal(str(open_)),
        high=Decimal(str(high)),
        low=Decimal(str(low)),
        close=Decimal(str(close)),
        volume=1000,
    )
