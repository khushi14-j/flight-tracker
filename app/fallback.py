"""Second data source, asked only when the primary has no usable fare for a route.

The fallback's quota is tiny (Air Scraper free plan: 20 requests/month), so calls are
paced: the gap between fallback checks of a route is the time left in the month
divided by the requests left, but never less than MIN_INTERVAL.
"""
from datetime import datetime, timedelta
from typing import Callable, Optional

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import budget
from app.models import PlaceId, RouteQuery
from app.providers.airscraper import AirScraperProvider
from app.providers.base import FlightProvider

MIN_INTERVAL = timedelta(hours=24)


def start_of_next_month(now: datetime) -> datetime:
    first = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return (first + timedelta(days=32)).replace(day=1)


def paced_interval(now: datetime, used: int, monthly_budget: int, min_interval: timedelta = MIN_INTERVAL) -> Optional[timedelta]:
    """Spread the remaining requests evenly over the rest of the month. None = none left."""
    remaining = monthly_budget - used
    if remaining <= 0:
        return None
    return max(min_interval, (start_of_next_month(now) - now) / remaining)


class Fallback:
    def __init__(self, name: str, monthly_budget: int, make: Callable[[Session, datetime], FlightProvider]):
        self.name = name
        self.monthly_budget = monthly_budget
        self._make = make

    def due(self, session: Session, rq: RouteQuery, now: datetime) -> bool:
        interval = paced_interval(now, budget.usage(session, self.name, now), self.monthly_budget)
        if interval is None:
            return False
        return rq.last_fallback_at is None or now - rq.last_fallback_at >= interval

    def provider(self, session: Session, now: datetime) -> FlightProvider:
        return self._make(session, now)


def airscraper_fallback(api_key: str, monthly_budget: int, client: Optional[httpx.Client] = None) -> Fallback:
    name = AirScraperProvider.name
    shared_client = client or httpx.Client(timeout=60)

    def make(session: Session, now: datetime) -> FlightProvider:
        def spend() -> bool:
            return budget.try_consume(session, name, now, budget=monthly_budget)

        def get_place(code: str) -> Optional[str]:
            return session.scalar(select(PlaceId.entity_id).where(PlaceId.provider == name, PlaceId.code == code))

        def save_place(code: str, entity_id: str) -> None:
            session.add(PlaceId(provider=name, code=code, entity_id=entity_id))
            session.flush()

        return AirScraperProvider(api_key, spend, get_place, save_place, client=shared_client)

    return Fallback(name, monthly_budget, make)
