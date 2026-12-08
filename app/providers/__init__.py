from app import config
from app.providers.base import FlightProvider, Offer, ProviderError, RateLimited, SearchRequest
from app.providers.fake import FakeProvider

__all__ = ["FlightProvider", "Offer", "ProviderError", "RateLimited", "SearchRequest", "FakeProvider", "get_provider"]


def get_provider() -> FlightProvider:
    if config.FLIGHT_PROVIDER == "fake":
        return FakeProvider()
    raise ValueError(f"Unknown FLIGHT_PROVIDER={config.FLIGHT_PROVIDER!r}")
