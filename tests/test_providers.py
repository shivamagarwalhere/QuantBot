from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from trade_commander.data import (
    DEFAULT_PROVIDER_REGISTRY,
    CandleValidationError,
    ProviderRegistration,
    ProviderRegistry,
    ProviderUnavailableError,
    fetch_candles_from_provider,
)
from trade_commander.data.providers import DateLike
from trade_commander.domain import Candle, CandleInterval, DataSource

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_default_provider_registry_lists_csv_and_optional_provider() -> None:
    providers = {
        registration.name: registration for registration in DEFAULT_PROVIDER_REGISTRY.list()
    }

    assert "csv" in providers
    assert providers["csv"].provider_class.__name__ == "CsvDataProvider"
    assert providers["csv"].available(env={}) is True
    assert providers["csv"].supported_intervals == tuple(CandleInterval)
    assert "yfinance" in providers
    assert providers["yfinance"].dependency_imports == ("yfinance",)


def test_missing_optional_dependency_returns_clear_error() -> None:
    registry = ProviderRegistry()
    registry.register(
        ProviderRegistration(
            name="missing",
            provider_class=MockProvider,
            required_env_vars=(),
            supported_intervals=(CandleInterval.ONE_DAY,),
            supported_markets=("TEST",),
            description="Missing dependency fixture.",
            dependency_imports=("definitely_missing_trade_commander_dependency",),
            factory=lambda env: MockProvider(),
        ),
    )

    with pytest.raises(ProviderUnavailableError, match="requires optional dependency"):
        registry.create("missing", interval=CandleInterval.ONE_DAY, env={})


def test_mock_provider_fetch_validates_sorts_and_dedupes() -> None:
    registry = ProviderRegistry()
    registry.register(
        ProviderRegistration(
            name="mock",
            provider_class=MockProvider,
            required_env_vars=(),
            supported_intervals=(CandleInterval.ONE_DAY,),
            supported_markets=("TEST",),
            description="Mock provider.",
            factory=lambda env: MockProvider(
                candles=[
                    _candle("RELIANCE", datetime(2024, 1, 2), close="102"),
                    _candle("RELIANCE", datetime(2024, 1, 1), close="101"),
                    _candle("RELIANCE", datetime(2024, 1, 1), close="101"),
                ],
            ),
        ),
    )

    candles = fetch_candles_from_provider(
        provider_name="mock",
        symbol="RELIANCE",
        start_date=datetime(2024, 1, 1),
        end_date=datetime(2024, 1, 3),
        interval=CandleInterval.ONE_DAY,
        registry=registry,
        env={},
    )

    assert [candle.timestamp for candle in candles] == [
        datetime(2024, 1, 1),
        datetime(2024, 1, 2),
    ]


def test_provider_fetch_rejects_invalid_candles() -> None:
    registry = ProviderRegistry()
    registry.register(
        ProviderRegistration(
            name="bad",
            provider_class=MockProvider,
            required_env_vars=(),
            supported_intervals=(CandleInterval.ONE_DAY,),
            supported_markets=("TEST",),
            description="Bad provider.",
            factory=lambda env: MockProvider(
                candles=[
                    _candle(
                        "RELIANCE",
                        datetime(2024, 1, 1),
                        high="99",
                        low="100",
                    ),
                ],
            ),
        ),
    )

    with pytest.raises(CandleValidationError, match="high must be greater"):
        fetch_candles_from_provider(
            provider_name="bad",
            symbol="RELIANCE",
            start_date=None,
            end_date=None,
            interval=CandleInterval.ONE_DAY,
            registry=registry,
            env={},
        )


def test_cli_provider_list_runs() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "trade_commander", "providers", "list"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "csv" in result.stdout
    assert "yfinance" in result.stdout


@dataclass(frozen=True, slots=True)
class MockProvider:
    candles: list[Candle] | None = None

    def get_candles(
        self,
        symbol: str,
        start_date: DateLike | None,
        end_date: DateLike | None,
        interval: CandleInterval,
    ) -> list[Candle]:
        del symbol, start_date, end_date, interval
        return list(self.candles or [])


def _candle(
    symbol: str,
    timestamp: datetime,
    high: str = "110",
    low: str = "90",
    close: str = "100",
) -> Candle:
    return Candle(
        asset_symbol=symbol,
        timestamp=timestamp,
        interval=CandleInterval.ONE_DAY,
        open=Decimal("100"),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=1000,
        source=DataSource.UNKNOWN,
    )
