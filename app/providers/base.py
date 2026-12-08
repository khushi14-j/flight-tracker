import hashlib
from dataclasses import dataclass
from datetime import date
from typing import List, Optional, Tuple

try:
    from typing import Protocol
except ImportError:  # pragma: no cover
    from typing_extensions import Protocol


@dataclass(frozen=True)
class SearchRequest:
    origin: str
    dest: str
    depart_date: date
    return_date: Optional[date] = None
    cabin: str = "economy"
    adults: int = 1
    max_stops: Optional[int] = None  # None = any, 0 = direct only


@dataclass(frozen=True)
class Offer:
    price_minor: int
    currency: str
    airline: str
    stops: int
    flight_numbers: Tuple[str, ...] = ()

    def offer_hash(self) -> str:
        """Identifies the itinerary (not the price), so we can tell a real price drop
        from a switch to a different, worse flight."""
        raw = f"{self.airline}|{self.stops}|{','.join(self.flight_numbers)}"
        return hashlib.sha256(raw.encode()).hexdigest()


class ProviderError(Exception):
    """Timeout, 5xx, malformed response."""


class RateLimited(ProviderError):
    """Provider returned 429."""


class FlightProvider(Protocol):
    name: str

    def search(self, req: SearchRequest) -> List[Offer]: ...
