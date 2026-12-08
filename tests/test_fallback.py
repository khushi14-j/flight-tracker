"""Air Scraper provider + fallback pacing. HTTP is mocked; the fixture is a real recorded response."""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app import budget
from app.fallback import Fallback, airscraper_fallback, paced_interval
from app.models import Alert, PlaceId, PricePoint, RouteQuery
from app.providers import FakeProvider, Offer, ProviderError, RateLimited, SearchRequest
from app.providers.airscraper import AirScraperProvider, BudgetExhausted, parse_itineraries
from app.worker import run_once
from tests.conftest import NOW

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "airscraper_blr_gwl.json").read_text())
KEY = "rapid-secret"
AIRPORTS = {
    "BLR": {"data": [{"navigation": {"relevantFlightParams": {"skyId": "BLR", "entityId": "95673351", "flightPlaceType": "AIRPORT"}}}]},
    "GWL": {"data": [{"navigation": {"relevantFlightParams": {"skyId": "GWL", "entityId": "128668080", "flightPlaceType": "AIRPORT"}}}]},
}


def mock_api(seen):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/searchAirport"):
            return httpx.Response(200, json=AIRPORTS[request.url.params["query"]])
        return httpx.Response(200, json=FIXTURE)

    return httpx.Client(transport=httpx.MockTransport(handler))


def provider(seen, places=None, allowance=100):
    places = {} if places is None else places
    spent = []

    def spend():
        spent.append(1)
        return len(spent) <= allowance

    p = AirScraperProvider(KEY, spend, places.get, places.__setitem__, client=mock_api(seen))
    return p, places, spent


# ---------- parsing / provider ----------

def test_parses_real_response_including_fare_google_lacked():
    offers = sorted(parse_itineraries(FIXTURE, "INR"), key=lambda o: o.price_minor)
    cheapest = offers[0]
    assert (cheapest.price_minor, cheapest.airline, cheapest.stops, cheapest.flight_numbers) == (
        887800, "Air India Express", 0, ("IX2361",),
    )
    assert any(o.stops == 1 for o in offers)


def test_airport_ids_are_looked_up_once_then_cached():
    seen = []
    p, places, spent = provider(seen)
    req = SearchRequest("BLR", "GWL", date(2026, 12, 31), max_stops=0)

    p.search(req)
    assert places == {"BLR": "95673351", "GWL": "128668080"}
    assert len(spent) == 3  # 2 lookups + 1 search

    p.search(req)
    assert len(spent) == 4  # cached: just the search
    q = seen[-1].url.params
    assert (q["originEntityId"], q["destinationEntityId"], q["date"]) == ("95673351", "128668080", "2026-12-31")
    assert seen[-1].headers["x-rapidapi-key"] == KEY


def test_budget_exhausted_makes_no_request():
    seen = []
    p, _, _ = provider(seen, places={"BLR": "1", "GWL": "2"}, allowance=0)
    with pytest.raises(BudgetExhausted):
        p.search(SearchRequest("BLR", "GWL", date(2026, 12, 31)))
    assert seen == []


@pytest.mark.parametrize(
    "response,exc",
    [
        (httpx.Response(429, json={"message": "Too many requests"}), RateLimited),
        (httpx.Response(403, json={"message": "You are not subscribed to this API."}), ProviderError),
        (httpx.Response(200, json={"status": False, "message": "bad params"}), ProviderError),
    ],
)
def test_errors(response, exc):
    p = AirScraperProvider(KEY, lambda: True, {"BLR": "1", "GWL": "2"}.get, lambda c, e: None,
                           client=httpx.Client(transport=httpx.MockTransport(lambda r: response)))
    with pytest.raises(exc):
        p.search(SearchRequest("BLR", "GWL", date(2026, 12, 31)))


def test_network_error_does_not_leak_key():
    def boom(request):
        raise httpx.ConnectError(f"failed {request.headers}", request=request)

    p = AirScraperProvider(KEY, lambda: True, {"BLR": "1", "GWL": "2"}.get, lambda c, e: None,
                           client=httpx.Client(transport=httpx.MockTransport(boom)))
    with pytest.raises(ProviderError) as e:
        p.search(SearchRequest("BLR", "GWL", date(2026, 12, 31)))
    assert KEY not in str(e.value)


