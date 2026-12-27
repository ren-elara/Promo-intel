"""Scan orchestration: run adapters, dedup via store, verify official pages,
archive expired. A failed source is logged with its error — never papered
over with invented offers.
"""
from __future__ import annotations

import urllib.request

from .models import Offer
from .sources import ADAPTERS, UA
from .store import Store


def verify_url(url: str, timeout: int = 8) -> bool:
    """Official page reachable (2xx/3xx) = verified. Anything else is not."""
    try:
        req = urllib.request.Request(url, headers=UA, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(512)
            return 200 <= r.status < 400
    except Exception:
        return False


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
            if verify and not offer.verified and len(to_verify) < verify_limit:
                to_verify.append(offer)
        store.log_scan(name, len(offers), new, None)
        summary["sources"][name] = {"found": len(offers), "new": new}
        summary["found"] += len(offers)
        summary["new"] += new

    verified = 0
    for offer in to_verify:
        if verify_url(offer.url):
            offer.verified = True
            store.upsert(offer)
            verified += 1
    summary["verified_now"] = verified
    summary["archived_expired"] = store.archive_expired()
    summary["stats"] = store.stats()
    return summary
