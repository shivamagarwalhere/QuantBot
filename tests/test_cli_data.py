from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_cli_init_db_ingest_and_show_sample_csv(tmp_path: Path) -> None:
    env = os.environ.copy()
    db_path = tmp_path / "cli.sqlite3"
    env["TRADE_COMMANDER_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"

    init_result = subprocess.run(
        [sys.executable, "-m", "trade_commander", "data", "init-db"],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "Initialized SQLite database" in init_result.stdout

    ingest_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "data",
            "ingest-csv",
            "--symbol",
            "RELIANCE",
            "--interval",
            "1d",
            "--file",
            "sample_data/reliance.csv",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "Ingested 5 candle(s)" in ingest_result.stdout

    show_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "data",
            "show",
            "--symbol",
            "RELIANCE",
            "--interval",
            "1d",
            "--limit",
            "2",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "timestamp\tsymbol\tinterval" in show_result.stdout
    assert "2024-01-05T00:00:00\tRELIANCE\t1d" in show_result.stdout
    assert "2024-01-04T00:00:00\tRELIANCE\t1d" in show_result.stdout

    benchmark_ingest_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "data",
            "ingest-csv",
            "--symbol",
            "NIFTY",
            "--interval",
            "1d",
            "--file",
            "sample_data/nifty.csv",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "Ingested 70 candle(s)" in benchmark_ingest_result.stdout

    indicator_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "indicators",
            "compute",
            "--symbol",
            "RELIANCE",
            "--interval",
            "1d",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "close" in indicator_result.stdout
    assert "sma_20" in indicator_result.stdout
    assert "ema_20" in indicator_result.stdout
    assert "rsi_14" in indicator_result.stdout
    assert "macd_line" in indicator_result.stdout
    assert "atr_14" in indicator_result.stdout
    assert "bb_upper_20" in indicator_result.stdout
    assert "volume_ratio_20" in indicator_result.stdout

    regime_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "regime",
            "show",
            "--benchmark",
            "NIFTY",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "regime\tbenchmark\tinterval" in regime_result.stdout
    assert "BULLISH\tNIFTY\t1d" in regime_result.stdout

    strategies_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "strategies",
            "scan",
            "--symbol",
            "RELIANCE",
            "--benchmark",
            "NIFTY",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "No setup candidates found." in strategies_result.stdout

    decide_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "decide",
            "--symbol",
            "RELIANCE",
            "--benchmark",
            "NIFTY",
            "--capital",
            "100000",
            "--risk-pct",
            "1",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "RELIANCE \u2014 WAIT" in decide_result.stdout
    assert "Position size:" in decide_result.stdout
    assert "Why:" in decide_result.stdout

    ranked_scan_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "scan",
            "--symbols",
            "RELIANCE,NIFTY",
            "--benchmark",
            "NIFTY",
            "--save",
        ],
        cwd=PROJECT_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "rank\tasset\tdecision" in ranked_scan_result.stdout
    assert "RELIANCE" in ranked_scan_result.stdout
    assert "NIFTY" in ranked_scan_result.stdout
    assert "Saved 2 decision(s):" in ranked_scan_result.stdout


def test_cli_risk_size_smoke() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "trade_commander",
            "risk",
            "size",
            "--capital",
            "100000",
            "--risk-pct",
            "1",
            "--entry",
            "2500",
            "--stop",
            "2450",
        ],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    assert "Accepted: YES" in result.stdout
    assert "Quantity: 20" in result.stdout
    assert "Actual Risk Amount: 1000" in result.stdout
