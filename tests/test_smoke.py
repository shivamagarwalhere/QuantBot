from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from trade_commander.config import load_config
from trade_commander.domain import Asset, AssetType, SignalAction

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_version_command_runs() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "trade_commander", "version"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout.strip().startswith("trade_commander ")


def test_config_defaults_are_local_first() -> None:
    config = load_config({})

    assert config.default_market == "IN_EQUITY"
    assert config.benchmark_symbol == "NIFTY"
    assert config.regime_atr_pct_threshold == 0.03
    assert config.shorting_enabled is False
    assert config.min_risk_reward_to_t1 == 1.5
    assert config.scoring_max_atr_pct == 0.08
    assert config.risk_total_capital is None
    assert config.risk_per_trade_pct == 1.0
    assert config.max_positions == 5
    assert config.allow_fractional_quantity is False
    assert config.database_url.startswith("sqlite:///")
    assert config.data_dir == Path("sample_data")
    assert config.telegram_enabled is False
    assert config.external_data_enabled is False
    assert config.dashboard_host == "127.0.0.1"
    assert config.dashboard_port == 8000
    assert config.dashboard_auth_username is None
    assert config.dashboard_auth_password is None
    assert config.paper_broker_initial_cash == 100000.0
    assert config.broker_decision_max_age_days == 5
    assert config.enable_real_broker is False
    assert config.enable_live_orders is False
    assert config.require_manual_confirmation is True


def test_domain_placeholders_import_cleanly() -> None:
    asset = Asset(symbol="RELIANCE")

    assert asset.exchange == "NSE"
    assert asset.asset_type is AssetType.EQUITY
    assert SignalAction.WAIT.value == "WAIT"
