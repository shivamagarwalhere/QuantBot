"""Backtest strategy selection helpers."""

from __future__ import annotations

from trade_commander.strategies import (
    BreakdownShortOrAvoidConfig,
    BreakdownShortOrAvoidStrategy,
    BreakoutLongStrategy,
    PullbackLongStrategy,
    ReversalLongStrategy,
    Strategy,
    TrendContinuationLongStrategy,
    default_strategies,
)

BACKTEST_STRATEGY_KEYS = ("all", "trend", "breakout", "pullback", "reversal", "breakdown")


def backtest_strategy_choices() -> tuple[str, ...]:
    """Return valid CLI strategy keys."""

    return BACKTEST_STRATEGY_KEYS


def build_backtest_strategies(
    strategy_key: str,
    shorting_enabled: bool = False,
) -> list[Strategy]:
    """Build the detector suite for a backtest strategy key."""

    normalized_key = strategy_key.lower()
    if normalized_key == "all":
        return default_strategies(shorting_enabled=shorting_enabled)
    if normalized_key == "trend":
        return [TrendContinuationLongStrategy()]
    if normalized_key == "breakout":
        return [BreakoutLongStrategy()]
    if normalized_key == "pullback":
        return [PullbackLongStrategy()]
    if normalized_key == "reversal":
        return [ReversalLongStrategy()]
    if normalized_key == "breakdown":
        return [
            BreakdownShortOrAvoidStrategy(
                BreakdownShortOrAvoidConfig(shorting_enabled=shorting_enabled),
            ),
        ]

    raise ValueError(f"Unknown backtest strategy: {strategy_key}")
