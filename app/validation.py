import statistics
from typing import Sequence

from app.providers.base import Offer

MIN_HISTORY_FOR_OUTLIER_CHECK = 5


def is_plausible(offer: Offer, recent_prices: Sequence[int]) -> bool:
    """Reject prices that are almost certainly parsing/provider bugs, so nobody gets
    alerted about a '₹1 flight'."""
    if offer.price_minor <= 0 or len(offer.currency) != 3:
        return False
    if len(recent_prices) >= MIN_HISTORY_FOR_OUTLIER_CHECK:
        median = statistics.median(recent_prices)
        if offer.price_minor < median * 0.1 or offer.price_minor > median * 10:
            return False
    return True
