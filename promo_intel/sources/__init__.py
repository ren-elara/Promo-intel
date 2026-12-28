"""Public-source adapters. Each returns real offers or raises; the scanner
records failures as-is instead of inventing deals. No login, no payment,
no personal data ever leaves this program through a source adapter.
"""
from __future__ import annotations

import json
import re
import urllib.request

from ..models import Offer
from ..netguard import safe_urlopen

UA = {"User-Agent": "promo-intel/1.0 (personal deal scanner)"}


def fetch_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers=UA)
    with safe_urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(2_000_000).decode("utf-8", "replace"))


def fetch_text(url: str, timeout: int = 25) -> str:
    req = urllib.request.Request(url, headers=UA)
    with safe_urlopen(req, timeout=timeout) as r:
        return r.read(2_000_000).decode("utf-8", "replace")


def money(text) -> float | None:
    if text is None:
        return None
    m = re.search(r"[\d][\d,]*\.?\d*", str(text).replace(",", ""))
    return float(m.group()) if m else None


# ---------------------------------------------------------------- Epic
def epic_free_games() -> list[Offer]:
    url = ("https://store-site-backend-static-ipv4.ak.epicgames.com/"
           "freeGamesPromotions?locale=en-US&country=US&allowCountries=US")
    data = fetch_json(url)
    elements = data["data"]["Catalog"]["searchStore"]["elements"]
    offers = []
    for el in elements:
        promos = ((el.get("promotions") or {}).get("promotionalOffers") or [])
        for group in promos:
            for promo in group.get("promotionalOffers", []):
                if promo.get("discountSetting", {}).get("discountPercentage") != 0:
                    continue
                price = (el.get("price") or {}).get("totalPrice") or {}
                slug = el.get("productSlug") or el.get("urlSlug") or ""
                offers.append(Offer(
                    title=f"{el['title']} (Epic Games)",
                    category="game", source="epic",
                    url=f"https://store.epicgames.com/en-US/p/{slug}" if slug
                        else "https://store.epicgames.com/en-US/free-games",
                    description=(el.get("description") or "")[:300],
                    price_original=(price.get("originalPrice") or 0) / 100 or None,
                    price_promo=0.0,
                    currency=price.get("currencyCode", "USD"),
                    requirements="Klaim manual di Epic Games Store, simpan permanen di library.",
                    deadline=promo.get("endDate"),
                    permanent=True, verified=True,
                    claim_url=f"https://store.epicgames.com/en-US/p/{slug}" if slug
                        else "https://store.epicgames.com/en-US/free-games",
                    verification_status="terverifikasi",
                ))
    return offers


# ------------------------------------------------------------ GamerPower
def gamerpower() -> list[Offer]:
    data = fetch_json("https://www.gamerpower.com/api/giveaways?platform=pc")
    offers = []
    for item in data[:60]:
        worth = money(item.get("worth"))
        end = item.get("end_date")
        offers.append(Offer(
            title=item["title"], category="game", source="gamerpower",
            url=item.get("open_giveaway_url") or item.get("gamerpower_url", ""),
            description=(item.get("description") or "")[:300],
            price_original=worth, price_promo=0.0,
            requirements=(item.get("instructions") or "")[:300],
            deadline=None if end in (None, "N/A") else end.replace(" ", "T") + "Z",
            permanent=False, verified=False,
            claim_url=item.get("open_giveaway_url") or item.get("gamerpower_url", ""),
        ))
    return [o for o in offers if o.url]


# ------------------------------------------------- free-for-dev (GitHub)
_SECTION_CATEGORY = [
    (r"cloud|server|hosting|paas|iaas|vps", "server_cloud"),
    (r"domain|dns|ssl", "domain_hosting"),
    (r"\bai\b|machine learning|llm", "api_token"),
    (r"api|messaging|email|storage|database|cdn|monitoring|ci|testing|"
     r"authentication|analytics", "api_token"),
]


# Evergreen reject phrases: trial-only / card-walled entries are not
# free tiers (Gemini scanner params).
_FFD_REJECT_RE = re.compile(
    r"\b(free trial only|trial only|credit card required|"
    r"card required|paid plan required|no free (tier|plan))\b", re.I)


def free_for_dev(limit: int = 120) -> list[Offer]:
    """Parse the public free-for-dev list: real free tiers, section = category.

    Evergreen bucket: one entry per root domain, reject phrases above
    skipped before the limit is spent."""
    from ..models import root_domain
    text = fetch_text(
        "https://raw.githubusercontent.com/ripienaar/free-for-dev/master/README.md")
    offers, section, seen_roots = [], "", set()
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        m = re.match(r"\s*[-*]\s+\[([^\]]+)\]\((https?://[^)]+)\)\s*[-–—]?\s*(.*)", line)
        if not m or not section or "table of contents" in section.lower():
            continue
        name, url, desc = m.groups()
        if _FFD_REJECT_RE.search(desc) or _FFD_REJECT_RE.search(name):
            continue
        root = root_domain(url)
        if root in seen_roots:
            continue
        seen_roots.add(root)
        category = next((c for pat, c in _SECTION_CATEGORY
                         if re.search(pat, section, re.I)), "api_token")
        offers.append(Offer(
            title=f"{name} — free tier ({section})",
            category=category, source="free-for-dev", url=url,
            description=desc[:300],
            requirements="Free tier resmi; cek syarat & batas di halaman resmi.",
            permanent=True, verified=False, claim_url=url,
            warnings={"new_user_only": True},
        ))
        if len(offers) >= limit:
            break
    return offers


# ------------------------------------------------------------ Hacker News
_HN_QUERIES = [
    ("free tier AI API credits", "api_token"),
    ("free credits cloud server", "server_cloud"),
    ("free domain hosting", "domain_hosting"),
]


def hacker_news(per_query: int = 8) -> list[Offer]:
    offers = []
    for query, category in _HN_QUERIES:
        q = urllib.request.quote(query)
        data = fetch_json(
            f"https://hn.algolia.com/api/v1/search_by_date?query={q}"
            f"&tags=story&hitsPerPage={per_query}")
        for hit in data.get("hits", []):
            if not hit.get("url") or not hit.get("title"):
                continue
            offers.append(Offer(
                title=hit["title"], category=category, source="hackernews",
                url=hit["url"],
                description="Sinyal dari Hacker News — verifikasi ke halaman resmi sebelum klaim.",
                requirements="Belum terverifikasi; baca halaman resmi.",
                verified=False,
            ))
    return offers


# ---------------------------------------------------------------- dev.to
def devto() -> list[Offer]:
    data = fetch_json("https://dev.to/api/articles?tag=free&per_page=15")
    offers = []
    for art in data:
        title = art.get("title", "")
        if not re.search(r"free|gratis|credit|token|tier", title, re.I):
            continue
        offers.append(Offer(
            title=title, category="api_token", source="devto",
            url=art.get("url", ""),
            description=(art.get("description") or "")[:300],
            requirements="Artikel komunitas — verifikasi ke halaman resmi sebelum klaim.",
            verified=False,
        ))
    return [o for o in offers if o.url]


from .seeds import official_seeds

ADAPTERS = {
    "official-seeds": official_seeds,
    "epic": epic_free_games,
    "gamerpower": gamerpower,
    "free-for-dev": free_for_dev,
    "hackernews": hacker_news,
    "devto": devto,
}
