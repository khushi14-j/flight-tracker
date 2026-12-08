"""SerpApi provider tests. All HTTP is mocked; the fixture is a real recorded response."""
import json
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.providers import ProviderError, RateLimited, SearchRequest, SerpApiProvider
from app.providers.serpapi import parse_offers, to_minor

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "serpapi_del_bom_oneway.json").read_text())
KEY = "test-secret-key"
ONE_WAY = SearchRequest("DEL", "BOM", date(2027, 1, 7))


def provider_with(handler, seen=None):
    def wrapped(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return handler(request)

    return SerpApiProvider(KEY, client=httpx.Client(transport=httpx.MockTransport(wrapped)))


def test_parses_real_response():
    offers = parse_offers(FIXTURE, "INR")
    items = FIXTURE["best_flights"] + FIXTURE["other_flights"]
    priced = [i for i in items if i.get("price")]

    assert len(offers) == len(priced)  # the one result without a price is skipped
    assert min(o.price_minor for o in offers) == FIXTURE["price_insights"]["lowest_price"] * 100
    assert all(o.currency == "INR" and o.flight_numbers for o in offers)
    assert any(o.stops == 1 for o in offers)  # the connecting itinerary


def test_offer_hash_distinguishes_itineraries():
    offers = parse_offers(FIXTURE, "INR")
    assert len({o.offer_hash() for o in offers}) > 1


def test_one_way_request_params():
    seen = []
    provider_with(lambda r: httpx.Response(200, json=FIXTURE), seen).search(ONE_WAY)
    q = seen[0].url.params
    assert (q["engine"], q["departure_id"], q["arrival_id"]) == ("google_flights", "DEL", "BOM")
    assert (q["type"], q["travel_class"], q["outbound_date"]) == ("2", "1", "2027-01-07")
    assert "return_date" not in q
    assert q["api_key"] == KEY


def test_round_trip_and_cabin_params():
    seen = []
    req = SearchRequest("DEL", "BOM", date(2027, 1, 7), date(2027, 1, 14), cabin="business", adults=2)
    provider_with(lambda r: httpx.Response(200, json=FIXTURE), seen).search(req)
    q = seen[0].url.params
    assert (q["type"], q["return_date"], q["travel_class"], q["adults"]) == ("1", "2027-01-14", "3", "2")


def test_no_results_is_empty_not_error():
    body = {"error": "Google Flights hasn't returned any results for this query."}
    assert provider_with(lambda r: httpx.Response(200, json=body)).search(ONE_WAY) == []


def test_429_is_rate_limited():
    with pytest.raises(RateLimited):
        provider_with(lambda r: httpx.Response(429, json={"error": "too many"})).search(ONE_WAY)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"error": "Invalid API key."}),
        httpx.Response(500, text="<html>oops</html>"),
        httpx.Response(503, json={}),
    ],
)
def test_errors_raise_provider_error(response):
    with pytest.raises(ProviderError):
        provider_with(lambda r: response).search(ONE_WAY)


def test_network_error_does_not_leak_api_key():
    def boom(request):
        raise httpx.ConnectTimeout(f"timed out calling {request.url}", request=request)

    with pytest.raises(ProviderError) as exc:
        provider_with(boom).search(ONE_WAY)
    assert KEY not in str(exc.value)


def test_missing_key_fails_fast():
    with pytest.raises(ValueError):
        SerpApiProvider("")


def test_to_minor():
    assert to_minor(6061, "INR") == 606100
    assert to_minor(129.99, "USD") == 12999
    assert to_minor(15000, "JPY") == 15000


def test_direct_only_sends_nonstop_param():
    seen = []
    provider_with(lambda r: httpx.Response(200, json=FIXTURE), seen).search(
        SearchRequest("DEL", "GWL", date(2026, 12, 31), max_stops=0)
    )
    assert seen[0].url.params["stops"] == "1"


def test_listed_but_unpriced_direct_flight_is_skipped_and_logged(caplog):
    """Real BLR->GWL response: one direct flight shown without a fare (sold out)."""
    raw = json.loads((Path(__file__).parent / "fixtures" / "serpapi_blr_gwl_raw.json").read_text())
    with caplog.at_level("INFO"):
        assert parse_offers(raw, "INR") == []
    assert "IX 2361" in caplog.text
