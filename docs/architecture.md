# Architecture

`trade_commander` is a deterministic, rule-based trading decision engine for
personal use. Version 1 targets end-of-day swing trading for Indian equities,
while keeping the domain model generic enough for other asset classes later.

The application must work from local CSV files and SQLite even when external
providers are unavailable. Paid financial APIs and LLM calls are not part of
the trading application.

## Module Boundaries

- `trade_commander.config`: central environment-based configuration with safe
  local defaults.
- `trade_commander.logging_config`: process-wide logging setup.
- `trade_commander.cli`: command-line entry point and future operator commands.
- `trade_commander.domain`: shared domain models such as assets, candles,
  signals, decisions, and position sizing.
- `trade_commander.data`: CSV and provider adapters. CSV/local data must remain
  first-class.
- `trade_commander.data.registry`: optional free-provider registry and
  dependency-safe provider factories.
- `trade_commander.indicators`: deterministic technical indicator calculations.
- `trade_commander.regime`: market regime classification and benchmark-relative
  strength scoring.
- `trade_commander.strategies`: rule-based strategy modules.
- `trade_commander.scoring`: final deterministic scoring and decision
  resolution across setup candidates.
- `trade_commander.risk`: position sizing, stops, exposure limits, and kill
  switches.
- `trade_commander.backtesting`: historical simulation and performance reports.
- `trade_commander.broker`: broker interface, order models, safety checks, the
  local SQLite PaperBroker, and a disabled real-broker skeleton.
- `trade_commander.tracking`: saved decision snapshots, forward signal outcomes,
  paper trading ledger, and performance summaries.
- `trade_commander.storage`: SQLite repositories and migration-friendly storage
  boundaries.
- `trade_commander.bot`: Telegram command handling, authorization, formatting,
  and Bot API polling.
- `trade_commander.daily`: cron-friendly EOD orchestration, daily reports, and
  optional Telegram summaries.
- `trade_commander.dashboard`: local FastAPI/Jinja2 dashboard for reviewing
  stored decisions, candles, paper trades, risk sizing, and backtest reports.
- `trade_commander.reports`: CLI, file, and later dashboard reporting outputs.

## Data Flow

1. Load configuration.
2. Read local CSV data or a permitted free provider adapter.
3. Normalize data into domain models.
4. Compute indicators.
5. Run deterministic strategy rules.
6. Score and filter trade decisions.
7. Apply risk constraints.
8. Persist decisions, outcomes, paper trades, and backtest results to SQLite.
9. Run daily EOD orchestration for watchlists when requested.
10. Optionally fetch candles from registered free providers when installed.
11. Optionally place local-only PaperBroker orders after safety checks.
12. Keep any real-broker adapter disabled until a separate implementation
    phase.
13. Present CLI reports, local dashboard pages, or optional alerts.

Phase 0 established the package structure, CLI, configuration, logging, domain
vocabulary, and standards. Phase 1 adds local CSV OHLCV ingestion and SQLite
storage. Phase 2 adds deterministic technical indicators. Phase 3 adds market
regime and relative strength analysis. Phase 4 adds deterministic strategy setup
detectors. Phase 5 adds final per-asset scoring and decision resolution. Phase 6
adds risk-aware position sizing. Phase 7 adds historical backtesting. It
intentionally does not implement alerts, automated execution, or live order
placement. Phase 8 adds signal tracking and a manual paper trading ledger.
Phase 9 adds Telegram as a thin interface over the existing deterministic
services. Phase 10 adds a daily EOD workflow that ties watchlist scans,
tracking updates, reports, and optional Telegram summaries into one
cron-friendly command. Phase 11 adds a local-only web dashboard for visual
review of stored data and reports. Phase 12 adds an optional provider registry
so free external adapters can be used without weakening the CSV/SQLite default
path. Phase 13 adds a broker abstraction and local PaperBroker while still
forbidding live order placement. Phase 14 adds a disabled-by-default
`RealBrokerAdapter` skeleton that defines future safety boundaries without
importing broker SDKs, storing credentials, making network calls, or placing
real orders.

## Indicator Pipeline

The indicator pipeline lives in `trade_commander.indicators.pipeline`. It loads
chronological candles from SQLite, converts them into a pandas DataFrame, and
appends indicator columns. Calculations live in
`trade_commander.indicators.calculations` and are pure functions over pandas
series.

