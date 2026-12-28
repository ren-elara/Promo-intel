"""Menu pencet (inline keyboard) Telegram buat Promo Intel.

Kirim /start atau /menu ke bot -> pesan menu dengan tombol. Pencet tombol
-> pesan yang sama di-edit jadi daftar/ringkasan, ada tombol Kembali.
Token bot tidak pernah ada di sini: semua panggilan lewat helper connector
Muse (surrogate vault), sama seperti notify.py.

Poller `promo-intel telegram-menu` jalan foreground sebagai proses
terpisah dari daemon scan. Hanya chat_id terkonfigurasi yang dilayani.
"""
from __future__ import annotations

import json
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import notify
from .models import CATEGORIES
from .report import short_description
from .scanner import scan as run_scan
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
OFFSET_FILE = ROOT / "data" / "telegram-offset.json"
RANK_ORDER = {"S": 0, "A": 1, "B": 2, "C": 3}
MAX_LIST = 10


def _btn(text: str, data: str) -> dict:
    return {"text": text, "callback_data": data}


def home_keyboard(store: Store) -> dict:
    stats = store.stats()
    by_cat = stats["active_by_category"]
    rows, row = [], []
    for key, label in CATEGORIES.items():
        row.append(_btn(f"{label} ({by_cat.get(key, 0)})", f"cat:{key}"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    rows.append([_btn("Penawaran S/A", "rank:sa"),
                 _btn("Pengingat <24 jam", "menu:reminders")])
    rows.append([_btn("Statistik", "menu:stats"),
                 _btn("Scan sekarang", "menu:scan")])
    return {"inline_keyboard": rows}


def back_keyboard() -> dict:
    return {"inline_keyboard": [[_btn("Kembali ke menu", "menu:home")]]}


def home_text(store: Store) -> str:
    stats = store.stats()
    active = sum(stats["active_by_category"].values())
    return (f"Promo Intel — menu\nPenawaran aktif: {active}. "
            f"Peringkat: {stats['active_by_rank']}.\n"
            "Pencet kategori atau tombol di bawah. Klaim tetap manual "
            "lewat tautan resmi.")


def _sorted(offers: list[dict]) -> list[dict]:
    return sorted(offers, key=lambda d: (RANK_ORDER.get(d["rank"], 9),
                                         d["title"].lower()))


def _list_text(title: str, offers: list[dict]) -> str:
    if not offers:
        return f"{title}\n\nTidak ada penawaran aktif di sini sekarang."
    lines = [title, ""]
    for d in _sorted(offers)[:MAX_LIST]:
        lines.append(f"[{d['rank']}] {d['title']}")
        desc = short_description(d, 120)
        if desc:
            lines.append(f"Produk: {desc}")
        lines.append(d.get("claim_url") or d["url"])
    if len(offers) > MAX_LIST:
        lines.append(f"\n…dan {len(offers) - MAX_LIST} lainnya di situs/CLI.")
    return "\n".join(lines)[:4096]


def category_view(store: Store, key: str) -> tuple[str, dict]:
    label = CATEGORIES.get(key, key)
    return _list_text(label, store.offers(category=key)), back_keyboard()


def sa_view(store: Store) -> tuple[str, dict]:
    big = [d for d in store.offers() if d["rank"] in ("S", "A")]
    return _list_text("Penawaran S/A", big), back_keyboard()


def reminders_view(store: Store) -> tuple[str, dict]:
    return notify.format_reminders(store), back_keyboard()


def stats_view(store: Store) -> tuple[str, dict]:
    stats = store.stats()
    lines = ["Promo Intel — statistik", ""]
    for key, label in CATEGORIES.items():
        lines.append(f"- {label}: {stats['active_by_category'].get(key, 0)}")
    lines.append(f"\nPeringkat: {stats['active_by_rank']}")
    lines.append(f"Verifikasi: {stats.get('active_by_verification', {})}")
    lines.append(f"Total dikenal: {stats['total_known']}, "
                 f"diarsipkan: {stats['archived']}")
    return "\n".join(lines)[:4096], back_keyboard()


class HelperApi:
    """Panggilan Telegram lewat helper connector (token surrogate vault)."""

    def _run(self, args: list[str], stdin: str | None = None,
             timeout: int = 60) -> dict:
        proc = subprocess.run(
            ["python3", str(notify.HELPER), *args], input=stdin,
            capture_output=True, text=True, timeout=timeout)
        try:
            return json.loads(proc.stdout)
        except ValueError:
            return {"ok": False,
                    "error": proc.stderr.strip()[-300:] or proc.stdout[-300:]}

    def send(self, chat_id: str, text: str, markup: dict) -> dict:
        return self._run(["send-message", "--chat-id", str(chat_id), "--stdin",
                          "--reply-markup", json.dumps(markup)],
                         stdin=text[:4096])

    def edit(self, chat_id: str, message_id: int, text: str,
             markup: dict) -> dict:
        return self._run(["edit-message", "--chat-id", str(chat_id),
                          "--message-id", str(message_id), "--stdin",
                          "--reply-markup", json.dumps(markup)],
                         stdin=text[:4096])

    def answer(self, callback_id: str, text: str | None = None) -> dict:
        args = ["answer-callback", "--id", str(callback_id)]
        if text:
            args += ["--text", text]
        return self._run(args)

    def get_updates(self, offset: int | None, timeout: int = 25) -> dict:
        args = ["get-updates", "--timeout", str(timeout)]
        if offset is not None:
            args += ["--offset", str(offset)]
        return self._run(args, timeout=timeout + 30)


def send_menu(store: Store, api, chat_id: str) -> dict:
    return api.send(chat_id, home_text(store), home_keyboard(store))


def handle_update(store: Store, api, update: dict,
                  allowed_chat: str) -> str:
    """Satu update Telegram -> aksi. Return label aksi (buat log/tes)."""
    msg = update.get("message") or {}
    if msg:
        chat = str((msg.get("chat") or {}).get("id", ""))
        text = (msg.get("text") or "").strip()
        if chat != str(allowed_chat):
            return "ignored-chat"
        if text.split("@")[0] in ("/start", "/menu"):
            send_menu(store, api, chat)
            return "menu-sent"
        return "ignored-text"

    cb = update.get("callback_query") or {}
    if cb:
        cb_msg = cb.get("message") or {}
        chat = str((cb_msg.get("chat") or {}).get("id", ""))
        if chat != str(allowed_chat):
            return "ignored-chat"
        data = cb.get("data") or ""
        message_id = cb_msg.get("message_id")
        if data == "menu:scan":
            api.answer(cb["id"], "Scan jalan, tunggu sebentar…")
            result = run_scan(store)
            text = notify.format_scan_summary(store, result)
            api.edit(chat, message_id, text, back_keyboard())
            return "scan-done"
        api.answer(cb["id"])
        if data == "menu:home":
            text, markup = home_text(store), home_keyboard(store)
        elif data.startswith("cat:"):
            text, markup = category_view(store, data[4:])
        elif data == "rank:sa":
            text, markup = sa_view(store)
        elif data == "menu:reminders":
            text, markup = reminders_view(store)
        elif data == "menu:stats":
            text, markup = stats_view(store)
        else:
            return "ignored-callback"
        api.edit(chat, message_id, text, markup)
        return f"edited:{data}"
    return "ignored"


def _load_offset(path: Path) -> int | None:
    try:
        return int(json.loads(path.read_text())["offset"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _save_offset(path: Path, offset: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"offset": offset}) + "\n")


def poll(store: Store, api=None, offset_path: Path = OFFSET_FILE,
         send_menu_first: bool = False) -> int:
    api = api or HelperApi()
    allowed = notify.chat_id()
    if not allowed:
        print(json.dumps({"ok": False, "error": "chat_id belum "
                          "dikonfigurasi di data/telegram.json"}))
        return 2
    if send_menu_first:
        result = send_menu(store, api, allowed)
        msg_id = (result.get("result") or {}).get("message_id")
        print(json.dumps({"menu_sent": result.get("ok"),
                          "message_id": msg_id}), flush=True)
    offset = _load_offset(offset_path)
    print(f"telegram-menu: poller jalan {datetime.now(notify.WIB):%H:%M:%S} "
          f"WIB, offset={offset}", flush=True)
    while True:
        try:
            result = api.get_updates(offset)
        except Exception as exc:  # jaringan/helper sesaat: coba lagi
            print(f"getUpdates gagal: {exc}", flush=True)
            time.sleep(5)
            continue
        if not result.get("ok"):
            print(f"getUpdates ditolak: {str(result)[:200]}", flush=True)
            time.sleep(5)
            continue
        for update in result.get("result") or []:
            offset = int(update["update_id"]) + 1
            _save_offset(offset_path, offset)
            try:
                action = handle_update(store, api, update, allowed)
            except Exception as exc:
                action = f"error:{exc}"
            print(f"update {update['update_id']}: {action}", flush=True)
