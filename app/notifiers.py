try:
    from typing import Protocol
except ImportError:  # pragma: no cover
    from typing_extensions import Protocol


class Notifier(Protocol):
    def send(self, contact: str, text: str) -> None: ...


class ConsoleNotifier:
    """Dev notifier. Replace with TelegramNotifier / EmailNotifier later."""

    def send(self, contact: str, text: str) -> None:
        print(f"[ALERT -> {contact}] {text}")
