"""Scan orchestration: run adapters, dedup via store, verify claim
tutorials against official pages (verify.py, tiered), archive expired.
A failed source is logged with its error — never papered over with
invented offers.
"""
from __future__ import annotations

from .models import Offer, canonical_url, root_domain
from .noise import is_noise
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
        # Noise gate: listicles / article signals never reach the store.
        kept = [o for o in offers if not is_noise(o)]
        filtered = len(offers) - len(kept)
        # Within-batch dedup on canonical URL (tracking stripped);
        # evergreen free-for-dev additionally dedups per root domain so
        # one vendor's many sub-pages cannot flood the bucket.
        seen_urls, seen_roots, deduped = set(), set(), []
        for o in kept:
            canon = canonical_url(o.claim_url or o.url)
            if canon in seen_urls:
                continue
            if o.source == "free-for-dev":
                root = root_domain(o.url)
                if root in seen_roots:
                    continue
                seen_roots.add(root)
            seen_urls.add(canon)
            deduped.append(o)
        summary["deduped"] = summary.get("deduped", 0) + len(kept) - len(deduped)
        kept = deduped
        new = 0
        for offer in kept:
            if store.upsert(offer):
                new += 1
            if verify and offer.verification_status != "terverifikasi":
                to_verify.append(offer)
        store.log_scan(name, len(kept), new, None)
        summary["sources"][name] = {"found": len(kept), "new": new,
                                    "filtered_noise": filtered}
        summary["found"] += len(kept)
        summary["new"] += new
        summary["filtered_noise"] = summary.get("filtered_noise", 0) + filtered

    # Tiered tutorial verification; rank is recomputed on upsert, so an
    # unverified offer can never keep a rank its evidence does not earn.
    # Fair queue: never-checked first, then oldest check, round-robin across
    # sources so early adapters cannot starve later ones every scan.
    to_verify.sort(key=lambda o: (o.verification_checked_at is not None,
                                  o.verification_checked_at or ""))
    by_source: dict[str, list[Offer]] = {}
    for o in to_verify:
        by_source.setdefault(o.source, []).append(o)
    picked: list[Offer] = []
    while len(picked) < verify_limit and any(by_source.values()):
        for queue in by_source.values():
            if queue and len(picked) < verify_limit:
                picked.append(queue.pop(0))
    to_verify = picked
    summary["verification"] = verify_many(to_verify) if to_verify else {}
    for offer in to_verify:
        store.upsert(offer)
    summary["verified_now"] = summary["verification"].get("terverifikasi", 0)
    summary["archived_expired"] = store.archive_expired()
    # TTL: signal-source offers not re-seen for 14 days are stale news,
    # not deals. Evergreen/seeds/structured sources keep their own rules.
    summary["archived_stale"] = store.archive_stale(
        ("hackernews", "devto"), days=14)
    summary["stats"] = store.stats()
    return summary
