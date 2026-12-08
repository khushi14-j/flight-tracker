from datetime import datetime
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import config
from app.models import ApiUsage


def try_consume(session: Session, provider: str, now: datetime, budget: Optional[int] = None) -> bool:
    """Atomically reserve one API call from this month's budget. Returns False if exhausted.

    The conditional UPDATE (`WHERE calls_used < budget`) is what makes this safe with
    several workers: two workers can't both take the last call.
    """
    budget = config.MONTHLY_API_BUDGET if budget is None else budget
    month = now.strftime("%Y-%m")

    exists = session.scalar(select(ApiUsage.id).where(ApiUsage.provider == provider, ApiUsage.month == month))
    if exists is None:
        session.add(ApiUsage(provider=provider, month=month, calls_used=0))
        session.flush()

    result = session.execute(
        update(ApiUsage)
        .where(ApiUsage.provider == provider, ApiUsage.month == month, ApiUsage.calls_used < budget)
        .values(calls_used=ApiUsage.calls_used + 1)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


def usage(session: Session, provider: str, now: datetime) -> int:
    used = session.scalar(
        select(ApiUsage.calls_used).where(ApiUsage.provider == provider, ApiUsage.month == now.strftime("%Y-%m"))
    )
    return used or 0
