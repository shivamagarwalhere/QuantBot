# Setup Guide

This guide brings up `trade_commander` locally from a clean checkout. The app
is local-first: CSV plus SQLite is the guaranteed path. Optional Telegram,
dashboard auth, free data providers, and broker work are opt-in.

## 1. Prerequisites

- Python 3.11 or newer.
- PowerShell on Windows, or a POSIX shell on macOS/Linux.
- No paid market-data account is required.
- No OpenAI or LLM API key is required.
- No real broker account is required.

## 2. Create The Environment

Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

macOS/Linux:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

## 3. Configure Local Defaults

Copy `.env.example` to `.env` if you want a local reference file. The current
code reads environment variables directly, so set variables in your shell or
through your terminal profile as needed.

Important defaults:

- `TRADE_COMMANDER_DATABASE_URL=sqlite:///trade_commander.sqlite3`
- `TRADE_COMMANDER_DATA_DIR=sample_data`
- `TRADE_COMMANDER_BENCHMARK_SYMBOL=NIFTY`
- `TRADE_COMMANDER_EXTERNAL_DATA_ENABLED=false`
- `TRADE_COMMANDER_TELEGRAM_ENABLED=false`
- `ENABLE_REAL_BROKER=false`
- `ENABLE_LIVE_ORDERS=false`
- `REQUIRE_MANUAL_CONFIRMATION=true`

Never commit `.env`, broker credentials, Telegram tokens, API keys, or account
IDs.

## 4. Initialize SQLite

```bash
python -m trade_commander data init-db
```

This creates the local SQLite tables for assets, candles, decisions, tracking,
paper trades, paper broker state, and backtest rows.

## 5. Load Sample Data

```bash
python -m trade_commander data ingest-csv --symbol RELIANCE --interval 1d --file sample_data/reliance.csv
python -m trade_commander data ingest-csv --symbol NIFTY --interval 1d --file sample_data/nifty.csv
python -m trade_commander data show --symbol RELIANCE --interval 1d --limit 5
```

CSV input must contain:

```text
date, open, high, low, close, volume
```

A `symbol` column is optional. Rows are validated, sorted, de-duplicated, and
upserted into SQLite.

## 6. Check Core Analysis

```bash
python -m trade_commander indicators compute --symbol RELIANCE --interval 1d
python -m trade_commander regime show --benchmark NIFTY
python -m trade_commander regime relative-strength --symbol RELIANCE --benchmark NIFTY
python -m trade_commander strategies scan --symbol RELIANCE
python -m trade_commander decide --symbol RELIANCE
python -m trade_commander decide --symbol RELIANCE --capital 100000 --risk-pct 1
python -m trade_commander scan --symbols RELIANCE,NIFTY
```

These commands use only local SQLite candles. They do not call LLMs, paid data
providers, or brokers.

## 7. Risk Sizing

```bash
python -m trade_commander risk size --capital 100000 --risk-pct 1 --entry 2500 --stop 2450
```

Risk sizing rounds down to whole shares by default, caps by available capital,
and rejects unsafe inputs such as missing stops or invalid long/short stop
placement.

## 8. Save Signals And Track Paper Trades

```bash
python -m trade_commander scan --symbols RELIANCE,NIFTY --save
python -m trade_commander outcomes update
python -m trade_commander paper list
python -m trade_commander performance summary
```

To manually track a trade from a saved decision:

```bash
python -m trade_commander paper open --decision-id 1 --entry-price 2500 --quantity 10
python -m trade_commander paper update
python -m trade_commander paper close --trade-id 1 --exit-price 2600 --reason manual
```

The paper ledger is descriptive and local. It does not place orders.

## 9. Paper Broker

The broker-shaped interface is still simulated. Use it only for local paper
order lifecycle testing:

```bash
python -m trade_commander broker paper place --symbol RELIANCE --side BUY --qty 10 --price 2500
python -m trade_commander broker paper positions
python -m trade_commander broker paper orders
python -m trade_commander broker paper from-decision --decision-id 1 --qty 10
python -m trade_commander broker paper from-decision --decision-id 1 --qty 10 --confirm
```

