import json

import httpx
import pytest

from app.dispatcher import dispatch_pending
from app.models import Alert
from app.notifiers import (
    NotifierError,
    PermanentNotifierError,
    RoutingNotifier,
    TelegramNotifier,
)
from app.providers import FakeProvider, Offer
from app.worker import run_once
from sqlalchemy import select
from tests.conftest import NOW, RecordingNotifier

TOKEN = "123456:secret-token"


def telegram_with(handler, seen=None):
    def wrapped(request):
        if seen is not None:
            seen.append(request)
        return handler(request)

    return TelegramNotifier(TOKEN, client=httpx.Client(transport=httpx.MockTransport(wrapped)))


def test_sends_to_chat_id():
    seen = []
    telegram_with(lambda r: httpx.Response(200, json={"ok": True}), seen).send("tg:42", "hello")
    assert seen[0].url.path == f"/bot{TOKEN}/sendMessage"
    payload = json.loads(seen[0].content)
    assert (payload["chat_id"], payload["text"]) == ("42", "hello")


@pytest.mark.parametrize(
    "status,description",
    [(403, "Forbidden: bot was blocked by the user"), (400, "Bad Request: chat not found")],
)
def test_blocked_or_missing_chat_is_permanent(status, description):
    n = telegram_with(lambda r: httpx.Response(status, json={"ok": False, "description": description}))
    with pytest.raises(PermanentNotifierError):
        n.send("tg:42", "hi")


@pytest.mark.parametrize("status", [401, 429, 502])
def test_retryable_errors(status):
    n = telegram_with(lambda r: httpx.Response(status, json={"ok": False, "description": "x"}))
    with pytest.raises(NotifierError) as exc:
        n.send("tg:42", "hi")
    assert not isinstance(exc.value, PermanentNotifierError)


def test_network_error_does_not_leak_token():
    def boom(request):
        raise httpx.ConnectError(f"failed {request.url}", request=request)

    with pytest.raises(NotifierError) as exc:
        telegram_with(boom).send("tg:42", "hi")
    assert TOKEN not in str(exc.value)


def test_router_picks_channel_and_rejects_unknown():
    tg, console = RecordingNotifier(), RecordingNotifier()
    router = RoutingNotifier({"tg": tg, "console": console})
    router.send("tg:1", "a")
    router.send("console:me", "b")
    assert tg.sent == [("tg:1", "a")] and console.sent == [("console:me", "b")]
    with pytest.raises(PermanentNotifierError):
        router.send("whatsapp:1", "c")


def test_permanent_failure_is_not_retried(session_factory, make_route):
    make_route(threshold=400000, contact="tg:42")
    run_once(session_factory, FakeProvider(offers_fn=lambda r: [Offer(390000, "INR", "X", 0)]), now=NOW)
    blocked = telegram_with(lambda r: httpx.Response(403, json={"ok": False, "description": "blocked"}))

    assert dispatch_pending(session_factory, blocked, now=NOW) == 0
    with session_factory() as s:
        alert = s.scalars(select(Alert)).one()
        assert (alert.status, alert.attempts) == ("failed", 1)
