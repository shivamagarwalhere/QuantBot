from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest

from trade_commander.data import CsvDataError, CsvDataProvider
from trade_commander.domain import CandleInterval


def test_csv_provider_parses_sorts_filters_and_drops_duplicates(tmp_path: Path) -> None:
    csv_path = tmp_path / "candles.csv"
    csv_path.write_text(
        "\n".join(
            [
                "date,symbol,open,high,low,close,volume",
                "2024-01-03,RELIANCE,102,105,101,104,1200",
                "2024-01-01,RELIANCE,100,102,99,101,1000",
                "2024-01-02,TCS,3800,3825,3775,3810,500",
                "2024-01-01,RELIANCE,100,102,99,101,1000",
            ],
        ),
        encoding="utf-8",
    )

    provider = CsvDataProvider(csv_path)
    candles = provider.get_candles(
        symbol="RELIANCE",
        start_date=None,
        end_date=None,
        interval=CandleInterval.ONE_DAY,
    )

    assert len(candles) == 2
    assert [candle.timestamp.date().isoformat() for candle in candles] == [
        "2024-01-01",
        "2024-01-03",
    ]
    assert candles[0].asset_symbol == "RELIANCE"
    assert candles[0].close == Decimal("101")
    assert candles[0].interval is CandleInterval.ONE_DAY


def test_csv_provider_accepts_file_without_symbol_column(tmp_path: Path) -> None:
    csv_path = tmp_path / "candles.csv"
    csv_path.write_text(
        "\n".join(
            [
                "date,open,high,low,close,volume",
                "2024-01-01,100,102,99,101,1000",
            ],
        ),
        encoding="utf-8",
    )

    candles = CsvDataProvider(csv_path).get_candles(
        symbol="RELIANCE",
        start_date=None,
        end_date=None,
        interval=CandleInterval.ONE_DAY,
    )

    assert len(candles) == 1
    assert candles[0].asset_symbol == "RELIANCE"


def test_csv_provider_invalid_csv_fails_with_clear_error(tmp_path: Path) -> None:
    csv_path = tmp_path / "invalid.csv"
    csv_path.write_text(
        "\n".join(
            [
                "date,open,high,low,close,volume",
                "2024-01-01,100,90,99,101,1000",
            ],
        ),
        encoding="utf-8",
    )

    provider = CsvDataProvider(csv_path)

    with pytest.raises(CsvDataError, match="high must be greater than or equal to low"):
        provider.get_candles(
            symbol="RELIANCE",
            start_date=None,
            end_date=None,
            interval=CandleInterval.ONE_DAY,
        )


def test_csv_provider_missing_required_column_fails_with_clear_error(tmp_path: Path) -> None:
    csv_path = tmp_path / "missing.csv"
    csv_path.write_text(
        "\n".join(
            [
                "date,open,high,low,close",
                "2024-01-01,100,102,99,101",
            ],
        ),
        encoding="utf-8",
    )

    provider = CsvDataProvider(csv_path)

    with pytest.raises(CsvDataError, match="missing required column"):
        provider.get_candles(
            symbol="RELIANCE",
            start_date=None,
            end_date=None,
            interval=CandleInterval.ONE_DAY,
        )
