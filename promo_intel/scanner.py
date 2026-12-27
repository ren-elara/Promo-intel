"""Scan orchestration: run adapters, dedup via store, verify claim
tutorials against official pages (verify.py, tiered), archive expired.
A failed source is logged with its error — never papered over with
invented offers.
"""
from __future__ import annotations

from .models import Offer
from .sources import ADAPTERS
from .store import Store
from .verify import verify_many, verify_offer  # noqa: F401  (re-export)


def scan(store: Store, sources: list[str] | None = None,
         verify: bool = True, verify_limit: int = 60) -> dict:
    names = sources or list(ADAPTERS)
    summary = {"sources": {}, "found": 0, "new": 0, "archived_expired": 0}
    to_verify: list[Offer] = []
    for name in names:
        adapter = ADAPTERS.get(name)
        if adapter is None:
            summary["sources"][name] = {"error": "unknown source"}
            continue
        try:
            offers = adapter()
        except Exception as exc:  # recorded honestly, scan continues
            store.log_scan(name, 0, 0, f"{type(exc).__name__}: {exc}")
            summary["sources"][name] = {"found": 0, "new": 0, "error": str(exc)}
            continue
        new = 0
        for offer in offers:
            if store.upsert(offer):
                new += 1
            if verify and offer.verification_status != "terverifikasi" \
                    and len(to_verify) < verify_limit:
                to_verify.append(offer)
        store.log_scan(name, len(offers), new, None)
        summary["sources"][name] = {"found": len(offers), "new": new}
        summary["found"] += len(offers)
        summary["new"] += new

    # Tiered tutorial verification; rank is recomputed on upsert, so an
    # unverified offer can never keep a rank its evidence does not earn.
    summary["verification"] = verify_many(to_verify) if to_verify else {}
    for offer in to_verify:
        store.upsert(offer)
    summary["verified_now"] = summary["verification"].get("terverifikasi", 0)
    summary["archived_expired"] = store.archive_expired()
    summary["stats"] = store.stats()
    return summary
