"""Optional yfinance-backed free data provider."""

from __future__ import annotations

import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as datetime_time
from decimal import Decimal
from typing import Any

import pandas as pd

from trade_commander.data.providers import DateLike
from trade_commander.data.registry import DataProviderError
from trade_commander.data.validation import validate_and_normalize_candles
from trade_commander.domain import Candle, CandleInterval, DataSource

YFINANCE_INTERVALS = {
    CandleInterval.ONE_DAY: "1d",
    CandleInterval.ONE_HOUR: "1h",
    CandleInterval.FIFTEEN_MINUTES: "15m",
    CandleInterval.FIVE_MINUTES: "5m",
}


@dataclass(frozen=True, slots=True)
class YFinanceDataProvider:
    """Best-effort Yahoo Finance adapter using optional yfinance dependency."""

    env: Mapping[str, str] | None = None
    max_retries: int = 3
    retry_backoff_seconds: float = 1.0

    def get_candles(
        self,
        symbol: str,
        start_date: DateLike | None,
        end_date: DateLike | None,
        interval: CandleInterval,
    ) -> list[Candle]:
        """Fetch unadjusted OHLCV candles from yfinance."""

        yf = _import_yfinance()
        frame = self._download_with_retries(
            yf=yf,
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            interval=interval,
        )
        candles = _frame_to_candles(
            frame=frame,
            symbol=symbol.upper(),
            interval=interval,
        )
        return validate_and_normalize_candles(
            candles=candles,
            symbol=symbol,
            interval=interval,
            context=f"provider yfinance {symbol.upper()}",
        )

    def _download_with_retries(
        self,
        yf: Any,
        symbol: str,
        start_date: DateLike | None,
        end_date: DateLike | None,
        interval: CandleInterval,
    ) -> pd.DataFrame:
        if interval not in YFINANCE_INTERVALS:
            raise DataProviderError(f"yfinance does not support interval {interval.value!r}.")

        attempts = _env_int(self.env, "TRADE_COMMANDER_PROVIDER_MAX_RETRIES", self.max_retries)
        backoff = _env_float(
            self.env,
            "TRADE_COMMANDER_PROVIDER_RETRY_BACKOFF_SECONDS",
            self.retry_backoff_seconds,
        )
        last_error: Exception | None = None
        for attempt in range(1, attempts + 1):
            try:
                frame = yf.download(
                    tickers=symbol,
                    start=_date_arg(start_date),
                    end=_exclusive_end_arg(end_date),
                    interval=YFINANCE_INTERVALS[interval],
                    auto_adjust=False,
                    progress=False,
                    threads=False,
                )
                if frame is None or frame.empty:
                    raise DataProviderError(
                        f"Provider yfinance returned no candles for {symbol.upper()}.",
                    )
                return frame
            except DataProviderError:
                raise
            except Exception as exc:  # noqa: BLE001 - optional provider errors vary by version.
                last_error = exc
                if attempt >= attempts or not _looks_rate_limited(exc):
                    break
                time.sleep(backoff * attempt)

        detail = f": {last_error}" if last_error is not None else ""
        raise DataProviderError(f"Provider yfinance fetch failed for {symbol.upper()}{detail}")


def _import_yfinance() -> Any:
    try:
        import yfinance as yf  # type: ignore[import-not-found]
    except ImportError as exc:
        raise DataProviderError(
            "Provider 'yfinance' requires optional dependency 'yfinance'. "
            "Install it only if you want this best-effort free provider.",
        ) from exc
    return yf


def _frame_to_candles(
    frame: pd.DataFrame,
    symbol: str,
    interval: CandleInterval,
) -> list[Candle]:
    normalized = _flatten_columns(frame).reset_index()
    date_column = _date_column(normalized)
    required = {"Open", "High", "Low", "Close", "Volume"}
    missing = required - set(normalized.columns)
    if missing:
        raise DataProviderError(
            "Provider yfinance response missing required column(s): "
            + ", ".join(sorted(missing)),
        )

    candles: list[Candle] = []
    for _, row in normalized.iterrows():
        if pd.isna(row["Open"]) or pd.isna(row["High"]) or pd.isna(row["Low"]):
            continue
        if pd.isna(row["Close"]) or pd.isna(row["Volume"]):
            continue
        candles.append(
            Candle(
                asset_symbol=symbol,
                timestamp=_to_datetime(row[date_column]),
                interval=interval,
                open=Decimal(str(float(row["Open"]))),
                high=Decimal(str(float(row["High"]))),
                low=Decimal(str(float(row["Low"]))),
                close=Decimal(str(float(row["Close"]))),
                volume=int(row["Volume"]),
                source=DataSource.YFINANCE_UNADJUSTED,
            ),
        )
    return candles


def _flatten_columns(frame: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(frame.columns, pd.MultiIndex):
        return frame
    flattened = frame.copy()
    flattened.columns = [
        str(column[0])
        if str(column[0]) in {"Open", "High", "Low", "Close", "Volume"}
        else str(column[-1])
        for column in flattened.columns
    ]
    return flattened


def _date_column(frame: pd.DataFrame) -> str:
    for column in ("Date", "Datetime", "index"):
        if column in frame.columns:
            return column
    first_column = str(frame.columns[0])
    return first_column


def _to_datetime(value: object) -> datetime:
    if hasattr(value, "to_pydatetime"):
        converted = value.to_pydatetime()
        return converted.replace(tzinfo=None)
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime.combine(value, datetime_time.min)
    return datetime.fromisoformat(str(value)).replace(tzinfo=None)


def _date_arg(value: DateLike | None) -> str | None:
    if value is None:
        return None
    return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()


def _exclusive_end_arg(value: DateLike | None) -> str | None:
    if value is None:
        return None
    end_date = value.date() if isinstance(value, datetime) else value
    return (end_date + timedelta(days=1)).isoformat()


def _looks_rate_limited(exc: Exception) -> bool:
    message = str(exc).lower()
    return "429" in message or "rate" in message or "too many requests" in message


def _env_int(env: Mapping[str, str] | None, key: str, default: int) -> int:
    if env is None or key not in env:
        return default
    try:
        return int(env[key])
    except ValueError:
        return default


def _env_float(env: Mapping[str, str] | None, key: str, default: float) -> float:
    if env is None or key not in env:
        return default
    try:
        return float(env[key])
    except ValueError:
        return default
