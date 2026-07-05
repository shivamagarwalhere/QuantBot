# AGENTS.md

This repository contains `trade_commander`, a personal, deterministic,
rule-based trading decision engine.

## Repo Layout

- `trade_commander/`: application package.
- `trade_commander/cli.py`: command-line interface.
- `trade_commander/config.py`: central environment configuration.
- `trade_commander/logging_config.py`: logging setup.
- `trade_commander/domain/`: core domain models and value objects.
- `trade_commander/data/`: local CSV and future free data adapters.
- `trade_commander/indicators/`: technical indicators.
- `trade_commander/regime/`: market regime and relative strength engine.
- `trade_commander/strategies/`: deterministic strategy rules.
- `trade_commander/scoring/`: signal scoring and ranking.
- `trade_commander/risk/`: risk rules and position sizing.
- `trade_commander/backtesting/`: backtest engine and reports.
- `trade_commander/broker/`: broker interfaces, local-only PaperBroker, and
  disabled real-broker skeleton.
- `trade_commander/tracking/`: saved decisions, signal outcomes, and paper trades.
- `trade_commander/storage/`: SQLite-first persistence.
- `trade_commander/bot/`: Telegram command handling and alert interface.
- `trade_commander/daily/`: EOD workflow orchestration and daily reports.
- `trade_commander/dashboard/`: local FastAPI dashboard and templates.
- `trade_commander/reports/`: report generation.
- `tests/`: pytest suite.
- `sample_data/`: local sample CSV inputs.
- `docs/`: architecture and design notes.

## Commands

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
python -m trade_commander scan --symbols RELIANCE,TCS,INFY,HDFCBANK
python -m trade_commander risk size --capital 100000 --risk-pct 1 --entry 2500 --stop 2450
python -m trade_commander scan --symbols RELIANCE,TCS,INFY --save
python -m trade_commander outcomes update
python -m trade_commander paper open --decision-id 123 --entry-price 2500 --quantity 10
python -m trade_commander paper update
python -m trade_commander paper list
python -m trade_commander paper close --trade-id 5 --exit-price 2600 --reason manual
python -m trade_commander performance summary
python -m trade_commander telegram run
python -m trade_commander telegram daily-alert
python -m trade_commander daily run
python -m trade_commander daily report --date 2026-06-14
python -m trade_commander dashboard run
python -m trade_commander broker paper place --symbol RELIANCE --side BUY --qty 10 --price 2500
python -m trade_commander broker paper positions
python -m trade_commander broker paper orders
pytest
ruff check .
ruff format .
```

## Coding Conventions

- Python 3.11+.
- Use type hints for all public functions, dataclasses, and module boundaries.
- Prefer small, testable modules over large procedural scripts.
- Keep business rules deterministic and explainable.
- Use `Decimal` for prices, risk, and money-sensitive values.
- Keep CSV/local data workflows first-class.
- Use SQLite first, while keeping storage boundaries compatible with future
  PostgreSQL support.
- Do not implement live order execution without a separate approved phase.
- Keep real broker adapters disabled by default and free of SDK/network calls
  until an explicit future phase implements and reviews them.

## Hard Rules

- The trading application must not call any LLM or OpenAI API.
- The trading application must not require paid financial APIs or paid data
  providers.
- Every new feature must include focused tests.
- Do not add trading strategy logic without an explicit phase/task for it.
- Do not add real order placement in this repository phase.
- Do not store real broker credentials.
- Do not log broker credential values or commit local `.env` files.
- Do not enable `ENABLE_REAL_BROKER` or `ENABLE_LIVE_ORDERS` by default.

## Definition of Done

- The requested behavior is implemented and documented.
- Tests are added or updated for the change.
- `pytest` passes.
- `ruff check .` passes.
- The CLI still runs locally.
- No LLM calls, paid API dependencies, or live trading execution were added.
- Real broker safety flags remain off by default when broker-related code is
  touched.
