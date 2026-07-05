"""Core domain models.

These types define the vocabulary used by data, storage, and future trading
modules. They intentionally avoid strategy, scoring, risk, or execution
behavior in the data-ingestion phase.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any


class AssetType(StrEnum):
    """Supported asset categories."""

    EQUITY = "equity"
    ETF = "etf"
    INDEX = "index"
    FUTURE = "future"
    OPTION = "option"
    FOREX = "forex"
    CRYPTO = "crypto"
    OTHER = "other"


class CandleInterval(StrEnum):
    """Supported candle intervals for Phase 1 data ingestion."""

    ONE_DAY = "1d"
    ONE_HOUR = "1h"
    FIFTEEN_MINUTES = "15m"
    FIVE_MINUTES = "5m"


class DataSource(StrEnum):
    """Data source identifiers for imported market data."""

    CSV = "csv"
    SQLITE = "sqlite"
    MANUAL = "manual"
    YFINANCE_UNADJUSTED = "yfinance_unadjusted"
    UNKNOWN = "unknown"


class MarketRegime(StrEnum):
    """Broad market condition labels used before trade scoring."""

    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    SIDEWAYS = "SIDEWAYS"
    VOLATILE = "VOLATILE"
    UNKNOWN = "UNKNOWN"


class SignalAction(StrEnum):
    """Opinionated action labels emitted by future rule engines."""

    LONG = "LONG"
    SHORT_CANDIDATE = "SHORT CANDIDATE"
    EXIT = "EXIT"
    WAIT = "WAIT"
    AVOID = "AVOID"


class SetupDirection(StrEnum):
    """Directional setup labels emitted by strategy detectors."""

    LONG = "LONG"
    SHORT = "SHORT"
    EXIT = "EXIT"
    AVOID = "AVOID"
    WATCH = "WATCH"


class DecisionAction(StrEnum):
    """Final per-asset decision labels."""

    STRONG_LONG = "STRONG_LONG"
    LONG = "LONG"
    WATCH = "WATCH"
    WAIT = "WAIT"
    AVOID = "AVOID"
    SHORT_CANDIDATE = "SHORT_CANDIDATE"
    EXIT = "EXIT"


class Conviction(StrEnum):
    """Final decision conviction labels."""

    VERY_STRONG = "VERY_STRONG"
    STRONG = "STRONG"
    MODERATE = "MODERATE"
    WEAK = "WEAK"


@dataclass(frozen=True, slots=True)
class RiskViolation:
    """Risk rule violation emitted by the sizing engine."""

    code: str
    message: str
    severity: str = "error"


@dataclass(frozen=True, slots=True)
class RiskProfile:
    """Capital and risk limits used for position sizing."""

    total_capital: float
    risk_per_trade_pct: float = 1.0
    max_risk_per_trade_amount: float | None = None
    max_positions: int = 5
    max_sector_exposure_pct: float = 25.0
    max_total_open_risk_pct: float = 5.0
    max_daily_loss_pct: float = 3.0
    allow_fractional_quantity: bool = False
    brokerage_per_order: float = 0.0
    slippage_pct: float = 0.0
    min_stop_distance_pct: float = 0.001


@dataclass(frozen=True, slots=True)
class PortfolioExposure:
    """Current portfolio exposure used for risk checks."""

    open_positions: int = 0
    open_risk_amount: float = 0.0
    duplicate_symbols: list[str] = field(default_factory=list)
    sector_exposure_pct: float = 0.0
    daily_loss_amount: float = 0.0
    available_capital: float | None = None


@dataclass(frozen=True, slots=True)
class PositionSizeResult:
    """Risk-aware position sizing result."""

    accepted: bool
    symbol: str
    side: SetupDirection
    quantity: float
    entry: float | None
    stop: float | None
    risk_per_share: float | None
    max_risk_amount: float
    adjusted_risk_amount: float
    capital_required: float
    estimated_slippage: float
    estimated_brokerage: float
    total_estimated_cost: float
    actual_risk_amount: float
    risk_reward_to_t1: float | None
    risk_reward_to_t2: float | None
    risk_reward_to_t3: float | None
    risk_multiplier: float
    violations: list[RiskViolation]
    warnings: list[str]


class SignalStrength(StrEnum):
    """Coarse signal strength labels for future scoring modules."""

    WEAK = "weak"
    MODERATE = "moderate"
    STRONG = "strong"


@dataclass(frozen=True, slots=True)
class Asset:
    """Tradable instrument metadata."""

    symbol: str
    exchange: str = "NSE"
    asset_type: AssetType = AssetType.EQUITY
    currency: str = "INR"
    name: str | None = None


@dataclass(frozen=True, slots=True)
class Candle:
    """OHLCV market data for a single interval."""

    asset_symbol: str
    timestamp: datetime
    interval: CandleInterval
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: int
    source: DataSource = DataSource.CSV


@dataclass(frozen=True, slots=True)
class Signal:
    """Future strategy signal output."""

    asset_symbol: str
    action: SignalAction
    generated_at: datetime
    strength: SignalStrength | None = None
    reason_codes: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class TradeDecision:
    """Final deterministic trade decision for one asset."""

    symbol: str
    as_of_date: datetime | None
    decision: DecisionAction
    conviction: Conviction
    score: float
    direction: SetupDirection
    primary_strategy: str | None
    entry_trigger: float | None
    entry_zone_low: float | None
    entry_zone_high: float | None
    stop_loss: float | None
    target_1: float | None
    target_2: float | None
    target_3: float | None
    risk_reward_to_t1: float | None
    risk_reward_to_t2: float | None
    invalidation: float | None
    position_risk_multiplier: float
    reasons: list[str]
    warnings: list[str]
    supporting_setups: list[str]
    conflicting_setups: list[str]
    regime: MarketRegime
    relative_strength_score: float | None
    created_at: datetime
    position_size: PositionSizeResult | None = None


@dataclass(frozen=True, slots=True)
class PositionSize:
    """Position sizing placeholder for future risk management."""

    asset_symbol: str
    units: int
    capital_at_risk: Decimal
    risk_per_unit: Decimal


@dataclass(frozen=True, slots=True)
class SetupCandidate:
    """Structured output from a deterministic strategy detector."""

    symbol: str
    strategy_name: str
    direction: SetupDirection
    setup_type: str
    trigger_price: float
    suggested_stop: float
    target_1: float
    target_2: float
    invalidation_price: float
    raw_score: float
    reasons: list[str]
    warnings: list[str]
    created_at: datetime
    metadata: dict[str, Any] = field(default_factory=dict)
