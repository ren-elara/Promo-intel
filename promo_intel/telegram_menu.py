"""Menu pencet (inline keyboard) Telegram buat Promo Intel.

Desain Home Hub (Gemini "Rancang Scanner Promo", Helium High):
- Home: ringkasan S/A, baru 24j, berakhir <24j, scan berikut;
  tombol [S/A] lebar, [Baru 24j][Segera Habis], [Kategori][Pengingat],
  [Sistem].
- Kategori: grid 2x4 label pendek + counter, Pause per kategori.
- Daftar maks 5/hal + picker angka + pagination; tap angka -> detail
  (fungsi, tutor resmi, CTA URL lebar, Ingatkan/Pause/Expired).
- Sistem: Statistik, Scan sekarang (cooldown 15m), Silent/Mode Pantau.

Callback pendek (<64B), editMessageText, answerCallback paralel
(satu proses helper), cache view per signature DB. Token bot tidak
pernah ada di sini: semua panggilan lewat helper connector Muse
(surrogate vault), sama seperti notify.py. Hanya chat_id
terkonfigurasi yang dilayani. Klaim tetap manual/watch-only.
"""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import notify
from .models import CATEGORIES, parse_iso, utcnow
from .report import short_description
from .scanner import scan as run_scan
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
OFFSET_FILE = ROOT / "data" / "telegram-offset.json"
PREFS_FILE = ROOT / "data" / "menu-prefs.json"
RANK_ORDER = {"S": 0, "A": 1, "B": 2, "C": 3}
PAGE_SIZE = 5
EVERGREEN_MENU_CAP = 5
SCAN_COOLDOWN_MIN = 15
SCAN_HOURS_WIB = (8, 12, 20)

SHORT_LABELS = {
    "ai_membership": "AI Gratis",
    "api_token": "API/Token",
    "server_cloud": "Server/Cloud",
    "domain_hosting": "Domain/Host",
    "license": "Lisensi",
    "platform_membership": "Platform",
    "game": "Game",
    "discount_code": "Diskon/Kode",
}
CAT_KEYS = list(CATEGORIES)

# Tombol menu pojok kiri Telegram (setMyCommands + menu_button commands).
BOT_COMMANDS = [
    {"command": "start", "description": "Menu utama Promo Intel"},
    {"command": "menu", "description": "Menu utama"},
    {"command": "kategori", "description": "Kategori promo"},
    {"command": "sa", "description": "Penawaran S/A"},
    {"command": "baru", "description": "Baru 24 jam"},
    {"command": "habis", "description": "Segera berakhir"},
    {"command": "pengingat", "description": "Pengingat"},
    {"command": "sistem", "description": "Panel sistem"},
    {"command": "scan", "description": "Scan sekarang"},
    {"command": "statistik", "description": "Statistik"},
]


# ---------------------------------------------------------------- prefs
def load_prefs(path: Path = PREFS_FILE) -> dict:
    try:
        prefs = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        prefs = {}
    prefs.setdefault("paused_categories", [])
    prefs.setdefault("silent", False)
    prefs.setdefault("last_menu_scan", None)
    return prefs


def save_prefs(prefs: dict, path: Path = PREFS_FILE) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(prefs, indent=1) + "\n")


# ---------------------------------------------------------------- helpers
def _btn(text: str, data: str) -> dict:
    assert len(data.encode()) <= 64, data
    return {"text": text, "callback_data": data}


def _url_btn(text: str, url: str) -> dict:
    return {"text": text, "url": url}


def _sorted(offers: list[dict]) -> list[dict]:
    return sorted(offers, key=lambda d: (RANK_ORDER.get(d["rank"], 9),
                                         -(d.get("value") or 0),
                                         d["title"].lower()))


def _visible(offers: list[dict], prefs: dict) -> list[dict]:
    paused = set(prefs.get("paused_categories") or [])
    return [d for d in offers if d["category"] not in paused]


def _is_new(d: dict, now: datetime) -> bool:
    seen = parse_iso(d.get("first_seen"))
    return bool(seen and now - timedelta(hours=24) <= seen <= now)


def _expires_soon(d: dict, now: datetime) -> bool:
    dl = parse_iso(d.get("deadline"))
    return bool(dl and now < dl <= now + timedelta(hours=24)
                and not d.get("permanent"))


