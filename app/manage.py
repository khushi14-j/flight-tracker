"""Admin commands for whichever database DATABASE_URL points at.

    python -m app.manage add-watch DEL GWL 2026-12-31 --below 9000 --direct --contact tg:123
    python -m app.manage list-watches --contact tg:123
    python -m app.manage remove-watch 3
    python -m app.manage status

Against the online database (PROD_DATABASE_URL in .env):  USE_PROD_DB=1 python -m app.manage ...
"""
import argparse
from datetime import date

from pydantic import ValidationError
from sqlalchemy import func, select

from app import budget, config
from app.api import get_or_create_route
from app.db import SessionLocal, init_db
from app.dispatcher import format_money
from app.models import PricePoint, RouteQuery, Watch
from app.schemas import WatchCreate
from app.timeutil import utcnow


def add_watch(args: argparse.Namespace) -> None:
    if (args.below is None) == (args.drop_pct is None):
        raise SystemExit("give exactly one of --below RUPEES or --drop-pct PERCENT")
    try:
        body = WatchCreate(
            origin=args.origin,
            dest=args.dest,
            depart_date=args.date,
            return_date=args.return_date,
            max_stops=0 if args.direct else args.max_stops,
            contact=args.contact,
            rule_type="below" if args.below is not None else "drop_pct",
            threshold=args.below * 100 if args.below is not None else args.drop_pct,
        )
    except ValidationError as e:
        raise SystemExit(f"invalid watch: {e}")
    with SessionLocal() as s:
        rq = get_or_create_route(s, body)
        w = Watch(
            contact=body.contact,
            route_query_id=rq.id,
            rule_type=body.rule_type,
            threshold=body.threshold,
            currency=body.currency,
        )
        s.add(w)
        s.commit()
        print(f"watch {w.id} on {rq.query_key} (route {rq.id}), next check {rq.next_check_at:%Y-%m-%d %H:%M} UTC")


def list_watches(args: argparse.Namespace) -> None:
    with SessionLocal() as s:
        q = select(Watch, RouteQuery).join(RouteQuery, Watch.route_query_id == RouteQuery.id).where(Watch.active.is_(True))
        if args.contact:
            q = q.where(Watch.contact == args.contact)
        for w, rq in s.execute(q.order_by(Watch.id)):
            rule = f"below {format_money(w.threshold, w.currency)}" if w.rule_type == "below" else f"drops {w.threshold}%"
            latest = s.scalar(
                select(PricePoint).where(PricePoint.route_query_id == rq.id).order_by(PricePoint.fetched_at.desc()).limit(1)
            )
            last = f"{format_money(latest.price_minor, latest.currency)} ({latest.airline})" if latest else "no price yet"
            print(f"#{w.id}  {rq.query_key}  {rule}  -> {w.contact}  | latest: {last}")


def remove_watch(args: argparse.Namespace) -> None:
    with SessionLocal() as s:
        w = s.get(Watch, args.id)
        if w is None:
            raise SystemExit(f"no watch {args.id}")
        w.active = False
        s.commit()
        print(f"watch {args.id} deactivated")


def status(_args: argparse.Namespace) -> None:
    now = utcnow()
    with SessionLocal() as s:
        watches = s.scalar(select(func.count()).select_from(Watch).where(Watch.active.is_(True)))
        points = s.scalar(select(func.count()).select_from(PricePoint))
        used = budget.usage(s, config.FLIGHT_PROVIDER, now)
    print(f"active watches: {watches} | price points: {points} | "
          f"{config.FLIGHT_PROVIDER} calls this month: {used}/{config.MONTHLY_API_BUDGET}")


def main() -> None:
    p = argparse.ArgumentParser(prog="python -m app.manage")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add-watch", help="track a route")
    a.add_argument("origin")
    a.add_argument("dest")
    a.add_argument("date", type=date.fromisoformat, help="YYYY-MM-DD")
    a.add_argument("--return-date", type=date.fromisoformat)
    a.add_argument("--below", type=int, help="alert when price is at or below this many rupees")
    a.add_argument("--drop-pct", type=int, help="alert when price drops this %% since the last check")
    a.add_argument("--direct", action="store_true", help="direct flights only")
    a.add_argument("--max-stops", type=int, choices=[0, 1, 2])
    a.add_argument("--contact", required=True, help="e.g. tg:123456789")
    a.set_defaults(fn=add_watch)

    l = sub.add_parser("list-watches")
    l.add_argument("--contact")
    l.set_defaults(fn=list_watches)

    r = sub.add_parser("remove-watch")
    r.add_argument("id", type=int)
    r.set_defaults(fn=remove_watch)

    sub.add_parser("status").set_defaults(fn=status)

    args = p.parse_args()
    init_db()
    args.fn(args)


if __name__ == "__main__":
    main()
