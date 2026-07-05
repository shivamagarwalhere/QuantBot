"""Provider fetch orchestration."""

from __future__ import annotations

import os
from collections.abc import Mapping

from trade_commander.data.providers import DateLike
from trade_commander.data.registry import DEFAULT_PROVIDER_REGISTRY, ProviderRegistry
from trade_commander.data.validation import validate_and_normalize_candles
from trade_commander.domain import Candle, CandleInterval


def fetch_candles_from_provider(
    provider_name: str,
    symbol: str,
    start_date: DateLike | None,
    end_date: DateLike | None,
    interval: CandleInterval,
    registry: ProviderRegistry = DEFAULT_PROVIDER_REGISTRY,
    env: Mapping[str, str] | None = None,
) -> list[Candle]:
    """Fetch, validate, de-duplicate, and sort provider candles."""

    source = os.environ if env is None else env
    provider = registry.create(provider_name, interval=interval, env=source)
    candles = provider.get_candles(
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
        interval=interval,
    )
    return validate_and_normalize_candles(
        candles=candles,
        symbol=symbol,
        interval=interval,
        context=f"provider {provider_name} {symbol.upper()}",
    )
