"""Alert channels. A watch's `contact` says where alerts go, e.g. "tg:123456789"."""
from typing import Dict, Optional

import httpx

try:
    from typing import Protocol
except ImportError:  # pragma: no cover
    from typing_extensions import Protocol


class NotifierError(Exception):
    """Temporary failure (network, rate limit, server error): retry later."""


class PermanentNotifierError(NotifierError):
    """Retrying won't help (user blocked the bot, chat doesn't exist): mark the alert failed."""


class Notifier(Protocol):
    def send(self, contact: str, text: str) -> None: ...


class ConsoleNotifier:
    """Dev notifier: prints alerts."""

    def send(self, contact: str, text: str) -> None:
        print(f"[ALERT -> {contact}] {text}")


class TelegramNotifier:
    """Sends via the Telegram Bot API. Contact format: "tg:<chat_id>".

    The user must message the bot first (/start); bots can't start conversations.
    """

    def __init__(self, token: str, client: Optional[httpx.Client] = None):
        if not token:
            raise ValueError("TELEGRAM_BOT_TOKEN is not set (add it to .env)")
        self.token = token
        self.client = client or httpx.Client(timeout=15)

    def send(self, contact: str, text: str) -> None:
        chat_id = contact.split(":", 1)[1]
        try:
            resp = self.client.post(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            )
        except httpx.HTTPError as e:
            # the URL contains the bot token, so never include str(e)
            raise NotifierError(f"network error: {type(e).__name__}") from None

        if resp.status_code == 200:
            return
        try:
            description = resp.json().get("description", "")
        except ValueError:
            description = ""
        if resp.status_code in (400, 403):  # "chat not found", "bot was blocked by the user"
            raise PermanentNotifierError(f"telegram {resp.status_code}: {description}")
        # 401/404 = bad token (fixable config), 429 = rate limited, 5xx = Telegram down: retry later
        raise NotifierError(f"telegram {resp.status_code}: {description}")


class RoutingNotifier:
    """Picks the channel from the contact prefix, e.g. "tg:" -> Telegram."""

    def __init__(self, routes: Dict[str, Notifier]):
        self.routes = routes

    def send(self, contact: str, text: str) -> None:
        prefix = contact.split(":", 1)[0]
        notifier = self.routes.get(prefix)
        if notifier is None:
            raise PermanentNotifierError(f"no notifier for contact type {prefix!r}")
        notifier.send(contact, text)


def get_notifier() -> Notifier:
    from app import config

    routes: Dict[str, Notifier] = {"console": ConsoleNotifier()}
    if config.TELEGRAM_BOT_TOKEN:
        routes["tg"] = TelegramNotifier(config.TELEGRAM_BOT_TOKEN)
    return RoutingNotifier(routes)
