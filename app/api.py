from contextlib import asynccontextmanager
from typing import Iterator, List

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import SessionLocal, init_db
from app.models import PricePoint, RouteQuery, Watch, make_query_key
from app.schemas import PricePointOut, WatchCreate, WatchOut
from app.timeutil import utcnow


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Flight Price Tracker", lifespan=lifespan)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


def get_or_create_route(session: Session, body: WatchCreate) -> RouteQuery:
    key = make_query_key(
        body.origin, body.dest, body.depart_date, body.return_date, body.cabin, body.adults, body.max_stops
    )
    rq = session.scalar(select(RouteQuery).where(RouteQuery.query_key == key))
    if rq is not None:
        return rq
    rq = RouteQuery(
        query_key=key,
        origin=body.origin,
        dest=body.dest,
        depart_date=body.depart_date,
        return_date=body.return_date,
        cabin=body.cabin,
        adults=body.adults,
        max_stops=body.max_stops,
        next_check_at=utcnow(),  # check new routes right away
    )
    session.add(rq)
    try:
        session.flush()
    except IntegrityError:
        # another request created the same route concurrently: use theirs
        session.rollback()
        rq = session.scalar(select(RouteQuery).where(RouteQuery.query_key == key))
    return rq


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/watches", response_model=WatchOut, status_code=201)
def create_watch(body: WatchCreate, session: Session = Depends(get_session)) -> Watch:
    rq = get_or_create_route(session, body)
    watch = Watch(
        contact=body.contact,
        route_query_id=rq.id,
        rule_type=body.rule_type,
        threshold=body.threshold,
        currency=body.currency,
    )
    session.add(watch)
    session.commit()
    return watch


@app.get("/watches", response_model=List[WatchOut])
def list_watches(contact: str, session: Session = Depends(get_session)) -> List[Watch]:
    return list(session.scalars(select(Watch).where(Watch.contact == contact, Watch.active.is_(True))))


@app.delete("/watches/{watch_id}", status_code=204)
def delete_watch(watch_id: int, session: Session = Depends(get_session)) -> Response:
    watch = session.get(Watch, watch_id)
    if watch is None:
        raise HTTPException(404, "watch not found")
    watch.active = False  # soft delete keeps alert history intact
    session.commit()
    return Response(status_code=204)


@app.get("/routes/{route_id}/prices", response_model=List[PricePointOut])
def route_prices(
    route_id: int, limit: int = Query(100, ge=1, le=1000), session: Session = Depends(get_session)
) -> List[PricePoint]:
    if session.get(RouteQuery, route_id) is None:
        raise HTTPException(404, "route not found")
    return list(
        session.scalars(
            select(PricePoint)
            .where(PricePoint.route_query_id == route_id)
            .order_by(PricePoint.fetched_at.desc())
            .limit(limit)
        )
    )