`IndicatorFrame` columns:

- Base: `timestamp`, `symbol`, `interval`, `open`, `high`, `low`, `close`,
  `volume`, `source`.
- Indicators: `sma_20`, `ema_20`, `rsi_14`, `macd_line`, `signal_line`,
  `histogram`, `atr_14`, `adx_14`, `plus_di_14`, `minus_di_14`,
  `bb_middle_20`, `bb_upper_20`, `bb_lower_20`, `bb_bandwidth_20`,
  `rolling_high_20`, `rolling_low_20`, `volume_ratio_20`, `return_1d`,
  `return_5d`, `return_20d`.

ADX uses a Wilder-style pandas `ewm` smoothing implementation. It is designed to
be deterministic and dependency-light; early-period values may differ slightly
from TA-Lib because libraries seed the first smoothed value differently.

## Provider Registry

CSV/local data remains the primary and guaranteed ingestion path. The provider
registry in `trade_commander.data.registry` adds best-effort external provider
metadata without making app startup depend on any external provider package.

Each registration records:

- Provider name.
- Provider class.
- Required environment variables.
- Optional import dependencies.
- Supported intervals.
- Supported markets.
- Price adjustment labeling.
- Human-readable notes.

`providers list` shows the registry and whether optional dependencies are
available. `data fetch --provider ...` instantiates a provider only when the
requested adapter is usable. If a dependency such as `yfinance` is missing, the
CLI returns a clear error and the rest of the app continues to work.

Provider fetches must pass through `fetch_candles_from_provider`, which
validates OHLCV candles with the same rules as CSV ingestion, de-duplicates by
symbol/interval/timestamp, and sorts before SQLite upsert. Optional providers
must not silently mix adjusted and unadjusted prices; the built-in yfinance
adapter requests unadjusted OHLCV and labels stored candles with
`yfinance_unadjusted`.

Free providers are not authoritative. Data can be delayed, incomplete,
adjusted differently, rate-limited, or symbol-format dependent. Users must
manually inspect provider data quality before using it for scans, backtests, or
paper-trade review.

## Regime Pipeline

The regime engine lives in `trade_commander.regime.engine`. It uses local SQLite
candles only and does not call external providers. The default benchmark is
`NIFTY`, configurable with `TRADE_COMMANDER_BENCHMARK_SYMBOL`.

Regime detection computes EMA20, EMA50, EMA50 slope, ATR percentage, and ADX for
the benchmark:

- `BULLISH`: close > EMA20 > EMA50 and EMA50 slope is positive.
- `BEARISH`: close < EMA20 < EMA50 and EMA50 slope is negative.
- `SIDEWAYS`: price is near key EMAs and trend strength is weak.
- `VOLATILE`: ATR percentage exceeds
  `TRADE_COMMANDER_REGIME_ATR_PCT_THRESHOLD`.
- `UNKNOWN`: benchmark data is missing or there is insufficient history.

Relative strength compares asset returns over 20 and 60 overlapping sessions
against the benchmark and maps combined outperformance to a 0 to 100 score. This
output is informational for later scoring and risk modules; it is not a trade
signal.

## Strategy Detector Pipeline

The strategy interface lives in `trade_commander.strategies.base`. Each detector
implements:

```python
detect(symbol, candles_with_indicators, regime_context) -> list[SetupCandidate]
```

Strategy detectors consume an indicator DataFrame and optional market regime
context. The helper in `trade_commander.strategies.pipeline` augments the Phase 2
indicator frame with strategy-specific columns such as EMA50, EMA200, EMA50
slope, prior rolling highs/lows, ATR percentage, and MACD histogram change.

Implemented setup detectors:

- Trend continuation long.
- Breakout long.
- Pullback long.
- High-risk reversal long.
- Breakdown short or avoid-long.

These detectors produce explainable `SetupCandidate` objects only. They do not
merge candidates into a final score, decide position size, or place orders.

## Decision Pipeline

The decision engine lives in `trade_commander.scoring.engine`. It consumes setup
candidates, the latest strategy indicator frame, market regime, and relative
strength. It emits one `TradeDecision` per asset.

Score weights:

- Trend: 30 points.
- Momentum: 20 points.
- Volume: 15 points.
- Volatility: 10 points.
- Market regime: 10 points.
- Relative strength: 10 points.
- Risk-reward quality: 5 points.

