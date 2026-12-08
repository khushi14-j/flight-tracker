from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api import app, get_session
from app.db import Base, make_engine
from app.models import RouteQuery, Watch, make_query_key

NOW = datetime(2026, 12, 8, 12, 0, 0)


@pytest.fixture
def session_factory():
    engine = make_engine("sqlite://", poolclass=StaticPool)
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def client(session_factory):
    def override():
        with session_factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


class RecordingNotifier:
    def __init__(self, fail_times: int = 0):
        self.sent = []
        self.fail_times = fail_times

    def send(self, contact, text):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("notifier down")
        self.sent.append((contact, text))


@pytest.fixture
def make_route(session_factory):
    def _make(depart_in_days=20, rule_type="below", threshold=400000, contact="chat:1"):
        depart = NOW.date() + timedelta(days=depart_in_days)
        with session_factory() as s, s.begin():
            rq = RouteQuery(
                query_key=make_query_key("DEL", "BOM", depart, None, "economy", 1),
                origin="DEL",
                dest="BOM",
                depart_date=depart,
                next_check_at=NOW - timedelta(minutes=1),
            )
            s.add(rq)
            s.flush()
            w = Watch(contact=contact, route_query_id=rq.id, rule_type=rule_type, threshold=threshold, currency="INR")
            s.add(w)
            s.flush()
            return rq.id, w.id

    return _make