def next_scan_label(now: datetime | None = None) -> str:
    now_wib = (now or utcnow()).astimezone(notify.WIB)
    for hour in SCAN_HOURS_WIB:
        if now_wib.hour < hour:
            return f"{hour:02d}.00 WIB hari ini"
    return f"{SCAN_HOURS_WIB[0]:02d}.00 WIB besok"


def scope_offers(store: Store, scope: str, prefs: dict,
                 now: datetime | None = None) -> tuple[str, list[dict], int]:
    """(judul, daftar tampil, evergreen tersembunyi) untuk satu scope."""
    now = now or utcnow()
    offers = store.offers()
    hidden_evergreen = 0
    if scope == "sa":
        title = "Penawaran S/A"
        picked = [d for d in _visible(offers, prefs)
                  if d["rank"] in ("S", "A")]
    elif scope == "new":
        title = "Baru 24 jam"
        picked = [d for d in _visible(offers, prefs) if _is_new(d, now)]
    elif scope == "exp":
        title = "Segera habis (<24 jam)"
        picked = sorted(
            (d for d in _visible(offers, prefs) if _expires_soon(d, now)),
            key=lambda d: d["deadline"])
        return title, picked, 0
    elif scope.startswith("c") and scope[1:].isdigit() \
            and int(scope[1:]) < len(CAT_KEYS):
        key = CAT_KEYS[int(scope[1:])]
        title = CATEGORIES[key]
        picked = [d for d in offers if d["category"] == key]
        # Evergreen bucket: maks 5 free-for-dev tampil di menu kategori;
        # sisanya tetap ada di situs/CLI (tidak dihapus dari DB).
        evergreen = [d for d in _sorted(picked)
                     if d.get("source") == "free-for-dev"]
        if len(evergreen) > EVERGREEN_MENU_CAP:
            hidden_evergreen = len(evergreen) - EVERGREEN_MENU_CAP
            keep_ids = {d["id"] for d in evergreen[:EVERGREEN_MENU_CAP]}
            picked = [d for d in picked
                      if d.get("source") != "free-for-dev"
                      or d["id"] in keep_ids]
    else:
        return "Tidak dikenal", [], 0
    return title, _sorted(picked), hidden_evergreen


# ---------------------------------------------------------------- views
def home_view(store: Store, prefs: dict | None = None) -> tuple[str, dict]:
    prefs = prefs if prefs is not None else load_prefs()
    now = utcnow()
    offers = _visible(store.offers(), prefs)
    sa = sum(1 for d in offers if d["rank"] in ("S", "A"))
    new = sum(1 for d in offers if _is_new(d, now))
    exp = sum(1 for d in offers if _expires_soon(d, now))
    paused = prefs.get("paused_categories") or []
    lines = ["Promo Intel",
             f"Aktif {len(offers)} · S/A {sa} · baru 24j {new} · "
             f"berakhir <24j {exp}",
             f"Scan berikut: {next_scan_label(now)} "
             f"(laporan 21.30 WIB)"]
    if paused:
        lines.append("Kategori pause: " + ", ".join(
            SHORT_LABELS.get(k, k) for k in paused))
    if prefs.get("silent"):
        lines.append("Mode Pantau (silent) aktif — notifikasi ditahan.")
    lines.append("Klaim manual lewat tautan resmi.")
    keyboard = {"inline_keyboard": [
        [_btn(f"Penawaran S/A ({sa})", "l:sa:0")],
        [_btn(f"Baru 24j ({new})", "l:new:0"),
         _btn(f"Segera Habis ({exp})", "l:exp:0")],
        [_btn("Kategori", "cats"), _btn("Pengingat", "rem")],
        [_btn("Sistem", "sys")],
    ]}
    return "\n".join(lines), keyboard


def categories_view(store: Store,
                    prefs: dict | None = None) -> tuple[str, dict]:
    prefs = prefs if prefs is not None else load_prefs()
    stats = store.stats()["active_by_category"]
    paused = set(prefs.get("paused_categories") or [])
    rows, row = [], []
    for idx, key in enumerate(CAT_KEYS):
        mark = " ⏸" if key in paused else ""
        row.append(_btn(f"{SHORT_LABELS[key]} ({stats.get(key, 0)}){mark}",
                        f"l:c{idx}:0"))
        if len(row) == 2:
            rows.append(row); row = []
    if row:
        rows.append(row)
    rows.append([_btn("Kembali", "h")])
    text = ("Kategori\nPencet kategori buat daftarnya. "
            "Pause diatur di dalam daftar/detail kategori.")
    return text, {"inline_keyboard": rows}


