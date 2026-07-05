"""Strategy interface."""

from __future__ import annotations

from typing import Protocol

import pandas as pd

from trade_commander.domain import SetupCandidate
from trade_commander.regime import RegimeResult


class Strategy(Protocol):
    """Protocol for deterministic setup detectors."""

    name: str

    def detect(
        self,
        symbol: str,
        candles_with_indicators: pd.DataFrame,
        regime_context: RegimeResult | None,
    ) -> list[SetupCandidate]:
        """Return setup candidates detected on the latest available candle."""
