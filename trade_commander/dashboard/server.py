"""Dashboard server runner."""

from __future__ import annotations

from trade_commander.config import AppConfig
from trade_commander.dashboard.app import create_dashboard_app


def run_dashboard(config: AppConfig, host: str | None = None, port: int | None = None) -> None:
    """Run the local dashboard with uvicorn."""

    import uvicorn

    uvicorn.run(
        create_dashboard_app(config),
        host=host or config.dashboard_host,
        port=port or config.dashboard_port,
    )
