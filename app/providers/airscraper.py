"""Skyscanner-based fares via "Air Scraper" by apiheya on RapidAPI.

Used only as a fallback: Google Flights (SerpApi) lists some flights without a fare
(e.g. Air India Express IX 2361 BLR->GWL), while Skyscanner prices them.

Notes from real responses (see tests/fixtures/airscraper_blr_gwl.json):
- searchFlights needs Skyscanner entityIds, which cost a searchAirport call each to
  look up, so they're cached in the database (place_ids) through get_place/save_place.
- price.raw is in whole currency units; legs[].stopCount gives stops.
- context.status may be "incomplete"; we accept partial results rather than pay for
  follow-up calls from a 20-request/month quota.
"""
from typing import Any, Callable, Dict, List, Optional

import httpx

from app.providers.base import Offer, ProviderError, RateLimited, SearchRequest
from app.providers.serpapi import to_minor

HOST = "sky-scrapper.p.rapidapi.com"
BASE_URL = f"https://{HOST}/api/v1/flights"


class BudgetExhausted(ProviderError):
    """No requests left this month for this provider."""


def parse_itineraries(data: Dict[str, Any], currency: str) -> List[Offer]:
    offers = []
    for it in ((data.get("data") or {}).get("itineraries")) or []:
        price = (it.get("price") or {}).get("raw")
        legs = it.get("legs") or []
        if not isinstance(price, (int, float)) or price <= 0 or not legs:
            continue
        segments = [s for leg in legs for s in (leg.get("segments") or [])]
        carriers = [c.get("name", "?") for leg in legs for c in ((leg.get("carriers") or {}).get("marketing") or [])]
        stops = max(int(leg.get("stopCount", max(len(leg.get("segments") or []) - 1, 0))) for leg in legs)
        offers.append(
            Offer(
                price_minor=to_minor(price, currency),
                currency=currency,
                airline=(" + ".join(dict.fromkeys(carriers)) or "?")[:64],
                stops=stops,
                flight_numbers=tuple(
                    f"{(s.get('marketingCarrier') or {}).get('alternateId', '')}{s.get('flightNumber', '')}"
                    for s in segments
                ),
            )
        )
    return offers


class AirScraperProvider:
    name = "airscraper"

    def __init__(
        self,
        api_key: str,
        spend: Callable[[], bool],
        get_place: Callable[[str], Optional[str]],
        save_place: Callable[[str, str], None],
        currency: str = "INR",
        client: Optional[httpx.Client] = None,
    ):
        """spend() reserves one request from the monthly budget (False = none left).
        get_place/save_place read and write the airport-ID cache."""
        if not api_key:
            raise ValueError("RAPIDAPI_KEY is not set (add it to .env)")
        self.api_key = api_key
        self.spend = spend
        self.get_place = get_place
        self.save_place = save_place
        self.currency = currency
        self.client = client or httpx.Client(timeout=60)

    def _get(self, path: str, params: Dict[str, Any]) -> Dict[str, Any]:
        if not self.spend():
            raise BudgetExhausted("airscraper monthly budget exhausted")
        headers = {"x-rapidapi-key": self.api_key, "x-rapidapi-host": HOST}
        try:
            resp = self.client.get(BASE_URL + path, params=params, headers=headers)
        except httpx.HTTPError as e:
            raise ProviderError(f"network error: {type(e).__name__}") from None
        if resp.status_code == 429:
            raise RateLimited("airscraper rate limit / quota exceeded")
        try:
            data = resp.json()
        except ValueError:
            raise ProviderError(f"non-JSON response (HTTP {resp.status_code})") from None
        if resp.status_code >= 400 or (isinstance(data, dict) and data.get("status") is False):
            message = data.get("message") if isinstance(data, dict) else None
            raise ProviderError(f"airscraper HTTP {resp.status_code}: {str(message)[:200]}")
        return data

    def entity_id(self, code: str) -> str:
        cached = self.get_place(code)
        if cached:
            return cached
        data = self._get("/searchAirport", {"query": code, "locale": "en-US"})
        for item in data.get("data") or []:
            p = (item.get("navigation") or {}).get("relevantFlightParams") or {}
            if p.get("skyId") == code and p.get("flightPlaceType") == "AIRPORT" and p.get("entityId"):
                self.save_place(code, str(p["entityId"]))
                return str(p["entityId"])
        raise ProviderError(f"airport {code} not found on airscraper")

    def search(self, req: SearchRequest) -> List[Offer]:
        params: Dict[str, Any] = {
            "originSkyId": req.origin,
            "destinationSkyId": req.dest,
            "originEntityId": self.entity_id(req.origin),
            "destinationEntityId": self.entity_id(req.dest),
            "date": req.depart_date.isoformat(),
            "cabinClass": req.cabin,
            "adults": req.adults,
            "sortBy": "best",
            "currency": self.currency,
            "market": "en-IN",
            "countryCode": "IN",
        }
        if req.return_date:
            params["returnDate"] = req.return_date.isoformat()
        return parse_itineraries(self._get("/searchFlights", params), self.currency)
