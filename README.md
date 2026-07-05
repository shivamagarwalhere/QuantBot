# trade_commander

Personal quant-style trade commander for deterministic, rule-based trading
decisions.

The project is designed for end-of-day swing trading first, with Indian
equities as the default market. The asset model remains generic so other
markets and instruments can be added later. The bot should eventually scan
assets, compute technical indicators, generate actionable decisions, calculate
risk, backtest strategies, track paper trades, and send Telegram alerts.

The project is still manual-execution only. It does not place real orders.

## Principles

- Deterministic and rule-based.
- Local data first: CSV files and SQLite must work without external services.
- No LLM calls inside the trading application.
- No paid financial APIs or paid data providers required.
- Manual execution in v1.
- Modular, typed, and testable Python code.

## Requirements

- Python 3.11+
- FastAPI/Jinja2/Uvicorn for the local dashboard
- pytest
- ruff

## Install

For a full first-run walkthrough, see [docs/setup.md](docs/setup.md).

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install -e ".[dev]"
```

On macOS/Linux, activate with:

```bash
source .venv/bin/activate
```

## Usage

```bash
python -m trade_commander --help
python -m trade_commander version
python -m trade_commander data init-db
python -m trade_commander data ingest-csv --symbol RELIANCE --interval 1d --file sample_data/reliance.csv
python -m trade_commander providers list
python -m trade_commander data fetch --provider yfinance --symbol RELIANCE.NS --start 2024-01-01 --end 2024-12-31 --interval 1d
python -m trade_commander data show --symbol RELIANCE --interval 1d --limit 5
python -m trade_commander indicators compute --symbol RELIANCE --interval 1d
python -m trade_commander regime show --benchmark NIFTY
python -m trade_commander regime relative-strength --symbol RELIANCE --benchmark NIFTY
python -m trade_commander strategies scan --symbol RELIANCE
python -m trade_commander decide --symbol RELIANCE
python -m trade_commander decide --symbol RELIANCE --capital 100000 --risk-pct 1
python -m trade_commander scan --symbols RELIANCE,TCS,INFY,HDFCBANK
python -m trade_commander risk size --capital 100000 --risk-pct 1 --entry 2500 --stop 2450
python -m trade_commander scan --symbols RELIANCE,TCS,INFY --save
python -m trade_commander outcomes update
python -m trade_commander paper list
python -m trade_commander performance summary
python -m trade_commander telegram run
python -m trade_commander telegram daily-alert
python -m trade_commander daily run
python -m trade_commander daily report --date 2026-06-14
python -m trade_commander dashboard run
python -m trade_commander broker paper place --symbol RELIANCE --side BUY --qty 10 --price 2500
python -m trade_commander broker paper positions
python -m trade_commander broker paper orders
python -m trade_commander broker paper from-decision --decision-id 123 --qty 10 --confirm
```

## Checks

```bash
pytest
ruff check .
ruff format .
```

## Configuration

Configuration is read from environment variables and defaults to local-safe
settings:

- `TRADE_COMMANDER_ENV`: defaults to `local`.
- `TRADE_COMMANDER_DEFAULT_MARKET`: defaults to `IN_EQUITY`.
- `TRADE_COMMANDER_DATABASE_URL`: defaults to `sqlite:///trade_commander.sqlite3`.
- `TRADE_COMMANDER_DATA_DIR`: defaults to `sample_data`.
- `TRADE_COMMANDER_LOG_LEVEL`: defaults to `INFO`.
- `TRADE_COMMANDER_BENCHMARK_SYMBOL`: defaults to `NIFTY`.
- `TRADE_COMMANDER_REGIME_ATR_PCT_THRESHOLD`: defaults to `0.03`.
- `TRADE_COMMANDER_SHORTING_ENABLED`: defaults to `false`.
- `TRADE_COMMANDER_MIN_RISK_REWARD_TO_T1`: defaults to `1.5`.
- `TRADE_COMMANDER_SCORING_MAX_ATR_PCT`: defaults to `0.08`.
- `TRADE_COMMANDER_TOTAL_CAPITAL`: optional default capital for sizing.
- `TRADE_COMMANDER_RISK_PER_TRADE_PCT`: defaults to `1.0`.
- `TRADE_COMMANDER_MAX_RISK_PER_TRADE_AMOUNT`: optional absolute risk cap.
- `TRADE_COMMANDER_MAX_POSITIONS`: defaults to `5`.
- `TRADE_COMMANDER_MAX_SECTOR_EXPOSURE_PCT`: defaults to `25.0`.
- `TRADE_COMMANDER_MAX_TOTAL_OPEN_RISK_PCT`: defaults to `5.0`.
- `TRADE_COMMANDER_MAX_DAILY_LOSS_PCT`: defaults to `3.0`.
- `TRADE_COMMANDER_ALLOW_FRACTIONAL_QUANTITY`: defaults to `false`.
- `TRADE_COMMANDER_BROKERAGE_PER_ORDER`: defaults to `0.0`.
- `TRADE_COMMANDER_SLIPPAGE_PCT`: defaults to `0.0`.
- `TRADE_COMMANDER_TELEGRAM_ENABLED`: defaults to `false`.
- `TELEGRAM_BOT_TOKEN`: Telegram bot token for local bot runs.
- `TELEGRAM_ALLOWED_USER_IDS`: comma-separated Telegram user IDs allowed to use
  the bot.
