"""Shared candle validation for local and optional providers."""

from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

from trade_commander.domain import Candle, CandleInterval


class CandleValidationError(ValueError):
    """Raised when provider candles fail OHLCV validation."""


def validate_candle(candle: Candle, context: str = "candle") -> None:
    """Validate one OHLCV candle using the CSV ingestion rules."""

    if candle.high < candle.low:
        raise CandleValidationError(f"{context}: high must be greater than or equal to low")
    if candle.close <= Decimal("0"):
        raise CandleValidationError(f"{context}: close must be greater than 0")
    if candle.volume < 0:
        raise CandleValidationError(f"{context}: volume must be greater than or equal to 0")


def validate_and_normalize_candles(
    candles: Sequence[Candle],
    symbol: str,
    interval: CandleInterval,
    context: str,
) -> list[Candle]:
    """Validate, de-duplicate, and sort fetched candles."""

    normalized_symbol = symbol.upper()
    candles_by_key: dict[tuple[str, CandleInterval, object], Candle] = {}
    for index, candle in enumerate(candles, start=1):
        row_context = f"{context} row {index}"
        if candle.asset_symbol.upper() != normalized_symbol:
            actual_symbol = candle.asset_symbol
            raise CandleValidationError(
                f"{row_context}: symbol {actual_symbol!r} does not match "
                f"{normalized_symbol!r}",
            )
        if candle.interval != interval:
            raise CandleValidationError(
                f"{row_context}: interval {candle.interval.value!r} does not match "
                f"{interval.value!r}",
            )
        validate_candle(candle, row_context)
        key = (candle.asset_symbol.upper(), candle.interval, candle.timestamp)
        candles_by_key.setdefault(key, candle)

    return sorted(candles_by_key.values(), key=lambda candle: candle.timestamp)