# ---------- pacing ----------

def test_pacing_spreads_remaining_budget_over_month():
    now = datetime(2026, 12, 9, 0, 0)  # 23 days to Jan 1
    assert paced_interval(now, used=3, monthly_budget=20) == timedelta(days=23) / 17
    assert paced_interval(now, used=0, monthly_budget=1000) == timedelta(hours=24)  # floor
    assert paced_interval(now, used=20, monthly_budget=20) is None


# ---------- worker integration ----------

class StubFallback(Fallback):
    def __init__(self, offers, monthly_budget=20):
        self.calls = 0

        class P:
            name = "airscraper"

            def search(inner, req):
                self.calls += 1
                return offers

        super().__init__("airscraper", monthly_budget, lambda s, n: P())


def blr_gwl_direct(make_route, session_factory, threshold=900000):
    rid, _ = make_route(threshold=threshold, depart_in_days=22)
    with session_factory() as s, s.begin():
        rq = s.get(RouteQuery, rid)
        rq.origin, rq.dest, rq.max_stops = "BLR", "GWL", 0
    return rid


def advance(session_factory, rid, now):
    with session_factory() as s, s.begin():
        s.get(RouteQuery, rid).next_check_at = now


def test_fallback_fills_gap_and_alerts(session_factory, make_route):
    rid = blr_gwl_direct(make_route, session_factory)
    primary = FakeProvider(offers_fn=lambda r: [Offer(1015900, "INR", "IndiGo", 1)])  # only a 1-stop fare
    fb = StubFallback([Offer(887800, "INR", "Air India Express", 0, ("IX2361",))])

    run_once(session_factory, primary, now=NOW, fallback=fb)

    with session_factory() as s:
        pp = s.scalars(select(PricePoint)).one()
        assert (pp.price_minor, pp.provider, pp.stops) == (887800, "airscraper", 0)
        assert s.scalar(select(func.count()).select_from(Alert)) == 1  # ₹8,878 < ₹9,000
        assert s.get(RouteQuery, rid).last_fallback_at == NOW


def test_fallback_not_used_when_primary_has_a_fare(session_factory, make_route):
    blr_gwl_direct(make_route, session_factory)
    primary = FakeProvider(offers_fn=lambda r: [Offer(950000, "INR", "Air India", 0)])
    fb = StubFallback([Offer(887800, "INR", "Air India Express", 0)])

    run_once(session_factory, primary, now=NOW, fallback=fb)

    assert fb.calls == 0


def test_fallback_is_paced(session_factory, make_route):
    rid = blr_gwl_direct(make_route, session_factory)
    primary = FakeProvider(offers_fn=lambda r: [])
    fb = StubFallback([])

    for hours in (0, 6, 12, 24):  # primary checks every few hours...
        advance(session_factory, rid, NOW + timedelta(hours=hours))
        run_once(session_factory, primary, now=NOW + timedelta(hours=hours), fallback=fb)
    assert fb.calls == 1  # ...but the fallback waits (time left in month) / (20 requests left) ≈ 27h

    advance(session_factory, rid, NOW + timedelta(hours=28))
    run_once(session_factory, primary, now=NOW + timedelta(hours=28), fallback=fb)
    assert fb.calls == 2


def test_real_fallback_caches_places_and_counts_budget(session_factory, make_route):
    rid = blr_gwl_direct(make_route, session_factory)
    seen = []
    fb = airscraper_fallback(KEY, monthly_budget=20, client=mock_api(seen))

    run_once(session_factory, FakeProvider(offers_fn=lambda r: []), now=NOW, fallback=fb)

    with session_factory() as s:
        assert s.scalar(select(func.count()).select_from(PlaceId)) == 2
        assert budget.usage(s, "airscraper", NOW) == 3
        assert s.scalars(select(PricePoint)).one().price_minor == 887800
