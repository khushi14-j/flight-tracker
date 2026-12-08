from datetime import date, datetime
from typing import Optional

from sqlalchemy import ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.timeutil import utcnow


def make_query_key(
    origin: str,
    dest: str,
    depart_date: date,
    return_date: Optional[date],
    cabin: str,
    adults: int,
    max_stops: Optional[int] = None,
) -> str:
    """Stable key so identical searches from different users share one route_query.

    A string key (not a composite unique constraint) because return_date is NULL for
    one-way trips and SQL treats NULLs as distinct in unique constraints.
    """
    ret = return_date.isoformat() if return_date else "oneway"
    stops = "any" if max_stops is None else str(max_stops)
    return f"{origin}-{dest}-{depart_date.isoformat()}-{ret}-{cabin}-{adults}-stops{stops}"


class RouteQuery(Base):
    __tablename__ = "route_queries"

    id: Mapped[int] = mapped_column(primary_key=True)
    query_key: Mapped[str] = mapped_column(String(80), unique=True)
    origin: Mapped[str] = mapped_column(String(3))
    dest: Mapped[str] = mapped_column(String(3))
    depart_date: Mapped[date]
    return_date: Mapped[Optional[date]]
    cabin: Mapped[str] = mapped_column(String(16), default="economy")
    adults: Mapped[int] = mapped_column(default=1)
    max_stops: Mapped[Optional[int]]  # None = any, 0 = direct only
    next_check_at: Mapped[datetime] = mapped_column(default=utcnow, index=True)
    last_checked_at: Mapped[Optional[datetime]]
    consecutive_failures: Mapped[int] = mapped_column(default=0)
    last_fallback_at: Mapped[Optional[datetime]]  # last time the fallback provider was asked


class PricePoint(Base):
    __tablename__ = "price_points"
    __table_args__ = (Index("ix_price_points_route_time", "route_query_id", "fetched_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    route_query_id: Mapped[int] = mapped_column(ForeignKey("route_queries.id"))
    price_minor: Mapped[int]
    currency: Mapped[str] = mapped_column(String(3))
    airline: Mapped[str] = mapped_column(String(64))
    stops: Mapped[int]
    offer_hash: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str] = mapped_column(String(32))
    fetched_at: Mapped[datetime] = mapped_column(default=utcnow)


class Watch(Base):
    __tablename__ = "watches"

    id: Mapped[int] = mapped_column(primary_key=True)
    contact: Mapped[str] = mapped_column(String(128))  # email or telegram chat id (no user accounts yet)
    route_query_id: Mapped[int] = mapped_column(ForeignKey("route_queries.id"), index=True)
    rule_type: Mapped[str] = mapped_column(String(16))  # "below" | "drop_pct"
    threshold: Mapped[int]  # minor units for "below", percent for "drop_pct"
    currency: Mapped[str] = mapped_column(String(3))
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Alert(Base):
    """Outbox row: written in the same transaction as the price point, sent later."""

    __tablename__ = "alerts"
    __table_args__ = (UniqueConstraint("watch_id", "price_point_id", name="uq_alert_watch_point"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    watch_id: Mapped[int] = mapped_column(ForeignKey("watches.id"), index=True)
    price_point_id: Mapped[int] = mapped_column(ForeignKey("price_points.id"))
    price_minor: Mapped[int]
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|sent|failed
    attempts: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    sent_at: Mapped[Optional[datetime]]


class ApiUsage(Base):
    __tablename__ = "api_usage"
    __table_args__ = (UniqueConstraint("provider", "month", name="uq_usage_provider_month"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    month: Mapped[str] = mapped_column(String(7))  # "2026-12"
    calls_used: Mapped[int] = mapped_column(default=0)


class PlaceId(Base):
    """Provider-specific airport IDs (e.g. Air Scraper's entityId), cached because each
    lookup costs a request from a tiny monthly quota."""

    __tablename__ = "place_ids"
    __table_args__ = (UniqueConstraint("provider", "code", name="uq_place_provider_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    code: Mapped[str] = mapped_column(String(3))  # IATA
    entity_id: Mapped[str] = mapped_column(String(32))
