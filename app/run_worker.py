"""Worker loop: check due routes, then send pending alerts.

    python -m app.run_worker          # loop forever
    python -m app.run_worker --once   # single pass (useful with cron)
"""
import argparse
import logging
import time

from app import budget
from app import config
from app.db import SessionLocal, init_db
from app.fallback import airscraper_fallback
from app.dispatcher import dispatch_pending
from app.notifiers import get_notifier
from app.providers import get_provider
from app.timeutil import utcnow
from app.worker import run_once

log = logging.getLogger("worker")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=30, help="seconds between passes")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs full request URLs at INFO, and our URLs carry secrets
    # (Telegram bot token in the path, SerpApi api_key in the query string).
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    init_db()
    provider = get_provider()
    notifier = get_notifier()
    fallback = (
        airscraper_fallback(config.RAPIDAPI_KEY, config.AIRSCRAPER_MONTHLY_BUDGET) if config.RAPIDAPI_KEY else None
    )
    log.info("fallback provider: %s", fallback.name if fallback else "none")

    while True:
        checked = run_once(SessionLocal, provider, fallback=fallback)
        sent = dispatch_pending(SessionLocal, notifier)
        with SessionLocal() as s:
            used = budget.usage(s, provider.name, utcnow())
        log.info("checked=%d alerts_sent=%d api_calls_this_month=%d", checked, sent, used)
        if args.once:
            break
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
