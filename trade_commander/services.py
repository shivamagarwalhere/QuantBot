"""Shared deterministic application services for CLI and bot interfaces."""

from __future__ import annotations

import math
from numbers import Real

from trade_commander.config import AppConfig
from trade_commander.domain import (
    CandleInterval,
    PositionSizeResult,
    RiskProfile,
    SetupDirection,
    TradeDecision,
)
from trade_commander.regime import (
    RegimeConfig,
    RegimeResult,
    compute_relative_strength_from_storage,
    detect_market_regime_from_storage,
)
from trade_commander.risk import size_position, size_trade_decision
from trade_commander.scoring import ScoringConfig, build_trade_decision_from_storage
from trade_commander.storage import SQLiteStorage
from trade_commander.strategies import compute_strategy_frame_from_storage
from trade_commander.tracking import (
    PaperTradeStatus,
    PerformanceSummary,
    build_performance_summary,
    update_open_paper_trade,
)


def build_risk_profile(
    config: AppConfig,
    capital: float | None = None,
    risk_pct: float | None = None,
    max_risk_amount: float | None = None,
) -> RiskProfile | None:
    """Build a risk profile from explicit values or configured defaults."""

    total_capital = capital or config.risk_total_capital
    if total_capital is None:
        return None

    return RiskProfile(
        total_capital=total_capital,
        risk_per_trade_pct=risk_pct or config.risk_per_trade_pct,
        max_risk_per_trade_amount=max_risk_amount or config.max_risk_per_trade_amount,
        max_positions=config.max_positions,
        max_sector_exposure_pct=config.max_sector_exposure_pct,
        max_total_open_risk_pct=config.max_total_open_risk_pct,
        max_daily_loss_pct=config.max_daily_loss_pct,
        allow_fractional_quantity=config.allow_fractional_quantity,
        brokerage_per_order=config.brokerage_per_order,
        slippage_pct=config.slippage_pct,
    )


def build_decision(
    storage: SQLiteStorage,
    config: AppConfig,
    symbol: str,
    benchmark_symbol: str | None = None,
    interval: CandleInterval = CandleInterval.ONE_DAY,
    risk_profile: RiskProfile | None = None,
) -> TradeDecision:
    """Build one final deterministic trade decision."""

    decision = build_trade_decision_from_storage(
        storage=storage,
        symbol=symbol,
        benchmark_symbol=(benchmark_symbol or config.benchmark_symbol).upper(),
        interval=interval,
        config=ScoringConfig(
            min_risk_reward_to_t1=config.min_risk_reward_to_t1,
            max_atr_pct=config.scoring_max_atr_pct,
            shorting_enabled=config.shorting_enabled,
        ),
        regime_config=RegimeConfig(atr_pct_threshold=config.regime_atr_pct_threshold),
    )
    if risk_profile is None:
        return decision

    return size_trade_decision(
        decision=decision,
        risk_profile=risk_profile,
        atr_pct=latest_atr_pct(storage, symbol, interval),
    )


def scan_decisions(
    storage: SQLiteStorage,
    config: AppConfig,
    symbols: list[str],
    benchmark_symbol: str | None = None,
    interval: CandleInterval = CandleInterval.ONE_DAY,
    risk_profile: RiskProfile | None = None,
) -> list[TradeDecision]:
    """Build and rank final decisions for many symbols."""

    decisions = [
        build_decision(
            storage=storage,
            config=config,
            symbol=symbol,
            benchmark_symbol=benchmark_symbol,
            interval=interval,
            risk_profile=risk_profile,
        )
        for symbol in symbols
    ]
    return sorted(decisions, key=lambda decision: decision.score, reverse=True)


def size_manual_risk(
    capital: float,
    risk_pct: float,
    entry: float,
    stop: float,
    side: SetupDirection = SetupDirection.LONG,
    target_1: float | None = None,
    target_2: float | None = None,
    target_3: float | None = None,
    allow_fractional_quantity: bool = False,
) -> PositionSizeResult:
    """Calculate risk-aware size for a manual entry and stop."""

    return size_position(
        symbol="MANUAL",
        side=side,
        entry=entry,
        stop=stop,
        risk_profile=RiskProfile(
            total_capital=capital,
            risk_per_trade_pct=risk_pct,
            allow_fractional_quantity=allow_fractional_quantity,
        ),
        target_1=target_1,
        target_2=target_2,
        target_3=target_3,
    )


def market_regime(
    storage: SQLiteStorage,
    config: AppConfig,
    benchmark_symbol: str | None = None,
    interval: CandleInterval = CandleInterval.ONE_DAY,
) -> RegimeResult:
    """Return deterministic benchmark market regime."""

    return detect_market_regime_from_storage(
        storage=storage,
        benchmark_symbol=(benchmark_symbol or config.benchmark_symbol).upper(),
        interval=interval,
        config=RegimeConfig(atr_pct_threshold=config.regime_atr_pct_threshold),
    )


def relative_strength_message(
    storage: SQLiteStorage,
    config: AppConfig,
    symbol: str,
    benchmark_symbol: str | None = None,
    interval: CandleInterval = CandleInterval.ONE_DAY,
) -> str:
    """Return a compact relative-strength message for a symbol."""

    result = compute_relative_strength_from_storage(
        storage=storage,
        symbol=symbol,
        benchmark_symbol=(benchmark_symbol or config.benchmark_symbol).upper(),
        interval=interval,
    )
    if result.score is None:
        return result.message
    return f"{result.symbol}: relative strength {result.score:.0f}/100"


def performance_summary(storage: SQLiteStorage) -> PerformanceSummary:
    """Build persisted signal and paper-trading performance summary."""

    return build_performance_summary(
        decision_outcomes=storage.list_decision_outcomes(),
        paper_trades=storage.list_paper_trades(),
    )


def update_open_paper_trades(
    storage: SQLiteStorage,
    interval: CandleInterval = CandleInterval.ONE_DAY,
) -> int:
    """Update open paper trades from local candles."""

    updated = 0
    for trade in storage.list_paper_trades(status=PaperTradeStatus.OPEN):
        decision = storage.get_decision(trade.decision_id)
        if decision is None:
            continue
        candles = storage.list_candles(trade.symbol, interval=interval)
        closed = update_open_paper_trade(trade=trade, decision=decision, candles=candles)
        if closed is not None:
            storage.save_paper_trade(closed)
            updated += 1
    return updated


def latest_atr_pct(
    storage: SQLiteStorage,
    symbol: str,
    interval: CandleInterval,
) -> float | None:
    """Return the latest ATR percentage for risk sizing."""

    frame = compute_strategy_frame_from_storage(storage=storage, symbol=symbol, interval=interval)
    if frame.empty or "atr_pct_14" not in frame.columns:
        return None
    value = frame.iloc[-1]["atr_pct_14"]
    if isinstance(value, Real):
        number = float(value)
        if math.isnan(number):
            return None
        return number
    return None
