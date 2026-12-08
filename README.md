# Flight Price Tracker

Watch flight routes and get alerted when prices drop. It's built to work within a **tight flight-API quota** (~100 calls/month).

> Status: fake and SerpApi (Google Flights) providers, scheduler, alerts, API and tests work end to end.
> Next: Telegram alerts, dashboard. See [docs/DESIGN.md](docs/DESIGN.md).

## Highlights
- **Shared route queries**: users watching the same flight share one API call.
- **Adaptive scheduling**: checks more often near departure and when prices are volatile.
- **Atomic monthly budget**, safe with several workers.
- **Outbox alerts**: no lost alerts; at-least-once delivery; no spam (re-alerts only on a new low).
- **Plausibility checks**: provider glitches ("₹1 flight") never reach users.
- **Pluggable providers** behind a `FlightProvider` interface.
- **Fallback data source**: when Google lists a flight without a fare, a Skyscanner-based API fills the gap, paced to fit a 20-request/month quota.

## Run locally
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pytest -q

uvicorn app.api:app --reload            # API at http://localhost:8000/docs
python -m app.run_worker                # worker loop (fake provider by default)
```

For real prices, copy `.env.example` to `.env`, add `SERPAPI_API_KEY`, and set `FLIGHT_PROVIDER=serpapi`.
Set `MONTHLY_API_BUDGET` to your plan's monthly search limit.

Create a watch (threshold in paise: 400000 = ₹4,000):
```bash
curl -X POST localhost:8000/watches -H 'content-type: application/json' \
  -d '{"origin":"DEL","dest":"BOM","depart_date":"2027-01-15","contact":"tg:123456789","rule_type":"below","threshold":400000}'
```

## Deployment (free)
- Hourly worker on **GitHub Actions** (`.github/workflows/check-prices.yml`); tests run on every push.
- **Neon** serverless Postgres; schema managed by **Alembic**.
- Repository secrets: `DATABASE_URL`, `SERPAPI_API_KEY`, `TELEGRAM_BOT_TOKEN`, and optionally `RAPIDAPI_KEY` (fallback).

Manage watches against any database:
```bash
python -m app.manage add-watch DEL GWL 2026-12-31 --below 9000 --direct --contact tg:<chat_id>
python -m app.manage list-watches
python -m app.manage status
USE_PROD_DB=1 python -m app.manage list-watches   # same, against the online database
```

## Results
_To fill in once real data is flowing: API calls saved, alert latency, fetch success rate._
