import hashlib
import random
from datetime import date
from typing import Callable, List, Optional

from app.providers.base import Offer, ProviderError, SearchRequest
from app.timeutil import utcnow

AIRLINES = ["IndiGo", "Air India", "Akasa Air", "SpiceJet"]


class FakeProvider:
    """Deterministic-ish fake prices for local dev. Prices rise as departure nears and
    wobble every 6 hours. Tests can inject exact offers or failures."""

    name = "fake"

    def __init__(
        self,
        offers_fn: Optional[Callable[[SearchRequest], List[Offer]]] = None,
        fail_with: Optional[ProviderError] = None,
    ):
        self.offers_fn = offers_fn
        self.fail_with = fail_with
        self.calls = 0

    def search(self, req: SearchRequest) -> List[Offer]:
        self.calls += 1
        if self.fail_with is not None:
            raise self.fail_with
        if self.offers_fn is not None:
            return self.offers_fn(req)

        now = utcnow()
        bucket = now.strftime("%Y%m%d") + str(now.hour // 6)
        seed = int(hashlib.md5(f"{req.origin}{req.dest}{req.depart_date}{bucket}".encode()).hexdigest(), 16)
        rng = random.Random(seed)
        days_out = max((req.depart_date - date.today()).days, 0)
        base = 3500_00 + max(0, 30 - days_out) * 150_00  # paise; gets pricier inside 30 days
        offers = []
        for i, airline in enumerate(AIRLINES):
            price = int(base * rng.uniform(0.85, 1.35))
            offers.append(Offer(price, "INR", airline, stops=i % 2, flight_numbers=(f"{airline[:2].upper()}{100 + i}",)))
        return offers
