from datetime import timedelta

from sqlalchemy import func, select

from app.dispatcher import dispatch_pending
from app.models import Alert, PricePoint, RouteQuery, Watch
from app.providers import FakeProvider, Offer, ProviderError
from app.worker import run_once
from tests.conftest import NOW, RecordingNotifier


def fixed(*prices):
    """Provider returning one offer per call, in sequence."""
    seq = list(prices)
    return FakeProvider(offers_fn=lambda req: [Offer(seq.pop(0), "INR", "IndiGo", 0, ("6E101",))])


def advance(session_factory, route_id, now):
    with session_factory() as s, s.begin():
        s.get(RouteQuery, route_id).next_check_at = now


def count(session_factory, model):
    with session_factory() as s:
        return s.scalar(select(func.count()).select_from(model))


def test_stores_cheapest_offer_and_reschedules(session_factory, make_route):
    rid, _ = make_route(depart_in_days=20)
    provider = FakeProvider(offers_fn=lambda r: [Offer(500000, "INR", "A", 0), Offer(450000, "INR", "B", 1)])

    assert run_once(session_factory, provider, now=NOW) == 1

    with session_factory() as s:
        pp = s.scalars(select(PricePoint)).one()
        assert (pp.price_minor, pp.airline) == (450000, "B")
        assert s.get(RouteQuery, rid).next_check_at == NOW + timedelta(hours=12)


def test_alert_fires_once_then_only_on_new_low(session_factory, make_route):
    rid, _ = make_route(threshold=400000)
    provider = fixed(390000, 390000, 395000, 380000)
    notifier = RecordingNotifier()

    for i in range(4):
        now = NOW + timedelta(hours=12 * i)
        advance(session_factory, rid, now)
        run_once(session_factory, provider, now=now)
        dispatch_pending(session_factory, notifier, now=now)

    # 390000 alerts; repeat 390000 and 395000 don't; new low 380000 does
    assert len(notifier.sent) == 2
    assert "INR 3,800.00" in notifier.sent[1][1]


def test_drop_pct_rule(session_factory, make_route):
    rid, _ = make_route(rule_type="drop_pct", threshold=10)
    provider = fixed(500000, 460000, 440000)  # -8% (no), then -4.3% vs prev (no)
    for i in range(3):
        now = NOW + timedelta(hours=12 * i)
        advance(session_factory, rid, now)
        run_once(session_factory, provider, now=now)
    assert count(session_factory, Alert) == 0

    provider = fixed(390000)  # -11.4% vs 440000
    advance(session_factory, rid, NOW + timedelta(days=2))
    run_once(session_factory, provider, now=NOW + timedelta(days=2))
    assert count(session_factory, Alert) == 1


def test_budget_exhaustion_stops_api_calls(session_factory, make_route, monkeypatch):
    monkeypatch.setattr("app.config.MONTHLY_API_BUDGET", 2)
    ids = [make_route(contact=f"chat:{i}", depart_in_days=20 + i)[0] for i in range(3)]
    provider = FakeProvider()

    run_once(session_factory, provider, now=NOW)

    assert provider.calls == 2
    with session_factory() as s:
        deferred = [s.get(RouteQuery, i) for i in ids if s.get(RouteQuery, i).last_checked_at is None]
        assert len(deferred) == 1
        assert deferred[0].next_check_at == NOW + timedelta(hours=6)


def test_provider_failure_backs_off(session_factory, make_route):
    rid, _ = make_route()
    provider = FakeProvider(fail_with=ProviderError("timeout"))

    run_once(session_factory, provider, now=NOW)

    with session_factory() as s:
        rq = s.get(RouteQuery, rid)
        assert rq.consecutive_failures == 1
        assert rq.next_check_at == NOW + timedelta(minutes=15)
    assert count(session_factory, PricePoint) == 0


def test_implausible_price_is_rejected(session_factory, make_route):
    rid, _ = make_route(threshold=400000)
    provider = fixed(450000, 450000, 460000, 455000, 450000, 100)  # last one: "₹1" bug
    for i in range(6):
        now = NOW + timedelta(hours=12 * i)
        advance(session_factory, rid, now)
        run_once(session_factory, provider, now=now)

    assert count(session_factory, PricePoint) == 5
    assert count(session_factory, Alert) == 0


def test_unwatched_and_departed_routes_are_skipped(session_factory, make_route):
    rid, wid = make_route()
    past_rid, _ = make_route(depart_in_days=-1, contact="chat:2")
    with session_factory() as s, s.begin():
        s.get(Watch, wid).active = False

    provider = FakeProvider()
    assert run_once(session_factory, provider, now=NOW) == 0
    assert provider.calls == 0


def test_dispatcher_retries_then_sends(session_factory, make_route):
    make_route(threshold=400000)
    run_once(session_factory, fixed(390000), now=NOW)
    notifier = RecordingNotifier(fail_times=1)

    assert dispatch_pending(session_factory, notifier, now=NOW) == 0  # failed attempt, stays pending
    assert dispatch_pending(session_factory, notifier, now=NOW) == 1

    with session_factory() as s:
        alert = s.scalars(select(Alert)).one()
        assert (alert.status, alert.attempts) == ("sent", 1)


def test_direct_only_route_ignores_connecting_flights(session_factory, make_route):
    rid, _ = make_route(threshold=400000)
    with session_factory() as s, s.begin():
        s.get(RouteQuery, rid).max_stops = 0
    seen = []

    def offers(req):
        seen.append(req)
        return [Offer(300000, "INR", "Cheap", 1, ("X1", "X2")), Offer(500000, "INR", "Direct", 0, ("D1",))]

    run_once(session_factory, FakeProvider(offers_fn=offers), now=NOW)

    assert seen[0].max_stops == 0
    with session_factory() as s:
        pp = s.scalars(select(PricePoint)).one()
        assert (pp.airline, pp.stops) == ("Direct", 0)
    assert count(session_factory, Alert) == 0  # the cheap 1-stop fare must not trigger the ₹4,000 alert
