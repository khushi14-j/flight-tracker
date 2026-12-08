"""Google Flights prices via SerpApi (https://serpapi.com/google-flights-api).

Notes from real responses (see tests/fixtures/serpapi_del_bom_oneway.json):
- Results are split into `best_flights` and `other_flights`; we use both.
- `price` is in whole currency units (e.g. 6061 = ₹6,061) and is sometimes missing.
- Each result has `flights` (one per leg); stops = legs - 1.
- For round trips (type=1) the price is the round-trip total; we only see outbound legs.
"""
import logging
from typing import Any, Dict, List, Optional

import httpx

from app.providers.base import Offer, ProviderError, RateLimited, SearchRequest

SERPAPI_URL = "https://serpapi.com/search.json"
TRAVEL_CLASS = {"economy": 1, "premium_economy": 2, "business": 3, "first": 4}
ZERO_DECIMAL_CURRENCIES = {"JPY", "KRW", "VND"}
NO_RESULTS_MARKER = "hasn't returned any results"
log = logging.getLogger(__name__)


def to_minor(amount: float, currency: str) -> int:
    factor = 1 if currency in ZERO_DECIMAL_CURRENCIES else 100
    return int(round(amount * factor))


def parse_offers(data: Dict[str, Any], currency: str) -> List[Offer]:
    offers = []
    unpriced = []
    for item in (data.get("best_flights") or []) + (data.get("other_flights") or []):
        price = item.get("price")
        legs = item.get("flights") or []
        if not legs:
            continue
        if not isinstance(price, (int, float)) or price <= 0:
            # Google lists the flight but has no fare: sold out, or the airline doesn't share fares
            # with Google (seen with Air India Express). The fallback provider covers the latter.
            unpriced.append(" / ".join(leg.get("flight_number", "?") for leg in legs))
            continue
        airlines = list(dict.fromkeys(leg.get("airline", "?") for leg in legs))  # unique, ordered
        offers.append(
            Offer(
                price_minor=to_minor(price, currency),
                currency=currency,
                airline=" + ".join(airlines)[:64],
                stops=len(legs) - 1,
                flight_numbers=tuple(leg.get("flight_number", "") for leg in legs),
            )
        )
    if unpriced:
        log.info("%d flight(s) listed without a fare from Google: %s", len(unpriced), ", ".join(unpriced[:5]))
    return offers


class SerpApiProvider:
    name = "serpapi"

    def __init__(self, api_key: str, currency: str = "INR", client: Optional[httpx.Client] = None):
        if not api_key:
            raise ValueError("SERPAPI_API_KEY is not set (add it to .env)")
        self.api_key = api_key
        self.currency = currency
        self.client = client or httpx.Client(timeout=30)

    def build_params(self, req: SearchRequest) -> Dict[str, Any]:
        params: Dict[str, Any] = {
            "engine": "google_flights",
            "departure_id": req.origin,
            "arrival_id": req.dest,
            "outbound_date": req.depart_date.isoformat(),
            "type": 1 if req.return_date else 2,  # 1 = round trip, 2 = one way
            "currency": self.currency,
            "hl": "en",
            "adults": req.adults,
            "travel_class": TRAVEL_CLASS[req.cabin],
        }
        if req.return_date:
            params["return_date"] = req.return_date.isoformat()
        if req.max_stops is not None:
            # SerpApi: 1 = nonstop only, 2 = up to 1 stop, 3 = up to 2 stops (0 = any, the default)
            params["stops"] = req.max_stops + 1
        return params

    def search(self, req: SearchRequest) -> List[Offer]:
        params = self.build_params(req)
        params["api_key"] = self.api_key
        try:
            resp = self.client.get(SERPAPI_URL, params=params)
        except httpx.HTTPError as e:
            # don't include str(e): httpx messages can contain the URL, which has the api_key
            raise ProviderError(f"network error: {type(e).__name__}") from None

        if resp.status_code == 429:
            raise RateLimited("serpapi rate limit / quota exceeded")
        try:
            data = resp.json()
        except ValueError:
            raise ProviderError(f"non-JSON response (HTTP {resp.status_code})") from None

        error = data.get("error") if isinstance(data, dict) else None
        if error:
            if NO_RESULTS_MARKER in error:
                return []  # valid answer: no flights on this route/date
            raise ProviderError(f"serpapi error (HTTP {resp.status_code}): {error}")
        if resp.status_code >= 400:
            raise ProviderError(f"HTTP {resp.status_code}")
        return parse_offers(data, self.currency)