`from-decision` shows a proposed paper order first. It places only a local
simulated order, and only with `--confirm`.

## 10. Backtesting

```bash
python -m trade_commander backtest --symbol RELIANCE --strategy breakout --start 2020-01-01 --end 2025-12-31
python -m trade_commander backtest --symbols RELIANCE,NIFTY --strategy all --start 2020-01-01
```

Reports are written under `TRADE_COMMANDER_BACKTEST_REPORT_DIR`, which defaults
to `reports/backtests`. Backtests use no-look-ahead entry rules: a signal on
bar N can enter only on bar N+1 or later.

## 11. Daily EOD Workflow

Edit `watchlist.yaml`, then run:

```bash
python -m trade_commander daily run
python -m trade_commander daily report --date 2026-06-14
```

The daily workflow loads the watchlist, uses existing local data when refresh
is unavailable, generates and saves decisions, updates outcomes and paper
trades, writes Markdown/CSV reports, and sends Telegram only if configured.

## 12. Dashboard

```bash
python -m trade_commander dashboard run
```

Open `http://127.0.0.1:8000`. To use another port:

```bash
python -m trade_commander dashboard run --port 8080
```

Optional basic auth is enabled only when both variables are set:

```bash
TRADE_COMMANDER_DASHBOARD_AUTH_USERNAME=your_user
TRADE_COMMANDER_DASHBOARD_AUTH_PASSWORD=your_password
```

The dashboard reads SQLite and generated reports. It must not duplicate trading
logic or call external services.

## 13. Telegram Bot

Telegram is optional and disabled by default:

```bash
TRADE_COMMANDER_TELEGRAM_ENABLED=true
TELEGRAM_BOT_TOKEN=your_token
TELEGRAM_ALLOWED_USER_IDS=123456789
python -m trade_commander telegram run
```

Supported commands include `/help`, `/scan`, `/decide RELIANCE`, `/risk ...`,
`/paper`, `/performance`, and `/regime`. Unauthorized users are rejected.

## 14. Optional Free Data Providers

CSV remains the primary path:

```bash
python -m trade_commander providers list
python -m trade_commander data fetch --provider yfinance --symbol RELIANCE.NS --start 2024-01-01 --end 2024-12-31 --interval 1d
```

Optional providers are best-effort. If a dependency is missing, startup still
works and the CLI prints a clear error. Manually inspect fetched data quality
before using it for scans, backtests, or paper-trade review.

## 15. Real Broker Safety Boundary

Phase 14 adds only a skeleton:

- `RealBrokerAdapter` imports no broker SDK.
- It makes no network calls.
- It stores no credentials.
- It places no real orders.
- It cannot initialize while `ENABLE_REAL_BROKER=false`.
- It rejects `place_order` while `ENABLE_LIVE_ORDERS=false`.
- It requires the exact phrase `I UNDERSTAND THIS IS A LIVE ORDER` when manual
  confirmation is enabled.
- Even after those gates, `place_order` raises `NotImplementedError`.

Future real adapter work must add SDK integration, dry-run support, credential
review, pre-trade checks, redaction tests, and manual confirmation tests in a
separate approved phase.

## 16. Quality Checks

Run these before trusting any local change:

```bash
pytest
ruff check .
python -m trade_commander --help
python -m trade_commander dashboard run --port 8000
```

## Troubleshooting

- Missing candles: run `data show` for the symbol and interval, then ingest CSV.
- `UNKNOWN` regime: ingest benchmark candles for `NIFTY` or set
  `TRADE_COMMANDER_BENCHMARK_SYMBOL`.
- Weak or empty decisions: check indicators, benchmark data, and risk-reward
  thresholds before changing strategy rules.
- Optional provider missing: install the provider dependency separately or use
  CSV ingestion.
- Dashboard port busy: rerun with `--port 8080`.
- Telegram unauthorized: verify `TELEGRAM_ALLOWED_USER_IDS`.
- Real broker blocked: this is expected. Phase 14 intentionally has no live
  execution path.
