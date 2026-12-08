from datetime import datetime, timezone


def utcnow() -> datetime:
    """Naive UTC datetime. SQLite drops tzinfo, so we store naive UTC everywhere."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