- `TRADE_COMMANDER_WATCHLIST_FILE`: defaults to `watchlist.yaml`.
- `TRADE_COMMANDER_DAILY_REPORT_DIR`: defaults to `reports/daily`.
- `TRADE_COMMANDER_EXTERNAL_DATA_ENABLED`: defaults to `false`.
- `TRADE_COMMANDER_DASHBOARD_HOST`: defaults to `127.0.0.1`.
- `TRADE_COMMANDER_DASHBOARD_PORT`: defaults to `8000`.
- `TRADE_COMMANDER_DASHBOARD_AUTH_USERNAME`: optional basic auth username.
- `TRADE_COMMANDER_DASHBOARD_AUTH_PASSWORD`: optional basic auth password.
- `TRADE_COMMANDER_PROVIDER_MAX_RETRIES`: optional provider retry count,
  defaults to provider-specific behavior.
- `TRADE_COMMANDER_PROVIDER_RETRY_BACKOFF_SECONDS`: optional provider retry
  backoff, defaults to provider-specific behavior.
- `TRADE_COMMANDER_PAPER_BROKER_INITIAL_CASH`: defaults to `100000.0`.
- `TRADE_COMMANDER_BROKER_DECISION_MAX_AGE_DAYS`: defaults to `5`.
- `ENABLE_REAL_BROKER`: defaults to `false`; real adapter cannot initialize
  unless explicitly enabled for a future safety-reviewed implementation.
- `ENABLE_LIVE_ORDERS`: defaults to `false`; real order placement is rejected.
- `REQUIRE_MANUAL_CONFIRMATION`: defaults to `true`; future live orders must
  require an exact confirmation phrase.

See `.env.example` for a starter environment file.

## Planned Phases

1. Repository scaffold, standards, CLI, config, logging, and domain vocabulary.
2. Local CSV ingestion and SQLite storage.
3. Indicator calculations.
4. Rule-based strategy modules.
5. Signal scoring and opinionated trade decisions.
6. Risk management and position sizing.
7. Backtesting and reports.
8. Signal tracking and manual paper trading.
9. Telegram bot interface and daily alerts.
10. Daily EOD workflow scheduler and reports.
11. Local web dashboard.
12. Optional free data provider plugin architecture.
13. Broker abstraction and local PaperBroker.
14. Disabled-by-default real broker adapter skeleton.

## Phase 1 Data Layer

The data layer is local-first and currently supports OHLCV CSV ingestion into
SQLite. CSV files must include:

```text
date, open, high, low, close, volume
```

A `symbol` column is optional. When present, only rows matching the requested
symbol are ingested. Rows are validated, de-duplicated by
symbol/interval/timestamp, sorted by date, and then upserted into SQLite.

## Phase 2 Indicator Engine

The indicator engine reads candles from SQLite and computes deterministic
technical indicators with pandas/numpy, without TA-Lib:

- SMA and EMA.
- RSI.
- MACD line, signal line, and histogram.
- ATR.
- ADX with Wilder-style pandas `ewm` smoothing.
- Bollinger middle, upper, lower, and bandwidth.
- Rolling high and rolling low.
- Volume ratio.
- 1-day, 5-day, and 20-day returns.

This phase does not generate signals or trade decisions.

## Phase 3 Regime And Relative Strength

The regime engine reads benchmark candles from local SQLite and classifies the
market as `BULLISH`, `BEARISH`, `SIDEWAYS`, `VOLATILE`, or `UNKNOWN`.

Rules are deterministic:

- `BULLISH`: close > EMA20 > EMA50 and EMA50 slope is positive.
- `BEARISH`: close < EMA20 < EMA50 and EMA50 slope is negative.
- `SIDEWAYS`: price is near EMA20/EMA50 and trend strength is weak.
- `VOLATILE`: ATR percentage is above the configured threshold.
- `UNKNOWN`: missing or insufficient benchmark data.

Relative strength compares 20-session and 60-session asset returns against the
benchmark and returns a 0 to 100 score. This phase still does not generate trade
calls, signals, or position sizes.

## Phase 4 Strategy Detectors

The strategy layer emits structured setup candidates, not final trade decisions.
Each candidate includes a direction, trigger, stop, targets, invalidation price,
raw per-strategy score, reasons, warnings, and metadata.

Implemented detectors:

- `TrendContinuationLongStrategy`
- `BreakoutLongStrategy`
- `PullbackLongStrategy`
- `ReversalLongStrategy`
- `BreakdownShortOrAvoidStrategy`

Short breakdowns emit `AVOID` by default because shorting is disabled unless
`TRADE_COMMANDER_SHORTING_ENABLED=true`.

## Phase 5 Scoring And Final Decisions

