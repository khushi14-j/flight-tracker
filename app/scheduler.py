from datetime import datetime, timedelta
from typing import Optional, Sequence

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from app.models import RouteQuery, Watch

VOLATILITY_THRESHOLD = 0.05  # 5% spread across recent prices
MAX_BACKOFF = timedelta(hours=24)


def base_interval(days_to_departure: int) -> timedelta:
    """Prices move most in the final weeks, so spend the API budget there."""
    if days_to_departure <= 3:
        return timedelta(hours=3)
    if days_to_departure <= 14:
        return timedelta(hours=6)
    if days_to_departure <= 60:
        return timedelta(hours=12)
    return timedelta(hours=24)


def volatility(recent_prices: Sequence[int]) -> float:
    if len(recent_prices) < 2:
        return 0.0
    lo, hi = min(recent_prices), max(recent_prices)
    return (hi - lo) / lo if lo > 0 else 0.0


def next_check_interval(days_to_departure: int, recent_prices: Sequence[int]) -> timedelta:
    interval = base_interval(days_to_departure)
    if volatility(recent_prices) > VOLATILITY_THRESHOLD:
        interval = interval / 2
    return interval


def failure_backoff(consecutive_failures: int) -> timedelta:
    n = max(consecutive_failures, 1)
    return min(timedelta(minutes=15) * (2 ** (n - 1)), MAX_BACKOFF)


def claim_next_due(session: Session, now: datetime) -> Optional[RouteQuery]:
    """Pick the most overdue route that someone still watches and hasn't departed.

    FOR UPDATE SKIP LOCKED lets several workers run against Postgres without picking the
    same route; SQLite ignores it (single writer anyway).
    """
    has_active_watch = exists().where(Watch.route_query_id == RouteQuery.id, Watch.active.is_(True))
    stmt = (
        select(RouteQuery)
        .where(RouteQuery.next_check_at <= now, RouteQuery.depart_date >= now.date(), has_active_watch)
        .order_by(RouteQuery.next_check_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    return session.scalar(stmt)