The resolver enforces deterministic guardrails:

- No `LONG` in a `BEARISH` regime unless a high-scoring reversal qualifies.
- No `LONG` when risk-reward to target 1 is below the configured minimum.
- RSI above 75 is penalized unless breakout volume is very strong.
- High ATR percentage is penalized.
- Strong bearish breakdown candidates can override weak bullish setups.
- Short candidates require `TRADE_COMMANDER_SHORTING_ENABLED=true`; otherwise
  bearish breakdowns resolve to `AVOID`.

## Risk Pipeline

The risk engine lives in `trade_commander.risk.engine`. It can size a manual
entry/stop pair or attach sizing to an actionable `TradeDecision`.

Risk inputs:

- Total capital.
- Risk per trade percentage.
- Optional max risk per trade amount.
- Max positions.
- Sector exposure limit.
- Total open risk limit.
- Daily loss limit.
- Whole-share or fractional sizing.
- Optional brokerage and slippage assumptions.

Risk guardrails:

- Missing entry or stop rejects the trade.
- Long stops must be below entry; short stops must be above entry.
- Stops that are too close are rejected.
- Long targets must be above entry; short targets must be below entry.
- Position size is capped by available capital.
- Portfolio-level duplicate symbol, max position, total open risk, sector, and
  daily loss checks can reject trades.

Regime and volatility adjust risk before sizing: sideways and volatile markets
reduce risk, bearish regimes heavily reduce long exposure, unknown regimes are
treated cautiously, and high ATR percentage halves risk again.

## Broker Abstraction And PaperBroker

The broker package lives in `trade_commander.broker`. It defines the broker
interface needed for a future manual-confirmed execution workflow:

- `get_positions()`
- `get_cash()`
- `place_order(order)`
- `cancel_order(order_id)`
- `get_order_status(order_id)`

Phase 13 implements only `PaperBroker`. It stores simulated orders, fills,
positions, and account cash in local SQLite. It supports market, limit, and
stop-loss order types conceptually, but all fills are still simulated from an
explicitly supplied fill price. It never sends orders to a real broker.

PaperBroker safety:

- `PaperBroker.place_order` always runs pre-trade checks before any fill.
- Cash and position-size checks reject oversized orders.
- Daily loss checks use same-day realized paper-broker losses.
- Known open risk is checked against `TRADE_COMMANDER_MAX_TOTAL_OPEN_RISK_PCT`
  when stops are available.
- Missing stops produce open-risk warnings instead of silently pretending risk
  is known.
- Duplicate symbol exposure produces a warning.
- Saved decisions older than
  `TRADE_COMMANDER_BROKER_DECISION_MAX_AGE_DAYS` are rejected.

`broker paper from-decision` converts a saved decision into a proposed local
paper order. It prints the proposal and safety check first; the order is placed
only when the user supplies `--confirm`. Failed safety checks are persisted as
`REJECTED` paper broker orders so the audit trail remains visible.

This PaperBroker is separate from the Phase 8 `paper_trades` ledger. The ledger
tracks manual trade outcomes linked to decisions; the PaperBroker prepares a
future broker-shaped interface while staying fully local and simulated.

## Real Broker Adapter Skeleton

Phase 14 introduces `trade_commander.broker.real_adapter.RealBrokerAdapter` as
a deliberately inert placeholder. It conforms to the broker-shaped interface
but every live broker method either rejects on safety configuration or raises
`NotImplementedError`.

Default safety flags:

- `ENABLE_REAL_BROKER=false`: initialization fails with
  `RealBrokerDisabledError`.
- `ENABLE_LIVE_ORDERS=false`: `place_order` raises
  `LiveOrderRejectedError`.
- `REQUIRE_MANUAL_CONFIRMATION=true`: future live order placement must require
  the exact confirmation phrase `I UNDERSTAND THIS IS A LIVE ORDER`.

Even when the real broker flag, live-order flag, and confirmation phrase are
all present, `place_order` still raises `NotImplementedError` in this phase.
There is no broker SDK import, network transport, or credential persistence.

Future adapter implementation rules:

- Implement one broker at a time behind the existing `Broker` interface.
- Keep provider SDK imports inside the real adapter module so app startup does
  not depend on optional broker packages.