The scoring engine resolves setup candidates into one deterministic decision per
asset:

- `STRONG_LONG`
- `LONG`
- `WATCH`
- `WAIT`
- `AVOID`
- `SHORT_CANDIDATE`
- `EXIT`

The final score is built from trend, momentum, volume, volatility, market
regime, relative strength, and risk-reward quality. Decisions include entry,
stop, targets, risk-reward, reasons, warnings, supporting setups, conflicting
setups, regime, and relative strength.

This phase still does not place orders or automate execution.

## Phase 6 Risk And Position Sizing

The risk engine sizes positions from capital, entry, stop, risk percentage, and
portfolio limits. It rejects unsafe setups such as missing stops, invalid stop
side, stops that are too close, invalid targets, duplicate exposure, max
positions, and portfolio risk limit breaches.

Sizing is strict:

- `quantity = max_risk_amount / abs(entry - stop)`.
- Quantity is rounded down to whole shares by default.
- Quantity is capped by available capital.
- Sideways, bearish, unknown, volatile, and high-ATR conditions reduce risk.
- `decide --capital ... --risk-pct ...` includes position sizing in the output
  when the final decision is actionable.

## Phase 10 Daily EOD Workflow

The daily workflow is a cron-friendly command that runs the local end-of-day
routine from one place:

```bash
python -m trade_commander daily run
python -m trade_commander daily report --date 2026-06-14
```

It loads `watchlist.yaml`, performs a best-effort data refresh hook, uses
existing SQLite candles when refresh is unavailable, generates and saves
decisions, updates signal outcomes, updates paper trades, writes Markdown and
CSV reports, and sends a Telegram summary when Telegram credentials are
configured.

The workflow is still manual-execution only. It does not place broker orders,
does not call LLMs, and does not require paid market data.

## Phase 11 Local Dashboard

The dashboard is a local FastAPI/Jinja2 interface over SQLite and generated
reports:

```bash
python -m trade_commander dashboard run
python -m trade_commander dashboard run --port 8080
```

Pages include home, decisions, asset detail, paper trades, backtests, and a
risk sizing calculator. The dashboard reads saved decisions, candles, paper
trades, and backtest rows/reports; it does not implement separate trading
logic or call external services.

By default it binds to `127.0.0.1:8000`. Optional basic auth is enabled only
when both `TRADE_COMMANDER_DASHBOARD_AUTH_USERNAME` and
`TRADE_COMMANDER_DASHBOARD_AUTH_PASSWORD` are set.

## Phase 12 Optional Provider Registry

CSV remains the primary guaranteed data path. Optional providers are
best-effort adapters that can be installed and used separately:

```bash
python -m trade_commander providers list
python -m trade_commander data fetch --provider yfinance --symbol RELIANCE.NS --start 2024-01-01 --end 2024-12-31 --interval 1d
```

The registry records provider name, class, required environment variables,
supported intervals, supported markets, optional imports, and price adjustment
labeling. If an optional dependency such as `yfinance` is not installed, app
startup still works and `data fetch` returns a clear error.

Provider candles are validated with the same OHLCV rules as CSV ingestion,
then de-duplicated and sorted before SQLite upsert. Free provider data can be
delayed, incomplete, adjusted differently, or symbol-format dependent, so data
quality must be manually checked before trusting any scan or backtest.

## Phase 13 Paper Broker

The broker package defines a future-safe broker interface and implements only a
local SQLite `PaperBroker`. There is no enabled real broker integration, no
credential storage, and no live order placement.

```bash
python -m trade_commander broker paper place --symbol RELIANCE --side BUY --qty 10 --price 2500
python -m trade_commander broker paper positions
python -m trade_commander broker paper orders
python -m trade_commander broker paper from-decision --decision-id 123 --qty 10
python -m trade_commander broker paper from-decision --decision-id 123 --qty 10 --confirm
```

`from-decision` prints a proposed order first. It places the local paper order
only when `--confirm` is supplied.

Pre-trade checks run inside `PaperBroker.place_order`, not just in the CLI.
Checks include cash/position size, daily loss, known open risk, duplicate
symbol exposure warnings, and stale decision rejection. Orders that fail safety
checks are persisted with `REJECTED` status for auditability.

## Phase 14 Real Broker Skeleton

`trade_commander.broker.real_adapter.RealBrokerAdapter` is a safe placeholder
for a future broker integration. It imports no broker SDK, makes no network
calls, and places no orders.

Safety defaults:

- `ENABLE_REAL_BROKER=false`: the adapter cannot initialize.
- `ENABLE_LIVE_ORDERS=false`: `place_order` rejects before any live path.
- `REQUIRE_MANUAL_CONFIRMATION=true`: future live placement must require the
  exact phrase `I UNDERSTAND THIS IS A LIVE ORDER`.

Even with all flags enabled and the exact phrase supplied, order placement still
raises `NotImplementedError` because no real broker implementation exists in
this phase. Credentials must stay outside the repo in local environment
variables or a secret manager; never commit broker credentials.
