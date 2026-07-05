"""Watchlist loading for Telegram scans."""

from __future__ import annotations

from pathlib import Path


def load_watchlist(path: Path) -> list[str]:
    """Load a small YAML watchlist without requiring a YAML dependency."""

    if not path.exists():
        return []

    symbols: list[str] = []
    in_symbols = False
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line == "symbols:":
            in_symbols = True
            continue
        if line.endswith(":"):
            in_symbols = False
            continue
        if in_symbols and line.startswith("-"):
            symbol = line.removeprefix("-").strip().strip("'\"")
            if symbol:
                symbols.append(symbol.upper())
            continue
        if not in_symbols:
            symbol = line.strip("- ").strip("'\"")
            if symbol:
                symbols.append(symbol.upper())

    return _dedupe(symbols)


def _dedupe(symbols: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for symbol in symbols:
        if symbol in seen:
            continue
        seen.add(symbol)
        result.append(symbol)
    return result
