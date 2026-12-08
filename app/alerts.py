from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Alert, PricePoint, Watch


def rule_triggered(watch: Watch, price_minor: int, previous_price: Optional[int]) -> bool:
    if watch.rule_type == "below":
        return price_minor <= watch.threshold
    if watch.rule_type == "drop_pct":
        if previous_price is None:
            return False
        # integer math: price <= previous * (100 - pct) / 100
        return price_minor * 100 <= previous_price * (100 - watch.threshold)
    raise ValueError(f"unknown rule_type {watch.rule_type!r}")


def evaluate(session: Session, pp: PricePoint, previous_price: Optional[int]) -> List[Alert]:
    """Write pending Alert rows (outbox) for every watch this price point satisfies.

    Re-arm rule: only alert again if the price is below the lowest price we've already
    alerted this watch about. Stops daily spam while a price sits under the target.
    """
    watches = session.scalars(
        select(Watch).where(Watch.route_query_id == pp.route_query_id, Watch.active.is_(True))
    ).all()
    created = []
    for w in watches:
        if w.currency != pp.currency:
            continue
        if not rule_triggered(w, pp.price_minor, previous_price):
            continue
        lowest_alerted = session.scalar(select(func.min(Alert.price_minor)).where(Alert.watch_id == w.id))
        if lowest_alerted is not None and pp.price_minor >= lowest_alerted:
            continue
        alert = Alert(watch_id=w.id, price_point_id=pp.id, price_minor=pp.price_minor)
        session.add(alert)
        created.append(alert)
    return created
