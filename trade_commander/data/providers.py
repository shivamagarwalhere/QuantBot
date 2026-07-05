"""Data provider interfaces."""

from __future__ import annotations

from datetime import date, datetime
from typing import Protocol

from trade_commander.domain import Candle, CandleInterval

DateLike = date | datetime


class DataProvider(Protocol):
    """Interface for candle data providers."""

    def get_candles(
        self,
        symbol: str,
        start_date: DateLike | None,
        end_date: DateLike | None,
        interval: CandleInterval,
    ) -> list[Candle]:
        """Return candles for a symbol and interval inside an inclusive date range."""
