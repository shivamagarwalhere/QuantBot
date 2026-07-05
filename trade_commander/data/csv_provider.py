"""CSV-backed OHLCV data provider."""

from __future__ import annotations

import csv
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from pathlib import Path

from trade_commander.data.providers import DateLike
from trade_commander.data.validation import CandleValidationError, validate_candle
from trade_commander.domain import Candle, CandleInterval, DataSource

REQUIRED_COLUMNS = frozenset({"date", "open", "high", "low", "close", "volume"})


class CsvDataError(ValueError):
    """Raised when a CSV file cannot be parsed into valid candles."""


@dataclass(frozen=True, slots=True)
class CsvDataProvider:
    """Read OHLCV candles from a local CSV file."""

    file_path: Path
    source: DataSource = DataSource.CSV

    def get_candles(
        self,
        symbol: str,
        start_date: DateLike | None,
        end_date: DateLike | None,
        interval: CandleInterval,
    ) -> list[Candle]:
        """Load, validate, de-duplicate, sort, and filter candles from CSV."""

        normalized_symbol = symbol.upper()
        start_timestamp = _start_of_range(start_date)
        end_timestamp = _end_of_range(end_date)

        rows = self._read_rows()
        candles_by_key: dict[tuple[str, CandleInterval, datetime], Candle] = {}

        for row_number, row in rows:
            row_symbol = row.get("symbol", normalized_symbol).strip().upper()
            if row_symbol != normalized_symbol:
                continue

            candle = _row_to_candle(row, row_number, row_symbol, interval, self.source)
            if start_timestamp is not None and candle.timestamp < start_timestamp:
                continue
            if end_timestamp is not None and candle.timestamp > end_timestamp:
                continue

            key = (candle.asset_symbol, candle.interval, candle.timestamp)
            candles_by_key.setdefault(key, candle)

        return sorted(candles_by_key.values(), key=lambda candle: candle.timestamp)

    def _read_rows(self) -> list[tuple[int, Mapping[str, str]]]:
        if not self.file_path.exists():
            raise CsvDataError(f"CSV file not found: {self.file_path}")

        try:
            with self.file_path.open(newline="", encoding="utf-8-sig") as csv_file:
                reader = csv.DictReader(csv_file)
                if reader.fieldnames is None:
                    raise CsvDataError(f"CSV file has no header row: {self.file_path}")

                normalized_headers = [_normalize_header(header) for header in reader.fieldnames]
                missing_columns = REQUIRED_COLUMNS - set(normalized_headers)
                if missing_columns:
                    missing = ", ".join(sorted(missing_columns))
                    raise CsvDataError(f"CSV file is missing required column(s): {missing}")

                rows: list[tuple[int, Mapping[str, str]]] = []
                for row_number, raw_row in enumerate(reader, start=2):
                    row = {
                        _normalize_header(key): value.strip()
                        for key, value in raw_row.items()
                        if key is not None and value is not None
                    }
                    rows.append((row_number, row))
        except OSError as exc:
            raise CsvDataError(f"Could not read CSV file {self.file_path}: {exc}") from exc

        return rows


def _row_to_candle(
    row: Mapping[str, str],
    row_number: int,
    symbol: str,
    interval: CandleInterval,
    source: DataSource,
) -> Candle:
    timestamp = _parse_timestamp(_required_value(row, "date", row_number), row_number)
    open_price = _parse_decimal(_required_value(row, "open", row_number), "open", row_number)
    high = _parse_decimal(_required_value(row, "high", row_number), "high", row_number)
    low = _parse_decimal(_required_value(row, "low", row_number), "low", row_number)
    close = _parse_decimal(_required_value(row, "close", row_number), "close", row_number)
    volume = _parse_int(_required_value(row, "volume", row_number), "volume", row_number)

    candle = Candle(
        asset_symbol=symbol,
        timestamp=timestamp,
        interval=interval,
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=volume,
        source=source,
    )
    try:
        validate_candle(candle, context=f"Row {row_number}")
    except CandleValidationError as exc:
        raise CsvDataError(str(exc)) from exc

    return candle


def _normalize_header(header: str) -> str:
    return header.strip().lower()


def _required_value(row: Mapping[str, str], field_name: str, row_number: int) -> str:
    value = row.get(field_name, "")
    if not value:
        raise CsvDataError(f"Row {row_number}: {field_name} is required")
    return value


def _parse_timestamp(value: str, row_number: int) -> datetime:
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        try:
            parsed_date = date.fromisoformat(value)
        except ValueError as exc:
            raise CsvDataError(
                f"Row {row_number}: date must be ISO formatted, got {value!r}",
            ) from exc
        return datetime.combine(parsed_date, time.min)


def _parse_decimal(value: str, field_name: str, row_number: int) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise CsvDataError(f"Row {row_number}: {field_name} must be numeric") from exc


def _parse_int(value: str, field_name: str, row_number: int) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise CsvDataError(f"Row {row_number}: {field_name} must be an integer") from exc


def _start_of_range(value: DateLike | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.combine(value, time.min)


def _end_of_range(value: DateLike | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.combine(value, time.max)
