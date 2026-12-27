"""Nightly markdown report + reminder digest, from stored facts only."""
from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .models import CATEGORIES
from .verify import STATUS_LABEL
from .store import Store

WIB = ZoneInfo("Asia/Jakarta")
WARN_LABEL = {"needs_card": "perlu kartu", "identity_verify": "verifikasi identitas",
              "auto_renew": "perpanjangan otomatis", "region_lock": "wilayah tertentu",
              "new_user_only": "khusus pengguna baru"}


def short_description(d: dict, limit: int = 160) -> str:
    """Deskripsi produk singkat: rapikan spasi, potong di batas kata."""
    text = " ".join(str(d.get("description") or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:")
    return (cut or text[:limit]) + "…"


def _line(d: dict) -> str:
    price = ""
    if d.get("price_original") is not None:
        price = f" — {d['currency']} {d['price_original']:.2f} → {d.get('price_promo') or 0:.2f}"
    dl = f" — tenggat {d['deadline']}" if d.get("deadline") else ""
    warn = [WARN_LABEL[k] for k, v in d["warnings"].items() if v]
    warn_s = f" — peringatan: {', '.join(warn)}" if warn else ""
    ver = STATUS_LABEL.get(d.get("verification_status", "belum"),
                           "BELUM TERVERIFIKASI")
    steps = d.get("claim_steps") or []
    step_s = f"\n  Langkah klaim: {steps[0]}" if steps else ""
    desc = short_description(d)
    desc_s = f"\n  Produk: {desc}" if desc else ""
    return (f"- [{d['rank']}] {d['title']}{price}{dl}{warn_s} — {ver}"
            f"{desc_s}\n  {d.get('claim_url') or d['url']}{step_s}")


def daily_report(store: Store, now: datetime | None = None) -> str:
    now = now or datetime.now(WIB)
    sec = store.sections()
    stats = store.stats()
    parts = [f"# Laporan promo — {now:%Y-%m-%d %H:%M} WIB", "",
             f"Aktif: {sum(stats['active_by_category'].values())} penawaran "
             f"(arsip kedaluwarsa: {stats['archived']}). "
             f"Peringkat: {stats['active_by_rank']}. "
             f"Verifikasi tutor: {stats.get('active_by_verification', {})}.", ""]
    titles = {"today": "Tambahan hari ini", "big": "Penawaran besar (S/A)",
              "expiring": "Segera kedaluwarsa (<72 jam)",
              "permanent": "Gratis permanen", "claimed": "Sudah diklaim",
              "collection": "Koleksi saya"}
    for key, title in titles.items():
        parts.append(f"## {title} ({len(sec[key])})")
        parts += [_line(d) for d in sec[key][:30]] or ["- (kosong)"]
        parts.append("")
    parts.append("## Per kategori")
    for cat, label in CATEGORIES.items():
        parts.append(f"- {label}: {stats['active_by_category'].get(cat, 0)}")
    reminders = store.reminders()
    parts += ["", f"## Pengingat 24 jam ({len(reminders)})"]
    parts += [f"- {r['type']}: {r['title']} @ {r['at']}"
              + (f"\n  Produk: {short_description(r)}"
                 if short_description(r) else "")
              for r in reminders] or ["- (tidak ada)"]
    parts += ["", "Klaim selalu manual oleh user lewat tautan resmi. "
                  "Program ini tidak login, tidak membayar, tidak mengirim data pribadi."]
    return "\n".join(parts) + "\n"
