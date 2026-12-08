import logging
from datetime import datetime, timedelta
from typing import Callable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import alerts, budget
from app.fallback import Fallback
from app.models import PricePoint, RouteQuery
from app.providers.base import FlightProvider, Offer, ProviderError, SearchRequest
from app.scheduler import claim_next_due, failure_backoff, next_check_interval
from app.timeutil import utcnow
from app.validation import is_plausible

log = logging.getLogger(__name__)
BUDGET_EXHAUSTED_RETRY = timedelta(hours=6)


def recent_prices(session: Session, route_query_id: int, limit: int = 20) -> List[int]:
    """Newest first."""
    return list(
        session.scalars(
            select(PricePoint.price_minor)
            .where(PricePoint.route_query_id == route_query_id)
            .order_by(PricePoint.fetched_at.desc(), PricePoint.id.desc())
            .limit(limit)
        )
    )


def usable_offers(offers: List[Offer], rq: RouteQuery, history: List[int]) -> List[Offer]:
    if rq.max_stops is not None:
        # don't trust the provider's filter alone: a 1-stop fare must never alert a direct-only watch
        offers = [o for o in offers if o.stops <= rq.max_stops]
    valid = [o for o in offers if is_plausible(o, history)]
    if len(valid) < len(offers):
        log.warning("rejected %d implausible offers for %s", len(offers) - len(valid), rq.query_key)
    return valid


def try_fallback(
    session: Session, rq: RouteQuery, fallback: Fallback, req: SearchRequest, history: List[int], now: datetime
) -> List[Offer]:
    if not fallback.due(session, rq, now):
        return []
    rq.last_fallback_at = now
    try:
        offers = fallback.provider(session, now).search(req)
    except ProviderError as e:
        log.warning("fallback %s failed on %s: %s", fallback.name, rq.query_key, e)
        return []
    valid = usable_offers(offers, rq, history)
    log.info("fallback %s: %d usable offers for %s", fallback.name, len(valid), rq.query_key)
    return valid


def check_route(
    session: Session,
    rq: RouteQuery,
    provider: FlightProvider,
    now: datetime,
    fallback: Optional[Fallback] = None,
) -> Optional[PricePoint]:
    if not budget.try_consume(session, provider.name, now):
        log.warning("budget exhausted for %s; deferring %s", provider.name, rq.query_key)
        rq.next_check_at = now + BUDGET_EXHAUSTED_RETRY
        return None

    req = SearchRequest(rq.origin, rq.dest, rq.depart_date, rq.return_date, rq.cabin, rq.adults, rq.max_stops)
    try:
        offers = provider.search(req)
    except ProviderError as e:
        rq.consecutive_failures += 1
        rq.next_check_at = now + failure_backoff(rq.consecutive_failures)
        log.warning("provider error on %s (%d in a row): %s", rq.query_key, rq.consecutive_failures, e)
        return None

    history = recent_prices(session, rq.id)
    valid = usable_offers(offers, rq, history)
    source = provider.name
    if not valid and fallback is not None:
        # primary has no usable fare (e.g. Google lists the flight without a price): ask the backup
        valid = try_fallback(session, rq, fallback, req, history, now)
        source = fallback.name

    rq.last_checked_at = now
    rq.consecutive_failures = 0
    days_out = (rq.depart_date - now.date()).days

    if not valid:
        log.info("no matching offers for %s (stop filter: %s)", rq.query_key, rq.max_stops)
        rq.next_check_at = now + next_check_interval(days_out, history)
        return None

    best = min(valid, key=lambda o: o.price_minor)
    pp = PricePoint(
        route_query_id=rq.id,
        price_minor=best.price_minor,
        currency=best.currency,
        airline=best.airline,
        stops=best.stops,
        offer_hash=best.offer_hash(),
        provider=source,
        fetched_at=now,
    )
    session.add(pp)
    session.flush()  # need pp.id for alerts

    alerts.evaluate(session, pp, previous_price=history[0] if history else None)
    rq.next_check_at = now + next_check_interval(days_out, [pp.price_minor] + history[:5])
    return pp


def run_once(
    session_factory: Callable[[], Session],
    provider: FlightProvider,
    now: Optional[datetime] = None,
    max_routes: int = 50,
    fallback: Optional[Fallback] = None,
) -> int:
    """Check due routes one per transaction, so a failure on one doesn't roll back others."""
    now = now or utcnow()
    checked = 0
    for _ in range(max_routes):
        with session_factory() as session, session.begin():
            rq = claim_next_due(session, now)
            if rq is None:
                break
            check_route(session, rq, provider, now, fallback)
        checked += 1
    return checked
