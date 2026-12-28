"""SQLite store. Offers and the user's own state live in separate tables:
scans never overwrite claimed/collected, and user state never invents offers.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import Offer, iso, parse_iso, utcnow
from .rank import apply_rank

SCHEMA = """
CREATE TABLE IF NOT EXISTS offers (
  id TEXT PRIMARY KEY, title TEXT, category TEXT, url TEXT, source TEXT,
  payload TEXT NOT NULL, rank TEXT, deadline TEXT, permanent INTEGER,
  status TEXT, first_seen TEXT, last_seen TEXT
);
CREATE TABLE IF NOT EXISTS user_state (
  offer_id TEXT PRIMARY KEY, claimed INTEGER DEFAULT 0, collected INTEGER DEFAULT 0,
  claimed_at TEXT, renew_at TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS scan_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, source TEXT,
  found INTEGER, new INTEGER, error TEXT
);
"""


class Store:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.db_path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    # -- offers ---------------------------------------------------------
    def upsert(self, offer: Offer) -> bool:
        """Insert or refresh an offer. Returns True if it is brand new."""
        apply_rank(offer)
        row = self.db.execute("SELECT first_seen FROM offers WHERE id=?",
                              (offer.id,)).fetchone()
        is_new = row is None
        if not is_new:
            offer.first_seen = row["first_seen"]
        offer.last_seen = iso(utcnow())
        offer.status = "archived" if offer.is_expired() else "active"
        self.db.execute(
            """INSERT INTO offers VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET title=excluded.title,
                 category=excluded.category, url=excluded.url,
                 source=excluded.source, payload=excluded.payload,
                 rank=excluded.rank, deadline=excluded.deadline,
                 permanent=excluded.permanent, status=excluded.status,
                 last_seen=excluded.last_seen""",
            (offer.id, offer.title, offer.category, offer.url, offer.source,
             json.dumps(offer.to_dict()), offer.rank, offer.deadline,
             int(offer.permanent), offer.status, offer.first_seen, offer.last_seen))
        self.db.commit()
        return is_new

    def archive_noise(self, reasons: dict[str, str]) -> int:
        """Archive proven-noise offers by id; never deletes, keeps state."""
        archived = 0
        for offer_id, reason in reasons.items():
            row = self.db.execute(
                "SELECT payload FROM offers WHERE id=? AND status='active'",
                (offer_id,)).fetchone()
            if row is None:
                continue
            d = json.loads(row["payload"])
            d["status"] = "archived"
            ev = d.get("verification_evidence") or []
            ev.append(f"diarsipkan sebagai noise: {reason}")
            d["verification_evidence"] = ev
            self.db.execute(
                "UPDATE offers SET status='archived', payload=? WHERE id=?",
                (json.dumps(d), offer_id))
            archived += 1
        self.db.commit()
        return archived

    def offer_by_id(self, offer_id: str) -> dict | None:
        for d in self.offers():
            if d["id"] == offer_id:
                return d
        return None

    def archive_offer(self, offer_id: str, reason: str) -> bool:
        """Archive one offer (e.g. user tapped Expired? in the menu)."""
        return self.archive_noise({offer_id: reason}) == 1

    def archive_stale(self, sources: tuple[str, ...], days: int,
                      now: datetime | None = None) -> int:
        """TTL for signal sources: not re-seen in `days` -> archived.
        Evergreen/seed sources are never passed here."""
        now = now or utcnow()
        cutoff = iso(now - timedelta(days=days))
        marks = ",".join("?" * len(sources))
        cur = self.db.execute(
            f"""UPDATE offers SET status='archived'
                WHERE status='active' AND permanent=0
                  AND source IN ({marks}) AND last_seen < ?""",
            (*sources, cutoff))
        self.db.commit()
        return cur.rowcount

    def archive_expired(self, now: datetime | None = None) -> int:
        now = now or utcnow()
        cur = self.db.execute(
            """UPDATE offers SET status='archived'
               WHERE status='active' AND permanent=0 AND deadline IS NOT NULL
                 AND deadline <= ?""", (iso(now),))
        self.db.commit()
        return cur.rowcount

    def offers(self, *, status: str = "active", category: str | None = None,
               query: str | None = None) -> list[dict]:
        rows = self.db.execute(
            "SELECT payload FROM offers WHERE status=?", (status,)).fetchall()
        out = []
        state = {r["offer_id"]: dict(r) for r in
                 self.db.execute("SELECT * FROM user_state")}
        for r in rows:
            d = json.loads(r["payload"])
            if category and d["category"] != category:
                continue
            if query and query.lower() not in (
                    d["title"] + " " + d.get("description", "")).lower():
                continue
            s = state.get(d["id"], {})
            d["claimed"] = bool(s.get("claimed"))
            d["collected"] = bool(s.get("collected"))
            d["claimed_at"] = s.get("claimed_at")
            d["renew_at"] = s.get("renew_at")
            out.append(d)
        rank_order = {"S": 0, "A": 1, "B": 2, "C": 3}
        out.sort(key=lambda d: (rank_order.get(d["rank"], 9),
                                -(d.get("value") or 0), d["title"].lower()))
        return out

    def sections(self, now: datetime | None = None) -> dict[str, list[dict]]:
        """The six shelves of the site, computed from real state only."""
        now = now or utcnow()
        from zoneinfo import ZoneInfo
        today = now.astimezone(ZoneInfo("Asia/Jakarta")).date()
        active = self.offers()
        claimed = [d for d in self.offers(status="active") + self.offers(status="archived")
                   if d["claimed"]]
        seen, claimed_unique = set(), []
        for d in claimed:
            if d["id"] not in seen:
                seen.add(d["id"]); claimed_unique.append(d)

        def deadline_in(d, hours):
            dl = parse_iso(d.get("deadline"))
            return bool(dl and now < dl <= now + timedelta(hours=hours))

        return {
            "today": [d for d in active
                      if parse_iso(d["first_seen"]) and
                      parse_iso(d["first_seen"]).astimezone(ZoneInfo("Asia/Jakarta")).date() == today],
            "big": [d for d in active if d["rank"] in ("S", "A")],
            "expiring": sorted([d for d in active if deadline_in(d, 72)],
                               key=lambda d: d["deadline"]),
            "permanent": [d for d in active if d["permanent"]],
            "claimed": claimed_unique,
            "collection": [d for d in active if d["collected"]],
        }

    # -- user state -----------------------------------------------------
    def set_state(self, offer_id: str, *, claimed=None, collected=None,
                  renew_at: str | None = None) -> dict:
        row = self.db.execute("SELECT * FROM user_state WHERE offer_id=?",
                              (offer_id,)).fetchone()
        cur = dict(row) if row else {"claimed": 0, "collected": 0,
                                     "claimed_at": None, "renew_at": None}
        if claimed is not None:
            cur["claimed"] = int(claimed is True)
            cur["claimed_at"] = iso(utcnow()) if claimed else None
        if collected is not None:
            cur["collected"] = int(collected is True)
        if renew_at is not None:
            cur["renew_at"] = renew_at
        self.db.execute(
            """INSERT INTO user_state VALUES (?,?,?,?,?,?)
               ON CONFLICT(offer_id) DO UPDATE SET claimed=excluded.claimed,
                 collected=excluded.collected, claimed_at=excluded.claimed_at,
                 renew_at=excluded.renew_at, updated_at=excluded.updated_at""",
            (offer_id, cur["claimed"], cur["collected"], cur["claimed_at"],
             cur["renew_at"], iso(utcnow())))
        self.db.commit()
        return {"offer_id": offer_id, "claimed": bool(cur["claimed"]),
                "collected": bool(cur["collected"]),
                "claimed_at": cur["claimed_at"], "renew_at": cur["renew_at"]}

    # -- scan bookkeeping / reminders ------------------------------------
    def log_scan(self, source: str, found: int, new: int, error: str | None):
        self.db.execute("INSERT INTO scan_runs(started_at,source,found,new,error)"
                        " VALUES (?,?,?,?,?)",
                        (iso(utcnow()), source, found, new, error))
        self.db.commit()

    def reminders(self, now: datetime | None = None) -> list[dict]:
        """24h-before-deadline and 24h-before-auto-renew-cancel reminders."""
        now = now or utcnow()
        out = []
        for d in self.offers():
            dl = parse_iso(d.get("deadline"))
            if dl and not d["claimed"] and now < dl <= now + timedelta(hours=24):
                out.append({"type": "deadline_24h", "offer_id": d["id"],
                            "title": d["title"], "at": d["deadline"], "url": d["url"],
                            "description": d.get("description", "")})
            renew = parse_iso(d.get("renew_at"))
            if d["claimed"] and d["warnings"].get("auto_renew") and renew \
                    and now < renew <= now + timedelta(hours=24):
                out.append({"type": "cancel_auto_renew_24h", "offer_id": d["id"],
                            "title": d["title"], "at": d["renew_at"], "url": d["url"],
                            "description": d.get("description", "")})
        return out

    def stats(self) -> dict:
        by_cat, by_rank, by_ver = {}, {}, {}
        for d in self.offers():
            by_cat[d["category"]] = by_cat.get(d["category"], 0) + 1
            by_rank[d["rank"]] = by_rank.get(d["rank"], 0) + 1
            v = d.get("verification_status", "belum")
            by_ver[v] = by_ver.get(v, 0) + 1
        total = self.db.execute("SELECT COUNT(*) c FROM offers").fetchone()["c"]
        archived = self.db.execute(
            "SELECT COUNT(*) c FROM offers WHERE status='archived'").fetchone()["c"]
        return {"active_by_category": by_cat, "active_by_rank": by_rank,
                "active_by_verification": by_ver,
                "total_known": total, "archived": archived}
