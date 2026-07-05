from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from trade_commander.config import AppConfig, load_config
from trade_commander.daily import load_daily_report, run_daily_workflow
from trade_commander.storage import SQLiteStorage


@dataclass(frozen=True, slots=True)
class FakeRefresher:
    messages: list[str] = field(default_factory=lambda: ["mock refresh complete"])

    def refresh(
        self,
        symbols: list[str],
        storage: SQLiteStorage,
        config: AppConfig,
    ) -> list[str]:
        del symbols, storage, config
        return self.messages


@dataclass(slots=True)
class FailingRefresher:
    def refresh(
        self,
        symbols: list[str],
        storage: SQLiteStorage,
        config: AppConfig,
    ) -> list[str]:
        del symbols, storage, config
        raise RuntimeError("provider unavailable")


@dataclass(slots=True)
class FakeTelegramSender:
    sent_text: str | None = None

    def send(self, text: str, config: AppConfig) -> bool:
        del config
        self.sent_text = text
        return True


def test_daily_workflow_generates_reports_and_saves_decisions(tmp_path: Path) -> None:
    config = _config(tmp_path)
    storage = SQLiteStorage(config.database_url)
    telegram = FakeTelegramSender()

    result = run_daily_workflow(
        config=config,
        storage=storage,
        run_date=date(2024, 1, 5),
        data_refresher=FakeRefresher(),
        telegram_sender=telegram,
    )

    assert result.watchlist == ["RELIANCE", "TCS"]
    assert len(result.decisions) == 2
    assert len(result.decision_ids) == 2
    assert storage.list_decisions()
    assert result.report_paths.markdown_path.exists()
    assert result.report_paths.csv_path.exists()
    assert "Market Regime" in result.report_paths.markdown_path.read_text(encoding="utf-8")
    assert "symbol,decision" in result.report_paths.csv_path.read_text(encoding="utf-8")
    assert result.telegram_sent is True
    assert telegram.sent_text is not None
    assert "Daily Trade Commander Alert" in telegram.sent_text


def test_daily_workflow_refresh_failure_does_not_crash(tmp_path: Path) -> None:
    config = _config(tmp_path)

    result = run_daily_workflow(
        config=config,
        storage=SQLiteStorage(config.database_url),
        run_date=date(2024, 1, 5),
        data_refresher=FailingRefresher(),
        telegram_sender=FakeTelegramSender(),
    )

    assert len(result.decisions) == 2
    assert any("Data refresh failed" in message for message in result.messages)
    assert result.report_paths.markdown_path.exists()


def test_load_daily_report_reads_existing_report(tmp_path: Path) -> None:
    config = _config(tmp_path)
    run_daily_workflow(
        config=config,
        storage=SQLiteStorage(config.database_url),
        run_date=date(2024, 1, 5),
        data_refresher=FakeRefresher(),
        telegram_sender=FakeTelegramSender(),
    )

    report = load_daily_report(config, date(2024, 1, 5))

    assert "# Daily EOD Report - 2024-01-05" in report


def _config(tmp_path: Path) -> AppConfig:
    watchlist_path = tmp_path / "watchlist.yaml"
    watchlist_path.write_text("symbols:\n  - RELIANCE\n  - TCS\n", encoding="utf-8")
    return load_config(
        {
            "TRADE_COMMANDER_DATABASE_URL": f"sqlite:///{tmp_path / 'daily.sqlite3'}",
            "TRADE_COMMANDER_WATCHLIST_FILE": str(watchlist_path),
            "TRADE_COMMANDER_DAILY_REPORT_DIR": str(tmp_path / "reports"),
            "TRADE_COMMANDER_BENCHMARK_SYMBOL": "NIFTY",
        },
    )
