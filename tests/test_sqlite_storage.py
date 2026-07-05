from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path

from trade_commander.domain import Candle, CandleInterval, DataSource
from trade_commander.storage import SQLiteStorage


def test_sqlite_upsert_prevents_duplicate_candles(tmp_path: Path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "trade_commander.sqlite3")
    storage.initialize()

    first = Candle(
        asset_symbol="RELIANCE",
        timestamp=datetime(2024, 1, 1),
        interval=CandleInterval.ONE_DAY,
        open=Decimal("100"),
        high=Decimal("110"),
        low=Decimal("95"),
        close=Decimal("105"),
        volume=1000,
        source=DataSource.CSV,
    )
    revised = Candle(
        asset_symbol="RELIANCE",
        timestamp=datetime(2024, 1, 1),
        interval=CandleInterval.ONE_DAY,
        open=Decimal("100"),
        high=Decimal("111"),
        low=Decimal("95"),
        close=Decimal("106"),
        volume=1200,
        source=DataSource.CSV,
    )

    assert storage.upsert_candles([first]) == 1
    assert storage.upsert_candles([revised]) == 1

    candles = storage.get_candles("RELIANCE", CandleInterval.ONE_DAY, limit=5)

    assert storage.count_candles("RELIANCE", CandleInterval.ONE_DAY) == 1
    assert len(candles) == 1
    assert candles[0].close == Decimal("106")
    assert candles[0].volume == 1200


def test_sqlite_lists_candles_chronologically(tmp_path: Path) -> None:
    storage = SQLiteStorage.from_path(tmp_path / "trade_commander.sqlite3")
    storage.initialize()
    later = Candle(
        asset_symbol="RELIANCE",
        timestamp=datetime(2024, 1, 2),
        interval=CandleInterval.ONE_DAY,
        open=Decimal("100"),
        high=Decimal("110"),
        low=Decimal("95"),
        close=Decimal("105"),
        volume=1000,
        source=DataSource.CSV,
    )
    earlier = Candle(
        asset_symbol="RELIANCE",
        timestamp=datetime(2024, 1, 1),
        interval=CandleInterval.ONE_DAY,
        open=Decimal("99"),
        high=Decimal("109"),
        low=Decimal("94"),
        close=Decimal("104"),
        volume=900,
        source=DataSource.CSV,
    )

    storage.upsert_candles([later, earlier])

    candles = storage.list_candles("RELIANCE", CandleInterval.ONE_DAY)

    assert [candle.timestamp.date().isoformat() for candle in candles] == [
        "2024-01-01",
        "2024-01-02",
    ]
