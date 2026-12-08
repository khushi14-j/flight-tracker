# Flight Price Tracker — Design Doc

## Problem
Flight prices change constantly. Travellers either check by hand every day or miss the drop.
This service watches routes for users and alerts them when a price meets their rule.

## Goals (v1)
- A user creates a **watch**: route + date + rule (e.g. "below ₹4,000" or "drops 15%").
- The system checks prices on a schedule, stores price history, and sends an alert.
- It runs within a **small paid API quota** (~100 calls/month on free tiers).

## Non-goals (v1)
- Booking, payments, seat maps.
- Flexible date ranges ("any weekend in Jan"). This is planned for v2 and expands into many route queries.
- Scraping airline or Google Flights pages (fragile, and against their terms of service).

## Key constraint: API budget
Flight price APIs are scarce now that the free Amadeus Self-Service tier shut down (July 2026).
Every design choice is judged by **useful alerts per API call**.

## Architecture
```
FastAPI (watches, history) ──► DB (SQLite dev / Postgres prod)
                                   ▲
worker loop ─► pick due route_query (FOR UPDATE SKIP LOCKED)
           ─► budget check (atomic UPDATE ... WHERE calls_used < budget)
           ─► FlightProvider.search()   [fake | serpapi (Google Flights)]
           ─► validate offers → store cheapest PricePoint
           ─► evaluate watches → insert Alert(status=pending)   (same transaction)
           ─► reschedule next_check_at (closer departure → more frequent)
dispatcher ─► send pending alerts → mark sent / retry / failed
```

## Decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| **Shared `route_query` across users**, keyed by `query_key` | 10 users watching DEL→BOM on 15 Jan cost 1 API call, not 10 | Watches can't have per-user search options beyond the key fields |
| `query_key` string column instead of a multi-column unique key | `return_date` is NULL for one-way trips, and SQL treats NULLs as distinct, so a composite unique key would allow duplicates | Key format must stay stable |
| **Postgres as the work queue** (`SKIP LOCKED`) instead of Redis | One fewer service; jobs are just rows with `next_check_at` | Fine to ~thousands of checks/min; revisit beyond that |
| **Adaptive scheduling**: interval shrinks as departure nears, and halves when prices are volatile | Prices move most in the final weeks; spend budget there | More complex than a fixed cron |
| **Outbox pattern for alerts**: the alert row is written in the same transaction as the price point, and sent later | A crash can never lose an alert that was decided | Delivery is **at-least-once**: a crash after send but before marking it sent re-sends. Can't get exactly-once with an external system like Telegram |
| **Re-arm rule**: alert again only if the price is lower than the last alerted price | Stops spam when the price sits below target for days | User isn't re-notified if the price rises and falls back to the same level |
| **Money stored as integer minor units** + currency code | No float rounding errors | Must format for display |
| **Plausibility check** before storing (price > 0, not <10% or >10x the recent median) | A parsing bug showing "₹1" must not alert anyone | A real extreme fare could be dropped (rare; logged) |
| Exponential backoff per route on provider failure | Failing calls don't burn the budget or hammer the API | Delayed data during outages |

## Fallback data source
Google Flights lists some flights **without a fare**. Real case: Air India Express IX 2361 BLR→GWL showed up
with no price, while Skyscanner priced it at ₹8,878. So a second provider (Air Scraper on RapidAPI,
Skyscanner data) is asked **only when the primary has no usable fare** for a route.

| Decision | Why | Cost |
|---|---|---|
| Fallback only on a gap, never in parallel | Its free plan is 20 requests/month vs 250 for SerpApi | Misses cases where Google has *a* fare but not the cheapest one |
| **Budget pacing**: gap between fallback calls = time left in month ÷ requests left (min 24h) | Spreads a tiny quota evenly instead of burning it in the first days | At most about one fallback check per route per day |
| Airport IDs cached in `place_ids` | Each lookup costs a request; looking up on every check would triple the cost | One-time lookup per airport |
| Accept `incomplete` search results | Follow-up polling calls would cost more quota | May miss some itineraries |
| `price_points.provider` records the source | Prices from different sources can differ; history stays explainable | — |

Rejected: scraping airline sites (terms of service, blocking, fragile); generic "web scraper" APIs (same problem).

## Deployment
GitHub Actions runs `python -m app.run_worker --once` every hour (`.github/workflows/check-prices.yml`) against
Neon serverless Postgres. Each run applies migrations (a no-op when current), checks due routes, sends pending alerts, and exits.

| Decision | Why | Cost |
|---|---|---|
| Scheduled job, not an always-on server | Routes are due every 3-24h; an always-on process would idle 99% of the time | Checks can start 5-15 min late (GitHub cron delay); hourly granularity |
| `concurrency: check-prices` | Two overlapping runs would share one budget and could double-alert | A slow run delays the next one |
| Neon serverless Postgres | Free tier, standard Postgres, `SKIP LOCKED` works | Cold start on first query; `pool_pre_ping` handles dropped connections |
| Alembic migrations run at startup | Schema always matches the code that's running | A bad migration blocks the worker (fails loudly, not silently) |

## Data model
```
route_queries (id, query_key UNIQUE, origin, dest, depart_date, return_date, cabin, adults,
               next_check_at, last_checked_at, consecutive_failures)
price_points  (id, route_query_id, price_minor, currency, airline, stops, offer_hash, provider, fetched_at)
               INDEX (route_query_id, fetched_at)
watches       (id, contact, route_query_id, rule_type, threshold, currency, active, created_at)
alerts        (id, watch_id, price_point_id, price_minor, status, attempts, created_at, sent_at)
               UNIQUE (watch_id, price_point_id)
api_usage     (id, provider, month, calls_used) UNIQUE (provider, month)
```

## Failure modes
| Failure | Handling |
|---|---|
| Provider timeout / 5xx | `consecutive_failures++`, backoff 15m·2ⁿ (max 24h) |
| Provider 429 | Same backoff; budget call still counted (conservative) |
| "No results" from provider | Treated as a valid empty answer, not a failure (no backoff) |
| Result missing a price | Skipped by the parser (seen in real SerpApi data) |
| Garbage price | Rejected by plausibility check, logged |
| Budget exhausted | Skip call, recheck in 6h; dashboard shows usage |
| Two workers grab the same route | `SKIP LOCKED` (Postgres) prevents it |
| Primary lists a flight without a fare | Paced fallback to Air Scraper (see above) |
| Fallback quota used up | Skipped until next month; primary keeps working |
| Notifier down | Alert stays `pending`, retried up to 5 times, then `failed` |
| Departure date passed | Route no longer selected |

## Metrics to report (README)
- API calls/month vs. naive "every route hourly"
- Calls saved by sharing route queries across users
- Fetch success rate, alert latency (price seen → alert sent)
- Buy-or-wait model accuracy vs. "always buy now" baseline (v2)

## Roadmap
1. ✅ Skeleton: models, fake provider, scheduler, alerts, API, tests
2. ✅ SerpApi (Google Flights) provider. Duffel was dropped: it needs a company registered in a supported country, and India isn't one
3. Telegram notifier
4. Next.js dashboard with price chart
5. Start collecting real data (do this early because history can't be backfilled)
6. Deal score, then buy-or-wait model; natural-language watch creation with an LLM
7. Deploy (Fly.io/Render + managed Postgres), metrics, README numbers