- Run pre-trade checks before every placement path: max daily loss, max open
  risk, duplicate exposure, position size, stale decision, stop validity,
  account cash, and manual confirmation.
- Keep `ENABLE_REAL_BROKER`, `ENABLE_LIVE_ORDERS`, and explicit manual
  confirmation as separate gates.
- Add a dry-run mode and paper-parity tests before any live transport code.
- Write focused tests for all rejection paths and every order status transition.

Credential handling rules:

- Do not commit credentials, local `.env` files, access tokens, refresh tokens,
  client secrets, API keys, or account IDs.
- Read credentials only from environment variables or an external secret
  manager selected by the user.
- Log credential names only when needed; never log credential values.
- Redact credentials from errors, `repr`, reports, dashboard pages, Telegram
  messages, and test fixtures.
- Do not persist broker credentials in SQLite.

## Backtesting Pipeline

The backtesting engine lives in `trade_commander.backtesting.engine`. It loads
historical candles from SQLite, computes the same indicator/strategy frame used
by live scanning, and evaluates selected strategy detectors one strategy at a
time.

No-look-ahead rules:

- A setup detected on bar N is considered known only after bar N closes.
- Entries are allowed only from bar N+1 onward.
- Strategy detectors receive only the DataFrame slice available through the
  signal bar.

Supported entry assumptions:

- `next_open`: enter on the next candle open after the signal.
- `trigger_price`: enter only if a later candle trades through the setup
  trigger, expiring after the configured max entry wait bars.

Exit assumptions:

- Stop-loss.
- Target 1.
- Target 2.
- Close-based invalidation.
- Time exit after the configured max holding bars.
- End-of-data exit when the test range ends first.

OHLCV data does not reveal intrabar order. If a stop and target are both touched
inside the same bar, the simulator uses the conservative stop-first assumption.
Slippage and transaction costs are fixed configurable assumptions. Taxes,
liquidity, market impact, short borrow costs, corporate actions, and data
quality defects are not modeled.

Backtests write completed trades to SQLite and generate CSV plus Markdown
reports. Metrics include total trades, win rate, average win/loss, expectancy,
profit factor, max drawdown, average holding period, best/worst trade, and
return on capital.

## Signal Tracking And Paper Trading

The tracking engine lives in `trade_commander.tracking`. It persists immutable
decision snapshots, calculates forward outcomes as new local candles arrive,
and tracks manual paper trades linked to saved decisions.

Decision tracking:

- `scan --save` stores each final `TradeDecision` as a snapshot in SQLite.
- Key decision fields are stored as columns for filtering.
- The complete decision is also stored as JSON so later code changes do not
  rewrite the historical signal context.

Outcome tracking:

- `outcomes update` reads saved decisions and local SQLite candles only.
- Outcomes use candles after the decision `as_of_date`; the signal candle itself
  is never used as a future result.
- The default forward window is 10 bars, with 1-day, 5-day, and 10-day close
  outcomes plus max favorable/adverse excursion.
- Target, stop, and invalidation flags are deterministic OHLCV checks.

Paper trading:

- Paper trades are manual records linked to a saved decision.
- `paper open` creates an `OPEN` ledger row; it does not place an order.
- `paper update` checks local candles after the entry date and closes trades
  when stop or targets are touched.
- `paper close` records a manual exit and calculates realized PnL and R.
- Same-bar stop/target conflicts use conservative stop-first behavior.

Performance summaries group tracked signals by strategy, score bucket, and
symbol. Strategy rows include 10-bar outcome win rate and average realized R
from closed paper trades when available. These summaries remain descriptive and
do not train ML models or call LLMs.

## Telegram Interface

The Telegram layer lives in `trade_commander.bot`. It is intentionally thin:
authorization, command parsing, concise message formatting, and Bot API
transport. It calls shared service functions from `trade_commander.services`
for decisions, scans, risk sizing, regime, and performance. It does not
duplicate strategy, scoring, or risk logic.

Configuration:

- `TELEGRAM_BOT_TOKEN`: bot token from Telegram.
- `TELEGRAM_ALLOWED_USER_IDS`: comma-separated allowlist of Telegram user IDs.
- `TRADE_COMMANDER_WATCHLIST_FILE`: path to a small `watchlist.yaml` file.

Supported commands:

