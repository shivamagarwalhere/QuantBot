"""Data ingestion and local data access package."""

from trade_commander.data.csv_provider import CsvDataError, CsvDataProvider
from trade_commander.data.fetch import fetch_candles_from_provider
from trade_commander.data.providers import DataProvider
from trade_commander.data.registry import (
    DEFAULT_PROVIDER_REGISTRY,
    DataProviderError,
    ProviderRegistration,
    ProviderRegistry,
    ProviderUnavailableError,
)
from trade_commander.data.validation import CandleValidationError

__all__ = [
    "DEFAULT_PROVIDER_REGISTRY",
    "CandleValidationError",
    "CsvDataError",
    "CsvDataProvider",
    "DataProvider",
    "DataProviderError",
    "ProviderRegistration",
    "ProviderRegistry",
    "ProviderUnavailableError",
    "fetch_candles_from_provider",
]
