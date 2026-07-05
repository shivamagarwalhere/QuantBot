"""Minimal Telegram Bot API client and polling runner."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

from trade_commander.bot.handler import (
    DefaultBotServices,
    build_daily_alert_text,
    handle_message,
    parse_update,
)
from trade_commander.bot.watchlist import load_watchlist
from trade_commander.config import AppConfig


@dataclass(frozen=True, slots=True)
class TelegramApiClient:
    """Small standard-library Telegram Bot API client."""

    token: str

    @property
    def base_url(self) -> str:
        return f"https://api.telegram.org/bot{self.token}"

    def get_updates(self, offset: int | None = None, timeout: int = 30) -> list[dict[str, Any]]:
        """Fetch pending updates by long polling."""

        params: dict[str, str | int] = {"timeout": timeout}
        if offset is not None:
            params["offset"] = offset
        payload = self._request("getUpdates", params)
        result = payload.get("result", [])
        return result if isinstance(result, list) else []

    def send_message(self, chat_id: int, text: str) -> None:
        """Send a plain text Telegram message."""

        self._request("sendMessage", {"chat_id": chat_id, "text": text})

    def _request(self, method: str, params: dict[str, str | int]) -> dict[str, Any]:
        encoded = urllib.parse.urlencode(params).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/{method}",
            data=encoded,
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=35) as response:
            data = response.read().decode("utf-8")
        payload = json.loads(data)
        return payload if isinstance(payload, dict) else {}


def run_telegram_bot(config: AppConfig) -> None:
    """Run a local Telegram long-polling bot."""

    token = _required_token(config)
    allowed_user_ids = _required_allowed_users(config)
    client = TelegramApiClient(token=token)
    services = DefaultBotServices(config)
    watchlist = load_watchlist(config.watchlist_path)
    offset: int | None = None

    while True:
        try:
            updates = client.get_updates(offset=offset)
        except (TimeoutError, urllib.error.URLError, json.JSONDecodeError):
            time.sleep(5)
            continue

        for update in updates:
            update_id = update.get("update_id")
            if isinstance(update_id, int):
                offset = update_id + 1
            message = parse_update(update)
            if message is None:
                continue
            response = handle_message(
                message=message,
                allowed_user_ids=allowed_user_ids,
                services=services,
                watchlist=watchlist,
            )
            if response is not None:
                client.send_message(chat_id=response.chat_id, text=response.text)


def send_daily_alert(config: AppConfig) -> str:
    """Run the configured watchlist scan and send the daily alert to allowed users."""

    token = _required_token(config)
    allowed_user_ids = _required_allowed_users(config)
    services = DefaultBotServices(config)
    watchlist = load_watchlist(config.watchlist_path)
    if not watchlist:
        raise ValueError(f"Watchlist is empty: {config.watchlist_path}")

    text = build_daily_alert_text(services=services, watchlist=watchlist)
    client = TelegramApiClient(token=token)
    for user_id in allowed_user_ids:
        client.send_message(chat_id=user_id, text=text)
    return text


def _required_token(config: AppConfig) -> str:
    if not config.telegram_bot_token:
        raise ValueError("TELEGRAM_BOT_TOKEN is required.")
    return config.telegram_bot_token


def _required_allowed_users(config: AppConfig) -> frozenset[int]:
    if not config.telegram_allowed_user_ids:
        raise ValueError("TELEGRAM_ALLOWED_USER_IDS is required.")
    return config.telegram_allowed_user_ids
