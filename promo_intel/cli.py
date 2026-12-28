"""Agent-friendly CLI: every command speaks JSON (except serve/report --md).

  promo-intel scan [--source epic,gamerpower] [--no-verify]
  promo-intel list [--section big] [--category game] [--q kata]
  promo-intel add            < offer.json   (one object or array, stdin)
  promo-intel claim <id> [--undo] [--renew-at ISO]
  promo-intel collect <id> [--undo]
  promo-intel reminders | stats | report [--md]
  promo-intel verify [--limit N]  (re-verify claim tutorials, tiered)
  promo-intel clean-noise [--dry-run]  (arsipkan listicle/sinyal artikel)
  promo-intel grab                (pin link klaim + fungsi + verifikasi tutor)
  promo-intel enrich         (AI re-rank, needs PROMO_AI_* env)
  promo-intel schedule       (print crontab lines, WIB)
  promo-intel daemon         (scan 08/12/20 WIB + report 21:30, foreground)
  promo-intel telegram-menu [--send-menu]  (poller menu pencet Telegram, foreground)
  promo-intel serve [--host 127.0.0.1] [--port 8765]

DB path: --db, else $PROMO_INTEL_DB, else ./data/promo-intel.db
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import notify, telegram_menu
from .ai import ai_config, enrich
from .grab import grab
from .models import Offer
from .noise import noise_reason
from .report import daily_report
from .scanner import scan
from .verify import verify_many
from .server import serve
from .store import Store

WIB = ZoneInfo("Asia/Jakarta")
SCAN_TIMES = ("08:00", "12:00", "20:00")
REPORT_TIME = "21:30"


def default_db() -> Path:
    env = os.environ.get("PROMO_INTEL_DB")
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent / "data" / "promo-intel.db"


def out(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=1))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="promo-intel")
    p.add_argument("--db", default=None)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan"); s.add_argument("--source", default=None)
    s.add_argument("--no-verify", action="store_true")
    s.add_argument("--notify", action="store_true")
    s = sub.add_parser("list"); s.add_argument("--section", default=None)
    s.add_argument("--category", default=None); s.add_argument("--q", default=None)
    sub.add_parser("add")
    for name in ("claim", "collect"):
        s = sub.add_parser(name); s.add_argument("offer_id")
        s.add_argument("--undo", action="store_true")
        s.add_argument("--renew-at", default=None)
    sub.add_parser("reminders"); sub.add_parser("stats")
    s = sub.add_parser("report"); s.add_argument("--md", action="store_true")
    s.add_argument("--notify", action="store_true")
    sub.add_parser("notify-reminders"); sub.add_parser("telegram-test")
    s = sub.add_parser("verify"); s.add_argument("--limit", type=int, default=0)
    s = sub.add_parser("clean-noise"); s.add_argument("--dry-run", action="store_true")
    sub.add_parser("grab")
    sub.add_parser("enrich"); sub.add_parser("schedule"); sub.add_parser("daemon")
    s = sub.add_parser("telegram-menu")
    s.add_argument("--send-menu", action="store_true")
    s = sub.add_parser("serve"); s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    args = p.parse_args(argv)

    store = Store(args.db or default_db())
    try:
        if args.cmd == "scan":
            result = scan(store, args.source.split(",") if args.source else None,
                          verify=not args.no_verify)
            if args.notify:
                result["telegram"] = notify.send(
                    notify.format_scan_summary(store, result))
            out(result)
        elif args.cmd == "list":
            if args.section:
                out(store.sections().get(args.section, []))
            else:
                out(store.offers(category=args.category, query=args.q))
        elif args.cmd == "add":
            data = json.load(sys.stdin)
            items = data if isinstance(data, list) else [data]
            added = []
            for item in items:
                item.setdefault("source", "manual-agent")
                offer = Offer.from_dict(item)
                added.append({"id": offer.id, "new": store.upsert(offer)})
            out({"added": added})
        elif args.cmd in ("claim", "collect"):
            kw = {"claimed": not args.undo} if args.cmd == "claim" \
                else {"collected": not args.undo}
            out(store.set_state(args.offer_id, renew_at=args.renew_at, **kw))
        elif args.cmd == "reminders":
            out(store.reminders())
        elif args.cmd == "stats":
            out(store.stats())
        elif args.cmd == "report":
            md = daily_report(store)
            if args.notify:
                out({"telegram": notify.send(notify.format_nightly(store))})
            else:
                print(md if args.md else json.dumps({"markdown": md}, ensure_ascii=False))
        elif args.cmd == "notify-reminders":
            out({"telegram": notify.send(notify.format_reminders(store))})
        elif args.cmd == "telegram-test":
            stats = store.stats()
            active = sum(stats["active_by_category"].values())
            out({"telegram": notify.send(
                "Promo Intel terhubung ke bot ini. "
                f"Penawaran aktif: {active}. "
                "Scan terjadwal 08.00/12.00/20.00 WIB, laporan malam 21.30 WIB. "
                "Klaim tetap manual lewat tautan resmi.")})
        elif args.cmd == "verify":
            rows = store.offers()
            if args.limit:
                rows = rows[:args.limit]
            offers = [Offer.from_dict(d) for d in rows]
            counts = verify_many(offers)
            for offer in offers:
                store.upsert(offer)
            out({"checked": len(offers), "by_status": counts,
                 "stats": store.stats()})
        elif args.cmd == "clean-noise":
            before = store.stats()
            noise = {d["id"]: noise_reason(d["title"], d["source"])
                     for d in store.offers()}
            noise = {k: v for k, v in noise.items() if v}
            archived = 0 if args.dry_run else store.archive_noise(noise)
            out({"noise_found": len(noise), "archived": archived,
                 "dry_run": args.dry_run, "before": before,
                 "after": store.stats()})
        elif args.cmd == "grab":
            out({"grab": grab(store), "stats": store.stats()})
        elif args.cmd == "enrich":
            if not ai_config():
                out({"error": "AI belum dikonfigurasi (PROMO_AI_BASE_URL/API_KEY/MODEL)"})
                return 2
            offers = [Offer.from_dict(d) for d in store.offers()[:40]]
            for offer in enrich(offers):
                store.upsert(offer)
            out({"enriched": len(offers)})
        elif args.cmd == "schedule":
            root = Path(__file__).resolve().parent.parent
            lines = [f"# promo-intel — pasang dengan: crontab -e  (zona waktu mesin: WIB)"]
            for t in SCAN_TIMES:
                h, m = t.split(":")
                lines.append(f"{m} {h} * * * cd {root} && ./bin/promo-intel scan --notify "
                             f">> data/scan.log 2>&1")
            h, m = REPORT_TIME.split(":")
            lines.append(f"{m} {h} * * * cd {root} && ./bin/promo-intel report --notify "
                         f"> data/report-$(date +\\%F).md")
            print("\n".join(lines))
        elif args.cmd == "daemon":
            print("daemon: scan 08:00/12:00/20:00 WIB, laporan 21:30 WIB")
            done: set[str] = set()
            while True:
                now = datetime.now(WIB)
                stamp = now.strftime("%Y-%m-%d %H:%M")
                if now.strftime("%H:%M") in SCAN_TIMES and stamp not in done:
                    done.add(stamp)
                    result = scan(store); out(result)
                    out({"telegram": notify.send(
                        notify.format_scan_summary(store, result))})
                if now.strftime("%H:%M") == REPORT_TIME and stamp not in done:
                    done.add(stamp)
                    print(daily_report(store))
                    out({"telegram": notify.send(notify.format_nightly(store))})
                time.sleep(30)
        elif args.cmd == "telegram-menu":
            return telegram_menu.poll(store, send_menu_first=args.send_menu)
        elif args.cmd == "serve":
            serve(store, args.host, args.port)
    finally:
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
