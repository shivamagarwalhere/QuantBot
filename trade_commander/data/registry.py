"""Provider registry for optional external data adapters."""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from trade_commander.data.csv_provider import CsvDataProvider
from trade_commander.data.providers import DataProvider
from trade_commander.domain import CandleInterval


class DataProviderError(ValueError):
    """Base error for provider registry and fetch failures."""


class ProviderUnavailableError(DataProviderError):
    """Raised when a provider cannot be used in the current environment."""


ProviderFactory = Callable[[Mapping[str, str]], DataProvider]


@dataclass(frozen=True, slots=True)
class ProviderRegistration:
    """Metadata and factory for one data provider."""

    name: str
    provider_class: type[Any]
    required_env_vars: tuple[str, ...]
    supported_intervals: tuple[CandleInterval, ...]
    supported_markets: tuple[str, ...]
    description: str
    dependency_imports: tuple[str, ...] = ()
    factory: ProviderFactory | None = None
    price_adjustment: str = "unknown"
    notes: str = ""

    def missing_dependencies(self) -> list[str]:
        """Return optional imports that are not installed."""

        return [
            dependency
            for dependency in self.dependency_imports
            if importlib.util.find_spec(dependency) is None
        ]

    def missing_env_vars(self, env: Mapping[str, str]) -> list[str]:
        """Return required environment variables that are unset."""

        return [key for key in self.required_env_vars if not env.get(key)]

    def available(self, env: Mapping[str, str] | None = None) -> bool:
        """Return whether the provider can be instantiated."""

        source = os.environ if env is None else env
        return not self.missing_dependencies() and not self.missing_env_vars(source)


@dataclass(slots=True)
class ProviderRegistry:
    """Lookup and instantiate data providers by name."""

    registrations: dict[str, ProviderRegistration] = field(default_factory=dict)

    def register(self, registration: ProviderRegistration) -> None:
        """Register or replace one provider."""

        self.registrations[registration.name.lower()] = registration

    def list(self) -> list[ProviderRegistration]:
        """Return all registered providers sorted by name."""

        return [self.registrations[key] for key in sorted(self.registrations)]

    def get(self, name: str) -> ProviderRegistration:
        """Return one registered provider."""

        normalized = name.lower()
        if normalized not in self.registrations:
            choices = ", ".join(sorted(self.registrations)) or "none"
            raise ProviderUnavailableError(
                f"Unknown provider {name!r}. Available providers: {choices}.",
            )
        return self.registrations[normalized]

    def create(
        self,
        name: str,
        interval: CandleInterval,
        env: Mapping[str, str] | None = None,
    ) -> DataProvider:
        """Instantiate a provider after dependency, env, and interval checks."""

        source = os.environ if env is None else env
        registration = self.get(name)
        if interval not in registration.supported_intervals:
            supported = ", ".join(item.value for item in registration.supported_intervals)
            raise ProviderUnavailableError(
                f"Provider {registration.name!r} does not support interval "
                f"{interval.value!r}. Supported intervals: {supported}.",
            )

        if registration.factory is None:
            raise ProviderUnavailableError(
                f"Provider {registration.name!r} is not fetchable through data fetch. "
                "Use python -m trade_commander data ingest-csv for local CSV files.",
            )

        missing_dependencies = registration.missing_dependencies()
        if missing_dependencies:
            missing = ", ".join(missing_dependencies)
            raise ProviderUnavailableError(
                f"Provider {registration.name!r} requires optional dependency: {missing}. "
                "Install it only if you want this best-effort provider.",
            )

        missing_env_vars = registration.missing_env_vars(source)
        if missing_env_vars:
            missing = ", ".join(missing_env_vars)
            raise ProviderUnavailableError(
                f"Provider {registration.name!r} requires environment variable(s): {missing}.",
            )

        return registration.factory(source)


def build_default_provider_registry() -> ProviderRegistry:
    """Build the built-in provider registry."""

    from trade_commander.data.yfinance_provider import YFinanceDataProvider

    registry = ProviderRegistry()
    registry.register(
        ProviderRegistration(
            name="csv",
            provider_class=CsvDataProvider,
            required_env_vars=(),
            supported_intervals=tuple(CandleInterval),
            supported_markets=("ALL",),
            description="Primary local CSV ingestion path.",
            price_adjustment="as supplied by local file",
            notes="Use data ingest-csv with an explicit --file.",
        ),
    )
    registry.register(
        ProviderRegistration(
            name="yfinance",
            provider_class=YFinanceDataProvider,
            required_env_vars=(),
            supported_intervals=(
                CandleInterval.ONE_DAY,
                CandleInterval.ONE_HOUR,
                CandleInterval.FIFTEEN_MINUTES,
                CandleInterval.FIVE_MINUTES,
            ),
            supported_markets=("GLOBAL", "IN_EQUITY"),
            description="Optional Yahoo Finance adapter through yfinance.",
            dependency_imports=("yfinance",),
            factory=lambda env: YFinanceDataProvider(env=env),
            price_adjustment="unadjusted",
            notes="Best-effort free provider; no API key required.",
        ),
    )
    return registry


DEFAULT_PROVIDER_REGISTRY = build_default_provider_registry()
