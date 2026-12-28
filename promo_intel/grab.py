"""Grab pass: for surviving offers, pin the official claim link and a
product-function description, then re-run claim-tutorial verification
against the official page (verify.py). Steps are only ever copied from
the page itself; a page that cannot be fetched (e.g. DNS resolving to
a non-public fake IP) is recorded as evidence, never papered over.
Already-proven offers (sebagian/terverifikasi) are not re-checked, so
a transient DNS failure cannot downgrade earned evidence.
"""
from __future__ import annotations

from .models import Offer
from .sources.seeds import SEEDS
from .verify import verify_many

PRIORITY_CATEGORIES = ("ai_membership", "api_token", "domain_hosting",
                       "server_cloud", "platform_membership")

_SEED_DESC = {url: desc for _t, _c, url, desc in SEEDS}
_GENERIC_DESC = ("Program gratis resmi penyedia", "Sinyal dari Hacker News",
                 "Artikel komunitas")
# Function stated in the surviving signal's own title; nothing added.
_TITLE_DESC = {
    "cloro.dev": "API SERP dan AI web scraping dengan free tier "
                 "(fungsi dari judul Show HN; halaman resmi belum terverifikasi).",
    "zipsite.eu": "Hosting situs statis gratis 100MB di EU untuk proyek "
                  "pribadi (fungsi dari judul Show HN; halaman resmi "
                  "belum terverifikasi).",
}


def _host(url: str) -> str:
    return url.split("/")[2].lower() if "://" in url else ""


def grab(store, *, categories=PRIORITY_CATEGORIES, verify: bool = True) -> dict:
    rows = [d for d in store.offers() if d["category"] in categories]
    offers = [Offer.from_dict(d) for d in rows]
    claim_filled = desc_filled = 0
    for offer in offers:
        if not offer.claim_url:
            offer.claim_url = offer.url  # official/product link from source
            claim_filled += 1
        desc = (offer.description or "").strip()
        if offer.url in _SEED_DESC and desc != _SEED_DESC[offer.url]:
            offer.description = _SEED_DESC[offer.url]
            desc_filled += 1
        elif not desc or desc.startswith(_GENERIC_DESC):
            offer.description = _TITLE_DESC.get(
                _host(offer.url),
                f"{offer.title.split(' — ')[0]} — penawaran gratis; "
                "fungsi detail di halaman resmi tautan klaim.")
            desc_filled += 1
    to_verify = [o for o in offers if o.verification_status == "belum"] \
        if verify else []
    counts = verify_many(to_verify) if to_verify else {}
    for offer in offers:
        store.upsert(offer)
    return {
        "grabbed": len(offers),
        "claim_url_filled": claim_filled,
        "description_filled": desc_filled,
        "verified_attempted": len(to_verify),
        "verification": counts,
        "with_claim_steps": sum(1 for o in offers if o.claim_steps),
        "with_claim_url": sum(1 for o in offers if o.claim_url),
        "with_description": sum(1 for o in offers if o.description.strip()),
    }
