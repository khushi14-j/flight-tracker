from app import config
from app.providers.base import FlightProvider, Offer, ProviderError, RateLimited, SearchRequest
from app.providers.fake import FakeProvider
from app.providers.serpapi import SerpApiProvider

__all__ = [
    "FlightProvider",
    "Offer",
    "ProviderError",
    "RateLimited",
    "SearchRequest",
    "FakeProvider",
    "SerpApiProvider",
    "get_provider",
]


def get_provider() -> FlightProvider:
    if config.FLIGHT_PROVIDER == "fake":
        return FakeProvider()
    if config.FLIGHT_PROVIDER == "serpapi":
        return SerpApiProvider(config.SERPAPI_API_KEY)
    raise ValueError(f"Unknown FLIGHT_PROVIDER={config.FLIGHT_PROVIDER!r}")