- `/help`
- `/scan`
- `/scan RELIANCE,TCS,INFY`
- `/decide RELIANCE`
- `/risk capital=100000 risk=1 entry=2500 stop=2450`
- `/paper`
- `/performance`
- `/regime`

Unauthorized users receive an unauthorized response and cannot run commands.
The local polling runner uses Telegram's free Bot API over HTTPS with the
standard library. It does not call LLMs, paid market APIs, or brokers. Daily
alerts can be triggered with `telegram daily-alert` from an external scheduler
after market close; the app itself does not place trades or run hidden
automation.

## Daily EOD Workflow

The daily workflow lives in `trade_commander.daily`. It is an orchestration
layer over existing deterministic services, not a new strategy or scoring
engine.

`daily run` performs the repeatable after-market routine:

1. Load symbols from `watchlist.yaml`.
2. Run a best-effort data refresh hook.
3. Continue with existing SQLite candles if refresh is unavailable.
4. Compute local indicator inputs and market regime.
5. Generate ranked decisions for the watchlist.
6. Save decision snapshots.
7. Update signal outcomes and open paper trades.
8. Write Markdown and CSV daily reports.
9. Send a Telegram summary when Telegram is configured.

Reports are written under `TRADE_COMMANDER_DAILY_REPORT_DIR`, which defaults to
`reports/daily`. `daily report --date YYYY-MM-DD` reads the stored Markdown
report for a previous run.

The default data refresher intentionally does not call an external provider.
Future free-provider adapters can implement the same refresh hook, but missing
or failing refresh must not stop the local workflow. The workflow never places
orders and remains manual-execution only.

## Local Dashboard

The dashboard lives in `trade_commander.dashboard` and runs with:

```bash
python -m trade_commander dashboard run
```

It is local-first and binds to `TRADE_COMMANDER_DASHBOARD_HOST`, defaulting to
`127.0.0.1`. The default port is `TRADE_COMMANDER_DASHBOARD_PORT`, defaulting
to `8000`. Basic auth is optional and enabled only when both
`TRADE_COMMANDER_DASHBOARD_AUTH_USERNAME` and
`TRADE_COMMANDER_DASHBOARD_AUTH_PASSWORD` are configured.

Dashboard pages:

- Home: latest market regime and saved-decision summary.
- Decisions: saved decision table with filters for decision, symbol, score,
  and strategy.
- Asset detail: latest candles, strategy indicator rows, latest decision,
  historical decisions, and a simple local SVG price chart.
- Paper trades: open/closed/cancelled paper trades and PnL summary.
- Backtests: stored backtest run summaries, generated report files, and a
  simple equity curve.
- Risk: position size calculator powered by `trade_commander.services`.

The dashboard calls existing service/storage layers for regime, indicators,
risk, paper trades, backtest rows, and saved decisions. It must not duplicate
strategy, scoring, risk, data provider, broker, LLM, or paid API logic.

## Storage Direction

SQLite is the first persistence layer because it is simple, local, and reliable
for personal use. Repository interfaces should avoid SQLite-specific leakage so
future PostgreSQL support can be added without redesigning domain modules.

Current tables:

- `assets`: asset metadata keyed by symbol.
- `candles`: OHLCV rows keyed by symbol, interval, and timestamp.
- `backtest_trades`: completed simulated trades keyed by generated run ID.
- `decisions`: saved final decision snapshots keyed by ID.
- `signal_outcomes`: forward outcomes keyed by decision ID.
- `paper_trades`: manual paper ledger entries keyed by ID.
- `paper_broker_account`: local simulated broker cash.
- `paper_broker_orders`: local simulated broker order lifecycle.
- `paper_broker_fills`: local simulated broker fills.
- `paper_broker_positions`: local simulated broker positions.

There are no real broker credential tables.

Candles are upserted on `(symbol, interval, timestamp)` so repeated ingestion of
the same file does not create duplicates.

## Execution Direction

Execution is manual in v1. The application may recommend actions such as
`LONG`, `SHORT CANDIDATE`, `EXIT`, `WAIT`, or `AVOID`, but it must not place
real orders. The PaperBroker places only local simulated orders. Any future
real broker implementation or automation requires paper trading, explicit kill
switches, manual confirmation, credential review, dry-run testing, and a
separate approved phase. The current `RealBrokerAdapter` is only a safety
skeleton and has no live execution path.
