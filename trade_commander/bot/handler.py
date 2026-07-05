"""Pure Telegram command handling."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from trade_commander.bot.formatting import (
    format_daily_alert_message,
    format_decision_message,
    format_help_message,
    format_paper_message,
    format_performance_message,
    format_regime_message,
    format_risk_message,
    format_scan_message,
)
from trade_commander.config import AppConfig
from trade_commander.domain import DecisionAction, PositionSizeResult, TradeDecision
from trade_commander.regime import RegimeResult
from trade_commander.services import (
    build_decision,
    build_risk_profile,
    market_regime,
    performance_summary,
    scan_decisions,
    size_manual_risk,
)
from trade_commander.storage import SQLiteStorage
from trade_commander.tracking import PaperTrade, PerformanceSummary


@dataclass(frozen=True, slots=True)
class TelegramMessage:
    """Normalized Telegram message input."""

    user_id: int
    chat_id: int
    text: str


@dataclass(frozen=True, slots=True)
class TelegramResponse:
    """Telegram response text for a chat."""

    chat_id: int
    text: str


class BotServices(Protocol):
    """Service boundary used by Telegram command handlers."""

    risk_pct: float | None

    def scan(self, symbols: list[str]) -> list[TradeDecision]: ...

    def decide(self, symbol: str) -> TradeDecision: ...

    def risk(
        self,
        capital: float,
        risk_pct: float,
        entry: float,
        stop: float,
    ) -> PositionSizeResult: ...

    def paper_trades(self) -> list[PaperTrade]: ...

    def performance(self) -> PerformanceSummary: ...

    def regime(self) -> RegimeResult: ...


class DefaultBotServices:
    """Default bot services backed by SQLite and deterministic app services."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.storage = SQLiteStorage(config.database_url)
        self.storage.initialize()
        profile = build_risk_profile(config)
        self.risk_profile = profile
        self.risk_pct = profile.risk_per_trade_pct if profile is not None else None

    def scan(self, symbols: list[str]) -> list[TradeDecision]:
        return scan_decisions(
            storage=self.storage,
            config=self.config,
            symbols=symbols,
            risk_profile=self.risk_profile,
        )

    def decide(self, symbol: str) -> TradeDecision:
        return build_decision(
            storage=self.storage,
            config=self.config,
            symbol=symbol,
            risk_profile=self.risk_profile,
        )

    def risk(
        self,
        capital: float,
        risk_pct: float,
        entry: float,
        stop: float,
    ) -> PositionSizeResult:
        return size_manual_risk(
            capital=capital,
            risk_pct=risk_pct,
            entry=entry,
            stop=stop,
        )

    def paper_trades(self) -> list[PaperTrade]:
        return self.storage.list_paper_trades()

    def performance(self) -> PerformanceSummary:
        return performance_summary(self.storage)

    def regime(self) -> RegimeResult:
        return market_regime(storage=self.storage, config=self.config)


def parse_update(update: Mapping[str, object]) -> TelegramMessage | None:
    """Parse a Telegram update dictionary into a normalized message."""

    message = update.get("message")
    if not isinstance(message, Mapping):
        return None

    text = message.get("text")
    chat = message.get("chat")
    sender = message.get("from")
    if (
        not isinstance(text, str)
        or not isinstance(chat, Mapping)
        or not isinstance(sender, Mapping)
    ):
        return None

    chat_id = chat.get("id")
    user_id = sender.get("id")
    if not isinstance(chat_id, int) or not isinstance(user_id, int):
        return None

    return TelegramMessage(user_id=user_id, chat_id=chat_id, text=text.strip())


def handle_message(
    message: TelegramMessage,
    allowed_user_ids: frozenset[int],
    services: BotServices,
    watchlist: Sequence[str],
) -> TelegramResponse | None:
    """Handle one Telegram message with authorization."""

    if message.user_id not in allowed_user_ids:
        return TelegramResponse(chat_id=message.chat_id, text="Unauthorized.")

    if not message.text.startswith("/"):
        return TelegramResponse(chat_id=message.chat_id, text=format_help_message())

    command, args = _split_command(message.text)
    try:
        text = _dispatch(command, args, services, watchlist)
    except ValueError as exc:
        text = f"Error: {exc}"
    return TelegramResponse(chat_id=message.chat_id, text=text)


def build_daily_alert_text(
    services: BotServices,
    watchlist: Sequence[str],
) -> str:
    """Build after-market daily alert text for the configured watchlist."""

    decisions = services.scan([symbol.upper() for symbol in watchlist])
    longs = [
        decision
        for decision in decisions
        if decision.decision in {DecisionAction.LONG, DecisionAction.STRONG_LONG}
    ][:5]
    avoids = [
        decision
        for decision in decisions
        if decision.decision in {DecisionAction.AVOID, DecisionAction.SHORT_CANDIDATE}
    ]
    avoids = sorted(avoids, key=lambda decision: decision.score)[:5]
    return format_daily_alert_message(longs=longs, avoids=avoids)


def _dispatch(
    command: str,
    args: str,
    services: BotServices,
    watchlist: Sequence[str],
) -> str:
    if command == "/help":
        return format_help_message()
    if command == "/scan":
        symbols = _parse_symbols(args) if args else list(watchlist)
        if not symbols:
            raise ValueError("No symbols supplied and watchlist is empty.")
        return format_scan_message(services.scan(symbols))
    if command == "/decide":
        symbol = _required_symbol(args)
        return format_decision_message(services.decide(symbol), risk_pct=services.risk_pct)
    if command == "/risk":
        params = _parse_key_values(args)
        return format_risk_message(
            services.risk(
                capital=_required_float(params, "capital"),
                risk_pct=_required_float(params, "risk"),
                entry=_required_float(params, "entry"),
                stop=_required_float(params, "stop"),
            ),
        )
    if command == "/paper":
        return format_paper_message(services.paper_trades())
    if command == "/performance":
        return format_performance_message(services.performance())
    if command == "/regime":
        return format_regime_message(services.regime())
    raise ValueError(f"Unknown command {command}. Send /help.")


def _split_command(text: str) -> tuple[str, str]:
    command, _, args = text.partition(" ")
    normalized = command.split("@", maxsplit=1)[0].lower()
    return normalized, args.strip()


def _parse_symbols(value: str) -> list[str]:
    symbols = [symbol.strip().upper() for symbol in value.split(",") if symbol.strip()]
    if not symbols:
        raise ValueError("No symbols supplied.")
    return symbols


def _required_symbol(value: str) -> str:
    symbols = _parse_symbols(value)
    if len(symbols) != 1:
        raise ValueError("Use exactly one symbol.")
    return symbols[0]


def _parse_key_values(value: str) -> dict[str, str]:
    params: dict[str, str] = {}
    for token in value.split():
        key, separator, raw_value = token.partition("=")
        if not separator:
            raise ValueError(f"Expected key=value, got {token!r}.")
        params[key.lower()] = raw_value
    return params


def _required_float(params: dict[str, str], key: str) -> float:
    raw_value = params.get(key)
    if raw_value is None:
        raise ValueError(f"Missing {key}= value.")
    try:
        return float(raw_value)
    except ValueError as exc:
        raise ValueError(f"{key}= must be numeric.") from exc
