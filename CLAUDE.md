# Flight Price Tracker

Read `docs/DESIGN.md` before changing behaviour. If a change contradicts a decision there, update the doc in the same change.

## Stack
- Python 3.9 (keep compatible: use `Optional`/`List`, not `X | None`)
- FastAPI + SQLAlchemy 2.0; SQLite for dev and tests, Postgres in production (`DATABASE_URL`)
- pytest

## Commands
- Setup: `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`
- Tests: `pytest -q`
- API: `uvicorn app.api:app --reload`
- Worker: `python -m app.run_worker` (`--once` for a single pass)

## Layout
- `app/models.py`: tables. `app/providers/`: `FlightProvider` interface + implementations
- `app/scheduler.py`: when to check. `app/worker.py`: check one route
- `app/alerts.py`: rule evaluation (outbox). `app/dispatcher.py`: send pending alerts
- `app/api.py`: HTTP endpoints

## Rules
- Money is always integer minor units (`price_minor`) + `currency`. Never floats.
- Datetimes are naive UTC via `app.timeutil.utcnow()`.
- Every provider call goes through the budget check in `app/budget.py`.
- New providers implement `FlightProvider` and get tests using recorded responses in `tests/fixtures/`, not live calls. Scrub API keys from fixtures.
- Never put API keys in exception messages or logs. httpx errors and httpx's own INFO logs include the full URL;
  `app/run_worker.py` keeps the httpx/httpcore loggers at WARNING. Keep it that way.
- Keep changes small and reviewable; add or adjust tests with each behaviour change.
- No scraping of airline or Google Flights pages.
