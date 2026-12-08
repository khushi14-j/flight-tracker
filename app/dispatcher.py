import logging
from datetime import datetime
from typing import Callable, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Alert, RouteQuery, Watch
from app.notifiers import Notifier, PermanentNotifierError
from app.timeutil import utcnow

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5


def format_money(price_minor: int, currency: str) -> str:
    return f"{currency} {price_minor // 100:,}.{price_minor % 100:02d}"


def format_message(alert: Alert, watch: Watch, rq: RouteQuery) -> str:
    trip = f"{rq.origin} → {rq.dest} on {rq.depart_date.isoformat()}"
    if rq.return_date:
        trip += f" (return {rq.return_date.isoformat()})"
    return f"Price alert: {trip} is now {format_money(alert.price_minor, watch.currency)}"


def dispatch_pending(
    session_factory: Callable[[], Session], notifier: Notifier, now: Optional[datetime] = None, limit: int = 100
) -> int:
    """Send pending alerts, one per transaction.

    Delivery is at-least-once: if we crash after notifier.send() but before commit, the
    alert is re-sent. Exactly-once isn't possible with an external system like Telegram.
    """
    now = now or utcnow()
    sent = 0
    for _ in range(limit):
        with session_factory() as session, session.begin():
            row = session.execute(
                select(Alert, Watch, RouteQuery)
                .join(Watch, Alert.watch_id == Watch.id)
                .join(RouteQuery, Watch.route_query_id == RouteQuery.id)
                .where(Alert.status == "pending")
                .order_by(Alert.id)
                .limit(1)
                .with_for_update(skip_locked=True, of=Alert)
            ).first()
            if row is None:
                break
            alert, watch, rq = row
            try:
                notifier.send(watch.contact, format_message(alert, watch, rq))
                alert.status = "sent"
                alert.sent_at = now
                sent += 1
            except PermanentNotifierError as e:
                alert.attempts += 1
                alert.status = "failed"
                log.warning("alert %s failed permanently: %s", alert.id, e)
                continue
            except Exception as e:  # noqa: BLE001 — any other notifier failure is retried
                alert.attempts += 1
                if alert.attempts >= MAX_ATTEMPTS:
                    alert.status = "failed"
                log.warning("alert %s send failed (attempt %d): %s", alert.id, alert.attempts, e)
                if alert.status == "pending":
                    # leave it for the next dispatcher run instead of hot-looping on it now
                    return sent
    return sent
