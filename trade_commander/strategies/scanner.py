"""Strategy scanner orchestration."""

from __future__ import annotations

from collections.abc import Sequence

import pandas as pd

from trade_commander.domain import SetupCandidate
from trade_commander.regime import RegimeResult
from trade_commander.strategies.base import Strategy
from trade_commander.strategies.detectors import (
    BreakdownShortOrAvoidConfig,
    BreakdownShortOrAvoidStrategy,
    BreakoutLongStrategy,
    PullbackLongStrategy,
    ReversalLongStrategy,
    TrendContinuationLongStrategy,
)


def default_strategies(shorting_enabled: bool = False) -> list[Strategy]:
    """Return the default ordered strategy detector suite."""

    return [
        TrendContinuationLongStrategy(),
        BreakoutLongStrategy(),
        PullbackLongStrategy(),
        ReversalLongStrategy(),
        BreakdownShortOrAvoidStrategy(
            BreakdownShortOrAvoidConfig(shorting_enabled=shorting_enabled),
        ),
    ]


def scan_strategies(
    symbol: str,
    candles_with_indicators: pd.DataFrame,
    regime_context: RegimeResult | None,
    strategies: Sequence[Strategy] | None = None,
) -> list[SetupCandidate]:
    """Run strategy detectors and return all setup candidates."""

    detector_suite = list(strategies) if strategies is not None else default_strategies()
    candidates: list[SetupCandidate] = []
    for strategy in detector_suite:
        candidates.extend(strategy.detect(symbol, candles_with_indicators, regime_context))
    return candidates
