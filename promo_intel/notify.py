"""Telegram notifications via the Muse custom connector helper.

The bot token never lives here: the helper at
~/workspace/custom-connectors/custom.telegram-bot/bin/telegram.py carries a
surrogate that Muse swaps for the real token on approved egress to
api.telegram.org. Only the (non-secret) chat id is stored locally in
data/telegram.json or $PROMO_TELEGRAM_CHAT_ID.
"""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .report import WARN_LABEL, daily_report, short_description
from .verify import STATUS_LABEL
from .store import Store

WIB = ZoneInfo("Asia/Jakarta")
HELPER = Path.home() / "workspace/custom-connectors/custom.telegram-bot/bin/telegram.py"
ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "data" / "telegram.json"


def chat_id() -> str | None:
    env = os.environ.get("PROMO_TELEGRAM_CHAT_ID")
    if env:
        return env
    try:
        return str(json.loads(CONFIG.read_text())["chat_id"])
    except (OSError, ValueError, KeyError):
        return None


def save_chat_id(value: str) -> None:
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps({"chat_id": str(value)}, indent=1) + "\n")


def silent_mode() -> bool:
    """Mode Pantau dari menu bot (data/menu-prefs.json): tahan notifikasi."""
    try:
        return bool(json.loads(
            (ROOT / "data" / "menu-prefs.json").read_text()).get("silent"))
    except (OSError, ValueError):
        return False


def send(text: str, target: str | None = None) -> dict:
    if silent_mode():
        return {"ok": False, "skipped": "silent-mode-pantau"}
    target = target or chat_id()
    if not target:
        return {"ok": False, "error": "chat_id belum dikonfigurasi "
                "(kirim /start ke bot, lalu promo-intel telegram-discover)"}
    proc = subprocess.run(
        ["python3", str(HELPER), "send-message", "--chat-id", str(target),
         "--stdin"],
        input=text[:4096], capture_output=True, text=True, timeout=60)
    try:
        return json.loads(proc.stdout)
    except ValueError:
        return {"ok": False, "error": proc.stderr.strip()[-300:] or proc.stdout[-300:]}


def _offer_line(d: dict) -> str:
    price = ""
    if d.get("price_original") is not None:
        price = f" {d['currency']} {d['price_original']:.2f} -> {d.get('price_promo') or 0:.2f}"
    warn = [WARN_LABEL[k] for k, v in d["warnings"].items() if v]
    warn_s = f" | peringatan: {', '.join(warn)}" if warn else ""
    ver = STATUS_LABEL.get(d.get("verification_status", "belum"),
                           "BELUM TERVERIFIKASI")
    dl = f" | tenggat {d['deadline']}" if d.get("deadline") else ""
    steps = d.get("claim_steps") or []
    step_s = "\nLangkah: " + " ".join(
        f"{i+1}. {st}" for i, st in enumerate(steps[:3])) if steps else ""
    desc = short_description(d)
    desc_s = f"\nProduk: {desc}" if desc else ""
    return (f"[{d['rank']}] {d['title']}{price}{dl}{warn_s} | {ver}"
            f"{desc_s}{step_s}\n{d.get('claim_url') or d['url']}")


def format_scan_summary(store: Store, scan_result: dict | None = None,
                        now: datetime | None = None) -> str:
    now = now or datetime.now(WIB)
    stats = store.stats()
    active = sum(stats["active_by_category"].values())
    big = [d for d in store.offers() if d["rank"] in ("S", "A")]
    lines = [f"Promo Intel — scan {now:%d %b %H:%M} WIB",
             f"Aktif: {active} penawaran. Peringkat: {stats['active_by_rank']}.",
             f"Verifikasi tutor: {stats.get('active_by_verification', {})} "
             "(terverifikasi = harga gratis + langkah klaim terbukti di "
             "halaman resmi)."]
    if scan_result:
        lines.append(f"Scan: {scan_result.get('found', '?')} ditemukan, "
                     f"{scan_result.get('new', '?')} baru.")
    if big:
        lines += ["", "Penawaran besar (S/A):"] + [_offer_line(d) for d in big[:10]]
    reminders = store.reminders()
    if reminders:
        lines += ["", f"Pengingat <24 jam ({len(reminders)}):"]
        lines += [f"- {r['title']} @ {r['at']}"
                  + (f"\nProduk: {short_description(r, 120)}"
                     if short_description(r, 120) else "")
                  + f"\n{r['url']}" for r in reminders[:10]]
    lines += ["", "Klaim manual lewat tautan resmi. Program tidak login/membayar."]
    return "\n".join(lines)[:4096]


def format_reminders(store: Store) -> str:
    reminders = store.reminders()
    if not reminders:
        return "Promo Intel — tidak ada tenggat/auto-renew <24 jam."
    lines = [f"Promo Intel — pengingat <24 jam ({len(reminders)}):"]
    lines += [f"- [{r['type']}] {r['title']} @ {r['at']}"
              + (f"\nProduk: {short_description(r, 120)}"
                 if short_description(r, 120) else "")
              + f"\n{r['url']}" for r in reminders[:15]]
    return "\n".join(lines)[:4096]


def format_nightly(store: Store, now: datetime | None = None) -> str:
    return daily_report(store, now)[:4096]
