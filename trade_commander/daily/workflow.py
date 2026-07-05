"""Daily EOD workflow orchestration."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from trade_commander.bot.formatting import format_daily_alert_message
from trade_commander.bot.telegram_api import TelegramApiClient
from trade_commander.bot.watchlist import load_watchlist
from trade_commander.config import AppConfig
from trade_commander.daily.models import DailyWorkflowResult
from trade_commander.daily.reports import daily_report_paths, write_daily_reports
from trade_commander.domain import CandleInterval, DecisionAction, TradeDecision
from trade_commander.services import (
    build_risk_profile,
    market_regime,
    performance_summary,
    scan_decisions,
    update_open_paper_trades,
)
from trade_commander.storage import SQLiteStorage
from trade_commander.strategies import compute_strategy_frame_from_storage
from trade_commander.tracking import PaperTradeStatus, update_signal_outcomes

LOGGER = logging.getLogger(__name__)


class DataRefresher(Protocol):
    """Optional data refresh hook."""

    def refresh(
        self,
        symbols: Sequence[str],
        storage: SQLiteStorage,
        config: AppConfig,
    ) -> list[str]:
        """Refresh data and return informational messages."""


class TelegramSender(Protocol):
    """Telegram summary sender hook."""

    def send(self, text: str, config: AppConfig) -> bool:
        """Send text when Telegram is configured."""


@dataclass(frozen=True, slots=True)
class DefaultDataRefresher:
    """Best-effort external refresh placeholder."""

    def refresh(
        self,
        symbols: Sequence[str],
        storage: SQLiteStorage,
        config: AppConfig,
    ) -> list[str]:
        del symbols, storage
        if config.external_data_enabled:
            return [
                "External data refresh is enabled, but no free provider is configured; "
                "using existing SQLite data.",
            ]
        return ["External data refresh disabled; using existing SQLite data."]


@dataclass(frozen=True, slots=True)
class DefaultTelegramSender:
    """Send a daily summary to configured Telegram users."""

    def send(self, text: str, config: AppConfig) -> bool:
        if not config.telegram_bot_token or not config.telegram_allowed_user_ids:
            return False

        client = TelegramApiClient(token=config.telegram_bot_token)
        for user_id in config.telegram_allowed_user_ids:
            client.send_message(chat_id=user_id, text=text)
        return True


def run_daily_workflow(
    config: AppConfig,
    storage: SQLiteStorage | None = None,
    run_date: date | None = None,
    data_refresher: DataRefresher | None = None,
    telegram_sender: TelegramSender | None = None,
) -> DailyWorkflowResult:
    """Run the full deterministic EOD workflow."""

    actual_date = run_date or date.today()
    actual_storage = storage or SQLiteStorage(config.database_url)
    actual_storage.initialize()
    messages: list[str] = []
    watchlist = load_watchlist(config.watchlist_path)
    if not watchlist:
        messages.append(f"Watchlist is empty or missing: {config.watchlist_path}")
        LOGGER.warning(messages[-1])

    refresher = data_refresher or DefaultDataRefresher()
    try:
        messages.extend(refresher.refresh(watchlist, actual_storage, config))
    except Exception as exc:  # noqa: BLE001 - workflow must continue after refresh failures.
        message = f"Data refresh failed; using existing SQLite data. Error: {exc}"
        LOGGER.exception(message)
        messages.append(message)

    _compute_indicator_inputs(actual_storage, watchlist, messages)
    regime = market_regime(actual_storage, config)
    risk_profile = build_risk_profile(config)
    decisions = scan_decisions(
        storage=actual_storage,
        config=config,
        symbols=watchlist,
        risk_profile=risk_profile,
    )
    decision_ids = actual_storage.save_decisions(decisions)
    outcome_result = update_signal_outcomes(actual_storage)
    messages.extend(outcome_result.skipped)
    paper_trades_updated = update_open_paper_trades(actual_storage)
    performance = performance_summary(actual_storage)
    open_paper_trades = actual_storage.list_paper_trades(status=PaperTradeStatus.OPEN)
    report_paths = write_daily_reports(
        report_dir=config.daily_report_dir,
        run_date=actual_date,
        watchlist=watchlist,
        regime=regime,
        decisions=decisions,
        open_paper_trades=open_paper_trades,
        performance=performance,
        messages=messages,
    )
    telegram_sent = _send_telegram_summary(
        decisions=decisions,
        config=config,
        sender=telegram_sender or DefaultTelegramSender(),
    )

    return DailyWorkflowResult(
        run_date=actual_date,
        watchlist=watchlist,
        regime=regime,
        decisions=decisions,
        decision_ids=decision_ids,
        outcomes_updated=len(outcome_result.updated),
        paper_trades_updated=paper_trades_updated,
        performance=performance,
        report_paths=report_paths,
        telegram_sent=telegram_sent,
        messages=messages,
    )


def load_daily_report(config: AppConfig, report_date: date) -> str:
    """Load an existing daily Markdown report."""

    path = daily_report_paths(config.daily_report_dir, report_date).markdown_path
    if not path.exists():
        raise FileNotFoundError(f"Daily report not found: {path}")
    return path.read_text(encoding="utf-8")


def _compute_indicator_inputs(
    storage: SQLiteStorage,
    watchlist: Sequence[str],
    messages: list[str],
) -> None:
    for symbol in watchlist:
        frame = compute_strategy_frame_from_storage(
            storage=storage,
            symbol=symbol,
            interval=CandleInterval.ONE_DAY,
        )
        if frame.empty:
            message = f"No local candles found for {symbol}; decision may be WAIT/UNKNOWN."
            LOGGER.warning(message)
            messages.append(message)


def _send_telegram_summary(
    decisions: Sequence[TradeDecision],
    config: AppConfig,
    sender: TelegramSender,
) -> bool:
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
    text = format_daily_alert_message(longs=longs, avoids=avoids)
    try:
        return sender.send(text, config)
    except Exception as exc:  # noqa: BLE001 - report generation must survive Telegram issues.
        LOGGER.exception("Telegram daily summary failed: %s", exc)
        return False
