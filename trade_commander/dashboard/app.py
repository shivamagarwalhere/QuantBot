"""FastAPI application for the local dashboard."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from trade_commander.config import AppConfig, load_config
from trade_commander.dashboard.auth import authorize_dashboard_request
from trade_commander.dashboard.charts import ChartSeries, line_chart_svg
from trade_commander.dashboard.models import DashboardDecision
from trade_commander.dashboard.repository import (
    DashboardRepository,
    list_backtest_report_files,
)
from trade_commander.domain import CandleInterval, PositionSizeResult, SetupDirection
from trade_commander.services import (
    market_regime,
    performance_summary,
    size_manual_risk,
)
from trade_commander.storage import SQLiteStorage
from trade_commander.strategies import compute_strategy_frame_from_storage
from trade_commander.tracking import PaperTrade, PaperTradeStatus

TEMPLATE_DIR = Path(__file__).parent / "templates"


def create_dashboard_app(config: AppConfig | None = None) -> FastAPI:
    """Create the local dashboard app."""

    app_config = config or load_config()
    app = FastAPI(title="Trade Commander Dashboard")
    templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
    _register_template_filters(templates)

    @app.middleware("http")
    async def _basic_auth_middleware(request: Request, call_next: Any) -> HTMLResponse:
        auth_response = authorize_dashboard_request(request, app_config)
        if auth_response is not None:
            return auth_response
        return await call_next(request)

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> HTMLResponse:
        storage = _storage(app_config)
        repository = DashboardRepository(storage)
        latest_decisions = repository.latest_decisions(limit=10)
        summary = _decision_summary(repository.filter_decisions())
        regime = market_regime(storage, app_config)
        performance = performance_summary(storage)
        return templates.TemplateResponse(
            request,
            "home.html",
            {
                "regime": regime,
                "latest_decisions": latest_decisions,
                "summary": summary,
                "performance": performance,
            },
        )

    @app.get("/decisions", response_class=HTMLResponse)
    def decisions(
        request: Request,
        decision: str | None = None,
        symbol: str | None = None,
        min_score: float | None = None,
        max_score: float | None = None,
        strategy: str | None = None,
    ) -> HTMLResponse:
        storage = _storage(app_config)
        repository = DashboardRepository(storage)
        rows = repository.filter_decisions(
            decision=decision,
            symbol=symbol,
            min_score=min_score,
            max_score=max_score,
            strategy=strategy,
        )
        return templates.TemplateResponse(
            request,
            "decisions.html",
            {
                "rows": rows,
                "filters": {
                    "decision": decision or "",
                    "symbol": symbol or "",
                    "min_score": min_score,
                    "max_score": max_score,
                    "strategy": strategy or "",
                },
                "decision_options": repository.decision_options(),
                "strategy_options": repository.strategy_options(),
            },
        )

    @app.get("/assets/{symbol}", response_class=HTMLResponse)
    def asset_detail(request: Request, symbol: str) -> HTMLResponse:
        normalized = symbol.upper()
        storage = _storage(app_config)
        repository = DashboardRepository(storage)
        candles = list(reversed(storage.get_candles(normalized, CandleInterval.ONE_DAY, limit=40)))
        frame = compute_strategy_frame_from_storage(
            storage=storage,
            symbol=normalized,
            interval=CandleInterval.ONE_DAY,
        )
        return templates.TemplateResponse(
            request,
            "asset.html",
            {
                "symbol": normalized,
                "candles": candles,
                "latest_decision": repository.latest_decision_for_symbol(normalized),
                "historical_decisions": repository.historical_decisions_for_symbol(normalized),
                "indicator_rows": _latest_indicator_rows(frame),
                "price_chart": _price_chart(frame),
            },
        )

    @app.get("/paper", response_class=HTMLResponse)
    def paper_trades(request: Request) -> HTMLResponse:
        storage = _storage(app_config)
        open_trades = storage.list_paper_trades(status=PaperTradeStatus.OPEN)
        closed_trades = storage.list_paper_trades(status=PaperTradeStatus.CLOSED)
        cancelled_trades = storage.list_paper_trades(status=PaperTradeStatus.CANCELLED)
        return templates.TemplateResponse(
            request,
            "paper.html",
            {
                "open_trades": open_trades,
                "closed_trades": closed_trades,
                "cancelled_trades": cancelled_trades,
                "summary": _paper_summary(closed_trades),
            },
        )

    @app.get("/backtests", response_class=HTMLResponse)
    def backtests(request: Request) -> HTMLResponse:
        storage = _storage(app_config)
        repository = DashboardRepository(storage)
        return templates.TemplateResponse(
            request,
            "backtests.html",
            {
                "runs": repository.backtest_runs(),
                "reports": list_backtest_report_files(app_config.backtest_report_dir),
                "equity_chart": _equity_chart(
                    repository.backtest_equity_curve(app_config.backtest_initial_capital),
                ),
            },
        )

    @app.get("/risk", response_class=HTMLResponse)
    def risk(
        request: Request,
        capital: float | None = None,
        risk_pct: float | None = None,
        entry: float | None = None,
        stop: float | None = None,
        side: str = "long",
        target_1: float | None = None,
        target_2: float | None = None,
        target_3: float | None = None,
    ) -> HTMLResponse:
        result = _risk_result(
            capital=capital,
            risk_pct=risk_pct,
            entry=entry,
            stop=stop,
            side=side,
            target_1=target_1,
            target_2=target_2,
            target_3=target_3,
        )
        return templates.TemplateResponse(
            request,
            "risk.html",
            {
                "result": result,
                "inputs": {
                    "capital": capital,
                    "risk_pct": risk_pct,
                    "entry": entry,
                    "stop": stop,
                    "side": side,
                    "target_1": target_1,
                    "target_2": target_2,
                    "target_3": target_3,
                },
            },
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def _storage(config: AppConfig) -> SQLiteStorage:
    storage = SQLiteStorage(config.database_url)
    storage.initialize()
    return storage


def _register_template_filters(templates: Jinja2Templates) -> None:
    templates.env.filters["number"] = _format_number
    templates.env.filters["optional_number"] = _format_optional_number
    templates.env.filters["datetime"] = _format_datetime
    templates.env.filters["pct"] = _format_pct


def _decision_summary(decisions: Sequence[DashboardDecision]) -> list[tuple[str, int]]:
    return sorted(Counter(decision.decision for decision in decisions).items())


def _latest_indicator_rows(frame: pd.DataFrame, limit: int = 8) -> list[dict[str, object]]:
    if frame.empty:
        return []

    columns = [
        "timestamp",
        "close",
        "ema_20",
        "ema_50",
        "ema_200",
        "rsi_14",
        "macd_line",
        "histogram",
        "atr_pct_14",
        "volume_ratio_20",
    ]
    available = [column for column in columns if column in frame.columns]
    return frame.tail(limit)[available].to_dict(orient="records")


def _price_chart(frame: pd.DataFrame) -> str:
    if frame.empty:
        return ""

    tail = frame.tail(90)
    return line_chart_svg(
        [
            ChartSeries("Close", _float_values(tail, "close"), "#1f6feb"),
            ChartSeries("EMA20", _float_values(tail, "ema_20"), "#0a7f4f"),
            ChartSeries("EMA50", _float_values(tail, "ema_50"), "#9a6700"),
            ChartSeries("EMA200", _float_values(tail, "ema_200"), "#8b5cf6"),
        ],
    )


def _equity_chart(points: Sequence[tuple[int, float]]) -> str:
    if len(points) < 2:
        return ""
    return line_chart_svg(
        [ChartSeries("Equity", [value for _, value in points], "#1f6feb")],
        width=760,
        height=240,
    )


def _float_values(frame: pd.DataFrame, column: str) -> list[float | None]:
    if column not in frame.columns:
        return []
    values = []
    for value in frame[column].tolist():
        if value is None:
            values.append(None)
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            values.append(None)
            continue
        values.append(None if math.isnan(number) else number)
    return values


def _paper_summary(trades: Sequence[PaperTrade]) -> dict[str, float | int]:
    total_pnl = sum(trade.realized_pnl or 0 for trade in trades)
    wins = sum(1 for trade in trades if (trade.realized_pnl or 0) > 0)
    total = len(trades)
    return {
        "total": total,
        "wins": wins,
        "win_rate": wins / total * 100 if total else 0.0,
        "total_pnl": total_pnl,
    }


def _risk_result(
    capital: float | None,
    risk_pct: float | None,
    entry: float | None,
    stop: float | None,
    side: str,
    target_1: float | None,
    target_2: float | None,
    target_3: float | None,
) -> PositionSizeResult | None:
    if capital is None or risk_pct is None or entry is None or stop is None:
        return None

    return size_manual_risk(
        capital=capital,
        risk_pct=risk_pct,
        entry=entry,
        stop=stop,
        side=SetupDirection.SHORT if side.lower() == "short" else SetupDirection.LONG,
        target_1=target_1,
        target_2=target_2,
        target_3=target_3,
    )


def _format_number(value: object) -> str:
    if value is None:
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    if math.isnan(number):
        return ""
    if math.isinf(number):
        return "inf" if number > 0 else "-inf"
    if number.is_integer():
        return str(int(number))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _format_optional_number(value: object) -> str:
    return _format_number(value) or "N/A"


def _format_datetime(value: object) -> str:
    if hasattr(value, "strftime"):
        return value.strftime("%Y-%m-%d")
    return str(value) if value is not None else ""


def _format_pct(value: object) -> str:
    formatted = _format_number(value)
    return f"{formatted}%" if formatted else "N/A"