def list_view(store: Store, scope: str, page: int = 0,
              prefs: dict | None = None) -> tuple[str, dict]:
    prefs = prefs if prefs is not None else load_prefs()
    title, offers, hidden = scope_offers(store, scope, prefs)
    pages = max(1, (len(offers) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(page, 0), pages - 1)
    chunk = offers[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    lines = [f"{title} ({len(offers)}) — hal {page + 1}/{pages}", ""]
    if not chunk:
        lines.append("Tidak ada penawaran aktif di sini sekarang.")
    for i, d in enumerate(chunk, 1):
        lines.append(f"{i}. [{d['rank']}] {d['title']}")
        desc = short_description(d, 110)
        if desc:
            lines.append(f"   {desc}")
    if hidden:
        lines.append(f"\n+{hidden} evergreen free-for-dev lain "
                     "di situs/CLI (menu maks 5).")
    rows = []
    if chunk:
        rows.append([_btn(str(i), f"d:{d['id']}:{scope}:{page}")
                     for i, d in enumerate(chunk, 1)])
    nav = []
    if page > 0:
        nav.append(_btn("‹ Prev", f"l:{scope}:{page - 1}"))
    if page < pages - 1:
        nav.append(_btn("Next ›", f"l:{scope}:{page + 1}"))
    if nav:
        rows.append(nav)
    if scope.startswith("c") and scope[1:].isdigit():
        idx = int(scope[1:])
        key = CAT_KEYS[idx]
        paused = key in (prefs.get("paused_categories") or [])
        rows.append([_btn("▶ Lanjutkan kategori" if paused
                          else "⏸ Pause kategori", f"pc:{idx}:{page}"),
                     _btn("Kategori", "cats")])
    rows.append([_btn("Kembali", "h")])
    return "\n".join(lines)[:4096], {"inline_keyboard": rows}


def detail_view(store: Store, offer_id: str, scope: str, page: int,
                prefs: dict | None = None) -> tuple[str, dict] | None:
    prefs = prefs if prefs is not None else load_prefs()
    d = store.offer_by_id(offer_id)
    if d is None:
        return None
    lines = [f"[{d['rank']}] {d['title']}",
             f"Kategori: {CATEGORIES.get(d['category'], d['category'])}"]
    desc = short_description(d, 300)
    if desc:
        lines.append(f"Fungsi: {desc}")
    if d.get("requirements"):
        lines.append(f"Syarat: {d['requirements']}")
    steps = d.get("claim_steps") or []
    if steps:
        lines.append("Tutor klaim (halaman resmi):")
        lines += [f"{i}. {s}" for i, s in enumerate(steps[:6], 1)]
    else:
        lines.append("Tutor klaim: belum terverifikasi dari halaman resmi.")
    ver = d.get("verification_status", "belum")
    lines.append(f"Verifikasi: {ver}")
    if d.get("deadline"):
        lines.append(f"Tenggat: {d['deadline']}")
    if d.get("permanent"):
        lines.append("Permanen/evergreen.")
    url = d.get("claim_url") or d["url"]
    rows = []
    if url.startswith(("https://", "http://")):
        rows.append([_url_btn("Buka halaman klaim resmi", url)])
    idx = CAT_KEYS.index(d["category"])
    paused = d["category"] in (prefs.get("paused_categories") or [])
    rows.append([
        _btn("🔕 Matikan ingatkan" if d.get("collected") else "🔔 Ingatkan",
             f"rm:{d['id']}:{scope}:{page}"),
        _btn("▶ Lanjutkan kat." if paused else "⏸ Pause kat.",
             f"pc:{idx}:{page}:{d['id']}:{scope}"),
    ])
    rows.append([_btn("Expired?", f"ex:{d['id']}:{scope}:{page}"),
                 _btn("Kembali ke daftar", f"l:{scope}:{page}")])
    return "\n".join(lines)[:4096], {"inline_keyboard": rows}


def system_view(store: Store,
                prefs: dict | None = None) -> tuple[str, dict]:
    prefs = prefs if prefs is not None else load_prefs()
    silent = bool(prefs.get("silent"))
    text = ("Sistem\n"
            f"Mode Pantau (silent): {'aktif' if silent else 'mati'} — "
            "notifikasi scan/laporan ditahan, menu tetap jalan.\n"
            f"Scan manual cooldown {SCAN_COOLDOWN_MIN} menit. "
            "Jadwal tetap 08/12/20 WIB + laporan 21.30.")
    keyboard = {"inline_keyboard": [
        [_btn("Statistik", "stats")],
        [_btn("Scan sekarang", "scan")],
        [_btn("▶ Matikan Mode Pantau" if silent
              else "🔇 Silent / Mode Pantau", "silent")],
        [_btn("Kembali", "h")],
    ]}
    return text, keyboard


def stats_view(store: Store) -> tuple[str, dict]:
    stats = store.stats()
    lines = ["Promo Intel — statistik", ""]
    for key, label in CATEGORIES.items():
        lines.append(f"- {label}: {stats['active_by_category'].get(key, 0)}")
    lines.append(f"\nPeringkat: {stats['active_by_rank']}")
    lines.append(f"Verifikasi: {stats.get('active_by_verification', {})}")
    lines.append(f"Total dikenal: {stats['total_known']}, "
                 f"diarsipkan: {stats['archived']}")
    return "\n".join(lines)[:4096], {"inline_keyboard": [
        [_btn("Sistem", "sys"), _btn("Kembali", "h")]]}


def reminders_view(store: Store) -> tuple[str, dict]:
    return notify.format_reminders(store), {"inline_keyboard": [
        [_btn("Kembali", "h")]]}


def back_keyboard() -> dict:
    return {"inline_keyboard": [[_btn("Kembali", "h")]]}


# ---------------------------------------------------------------- cache
class ViewCache:
    """Cache teks+markup per view di memori poller.

    Invalidasi: signature file DB (mtime+ukuran) berubah — scan/grab
    proses lain ikut terdeteksi — atau invalidate() eksplisit sesudah
    scan/ubah prefs dari menu."""

    def __init__(self):
        self._views: dict[tuple[str, str], tuple[str, dict]] = {}
        self._sig: tuple | None = None
        self._lock = threading.Lock()

    @staticmethod
    def _signature(store: Store) -> tuple:
        try:
            st = os.stat(store.db_path)
            return (str(store.db_path), st.st_mtime_ns, st.st_size)
        except OSError:
            return (str(store.db_path), None, None)

    def get(self, store: Store, key: str, builder) -> tuple[str, dict]:
        sig = self._signature(store)
        with self._lock:
            if sig != self._sig:
                self._views.clear()
                self._sig = sig
            hit = self._views.get((sig[0], key))
            if hit is not None:
                return hit
        view = builder()
        with self._lock:
            if self._sig == sig:
                self._views[(sig[0], key)] = view
        return view

    def invalidate(self) -> None:
        with self._lock:
            self._views.clear()
            self._sig = None

    def prewarm(self, store: Store, prefs_path: Path = PREFS_FILE) -> None:
        prefs = load_prefs(prefs_path)
        self.get(store, "h", lambda: home_view(store, prefs))
        self.get(store, "cats", lambda: categories_view(store, prefs))
        self.get(store, "l:sa:0", lambda: list_view(store, "sa", 0, prefs))
        self.get(store, "sys", lambda: system_view(store, prefs))
        self.get(store, "stats", lambda: stats_view(store))


_CACHE = ViewCache()


# ---------------------------------------------------------------- API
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

    def answer_edit(self, callback_id: str, chat_id: str, message_id: int,
                    text: str, markup: dict) -> dict:
        """answerCallbackQuery + editMessageText dalam SATU proses helper
        (paralel di dalam helper). Helper lama tanpa perintah ini balas
        error; pemanggil fallback ke answer+edit paralel."""
        return self._run(
            ["answer-edit", "--id", str(callback_id),
             "--chat-id", str(chat_id), "--message-id", str(message_id),
             "--stdin", "--reply-markup", json.dumps(markup)],
            stdin=text[:4096])

    def get_updates(self, offset: int | None, timeout: int = 25) -> dict:
        args = ["get-updates", "--timeout", str(timeout)]
        if offset is not None:
            args += ["--offset", str(offset)]
        return self._run(args, timeout=timeout + 30)

    def setup_commands(self, chat_id: str) -> dict:
        """setMyCommands + setChatMenuButton(commands) via helper.
        Helper lama tanpa perintah ini balas error; pemanggil abaikan."""
        commands = self._run(["set-my-commands", "--stdin"],
                             stdin=json.dumps(BOT_COMMANDS))
        button = self._run(["set-chat-menu-button",
                            "--chat-id", str(chat_id)])
        return {"commands": commands, "menu_button": button}


def send_menu(store: Store, api, chat_id: str,
              cache: ViewCache | None = None,
              prefs_path: Path = PREFS_FILE) -> dict:
    cache = cache or _CACHE
    prefs = load_prefs(prefs_path)
    text, markup = cache.get(store, "h", lambda: home_view(store, prefs))
    return api.send(chat_id, text, markup)


def _answer_and_edit(api, callback_id: str, chat: str, message_id: int,
                     text: str, markup: dict) -> None:
    answer_edit = getattr(api, "answer_edit", None)
    if answer_edit is not None:
        result = answer_edit(callback_id, chat, message_id, text, markup)
        if result.get("ok"):
            return
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(api.answer, callback_id),
                   pool.submit(api.edit, chat, message_id, text, markup)]
        for future in futures:
            future.result()


# Callback lama (menu sebelum redesign) tetap dilayani.
_LEGACY = {"menu:home": "h", "rank:sa": "l:sa:0",
           "menu:reminders": "rem", "menu:stats": "stats",
           "menu:scan": "scan"}


def handle_update(store: Store, api, update: dict,
                  allowed_chat: str,
                  cache: ViewCache | None = None,
                  prefs_path: Path = PREFS_FILE) -> str:
    cache = cache or _CACHE
    """Satu update Telegram -> aksi. Return label aksi (buat log/tes)."""
    msg = update.get("message") or {}
    if msg:
        chat = str((msg.get("chat") or {}).get("id", ""))
        text = (msg.get("text") or "").strip()
        if chat != str(allowed_chat):
            return "ignored-chat"
        command = text.split()[0].split("@")[0].lower() if text else ""
        if command in ("/start", "/menu"):
            send_menu(store, api, chat, cache, prefs_path)
            return "menu-sent"
        prefs = load_prefs(prefs_path)
        command_views = {
            "/kategori": ("cats", lambda: categories_view(store, prefs)),
            "/sa": ("l:sa:0", lambda: list_view(store, "sa", 0, prefs)),
            "/baru": ("l:new:0", lambda: list_view(store, "new", 0, prefs)),
            "/habis": ("l:exp:0", lambda: list_view(store, "exp", 0, prefs)),
            "/pengingat": ("rem", lambda: reminders_view(store)),
            "/sistem": ("sys", lambda: system_view(store, prefs)),
            "/statistik": ("stats", lambda: stats_view(store)),
        }
        if command in command_views:
            key, builder = command_views[command]
            text_out, markup = cache.get(store, key, builder)
            api.send(chat, text_out, markup)
            return f"command:{command[1:]}"
        if command == "/scan":
            last = parse_iso(prefs.get("last_menu_scan"))
            if last and utcnow() - last < timedelta(
                    minutes=SCAN_COOLDOWN_MIN):
                wait = SCAN_COOLDOWN_MIN - int(
                    (utcnow() - last).total_seconds() // 60)
                api.send(chat, f"Scan baru saja jalan, coba lagi "
                               f"~{wait} menit.", back_keyboard())
                return "scan-cooldown"
            prefs["last_menu_scan"] = utcnow().isoformat()
            save_prefs(prefs, prefs_path)
            result = run_scan(store)
            cache.invalidate()
            api.send(chat, notify.format_scan_summary(store, result),
                     back_keyboard())
            return "scan-done"
        return "ignored-text"

    cb = update.get("callback_query") or {}
    if not cb:
        return "ignored"
    cb_msg = cb.get("message") or {}
    chat = str((cb_msg.get("chat") or {}).get("id", ""))
    if chat != str(allowed_chat):
        return "ignored-chat"
    data = cb.get("data") or ""
    message_id = cb_msg.get("message_id")
    if data in _LEGACY:
        data = _LEGACY[data]
    elif data.startswith("cat:") and data[4:] in CATEGORIES:
        data = f"l:c{CAT_KEYS.index(data[4:])}:0"
    prefs = load_prefs(prefs_path)

    def show(view, label):
        text, markup = view
        _answer_and_edit(api, cb["id"], chat, message_id, text, markup)
        return label

    if data == "scan":
        last = parse_iso(prefs.get("last_menu_scan"))
        if last and utcnow() - last < timedelta(minutes=SCAN_COOLDOWN_MIN):
            wait = SCAN_COOLDOWN_MIN - int(
                (utcnow() - last).total_seconds() // 60)
            api.answer(cb["id"],
                       f"Scan baru saja jalan, coba lagi ~{wait} menit.")
            return "scan-cooldown"
        api.answer(cb["id"], "Scan jalan, tunggu sebentar…")
        prefs["last_menu_scan"] = utcnow().isoformat()
        save_prefs(prefs, prefs_path)
        result = run_scan(store)
        cache.invalidate()
        text = notify.format_scan_summary(store, result)
        api.edit(chat, message_id, text, back_keyboard())
        return "scan-done"

    if data == "silent":
        prefs["silent"] = not prefs.get("silent")
        save_prefs(prefs, prefs_path)
        cache.invalidate()
        return show(system_view(store, prefs),
                    f"silent:{'on' if prefs['silent'] else 'off'}")

    if data.startswith("pc:"):
        parts = data.split(":")
        idx = int(parts[1]); page = int(parts[2])
        key = CAT_KEYS[idx]
        paused = list(prefs.get("paused_categories") or [])
        if key in paused:
            paused.remove(key)
        else:
            paused.append(key)
        prefs["paused_categories"] = paused
        save_prefs(prefs, prefs_path)
        cache.invalidate()
        if len(parts) >= 5:  # dari detail: kembali ke detail
            view = detail_view(store, parts[3], parts[4], page, prefs)
            if view:
                return show(view, f"pause:{key}")
        return show(list_view(store, f"c{idx}", page, prefs),
                    f"pause:{key}")

    if data.startswith(("rm:", "ex:")):
        kind, offer_id, scope, page = data.split(":")[:4]
        page = int(page)
        if kind == "rm":
            current = store.offer_by_id(offer_id)
            if current is not None:
                store.set_state(offer_id,
                                collected=not current.get("collected"))
            cache.invalidate()
            view = detail_view(store, offer_id, scope, page, prefs)
            if view:
                return show(view, f"remind:{offer_id}")
        else:
            store.archive_offer(offer_id, "ditandai expired dari menu bot")
            cache.invalidate()
            return show(list_view(store, scope, page, prefs),
                        f"expired:{offer_id}")
        api.answer(cb["id"], "Penawaran sudah tidak aktif.")
        return "gone"

    builders = {
        "h": lambda: home_view(store, prefs),
        "cats": lambda: categories_view(store, prefs),
        "sys": lambda: system_view(store, prefs),
        "stats": lambda: stats_view(store),
        "rem": lambda: reminders_view(store),
    }
    if data in builders:
        view = cache.get(store, data, builders[data])
        return show(view, f"edited:{data}")
    if data.startswith("l:"):
        _, scope, page = data.split(":")[:3]
        view = cache.get(store, data,
                         lambda: list_view(store, scope, int(page), prefs))
        return show(view, f"edited:{data}")
    if data.startswith("d:"):
        _, offer_id, scope, page = data.split(":")[:4]
        view = detail_view(store, offer_id, scope, int(page), prefs)
        if view is None:
            api.answer(cb["id"], "Penawaran sudah tidak aktif.")
            return "gone"
        return show(view, f"detail:{offer_id}")
    api.answer(cb["id"])
    return "ignored-callback"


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
    try:
        os.nice(-5)
        nice_note = "nice=-5"
    except (PermissionError, OSError):
        nice_note = "nice=tidak-diizinkan"
    cache = ViewCache()
    cache.prewarm(store)
    setup = getattr(api, "setup_commands", None)
    if setup is not None:
        try:
            result = setup(allowed)
            print(json.dumps({"commands_ok": bool(
                (result.get("commands") or {}).get("ok")),
                "menu_button_ok": bool(
                    (result.get("menu_button") or {}).get("ok"))}),
                flush=True)
        except Exception as exc:
            print(f"setup commands gagal: {exc}", flush=True)
    if send_menu_first:
        result = send_menu(store, api, allowed, cache)
        msg_id = (result.get("result") or {}).get("message_id")
        print(json.dumps({"menu_sent": result.get("ok"),
                          "message_id": msg_id}), flush=True)
    offset = _load_offset(offset_path)
    print(f"telegram-menu: poller jalan {datetime.now(notify.WIB):%H:%M:%S} "
          f"WIB, offset={offset}, {nice_note}, cache prewarm", flush=True)
    while True:
        try:
            result = api.get_updates(offset)
        except Exception as exc:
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
            started = time.perf_counter()
            try:
                action = handle_update(store, api, update, allowed, cache)
            except Exception as exc:
                action = f"error:{exc}"
            ms = (time.perf_counter() - started) * 1000
            stamp = datetime.now(notify.WIB).strftime("%H:%M:%S")
            print(f"{stamp} update {update['update_id']}: {action} "
                  f"{ms:.0f}ms", flush=True)
