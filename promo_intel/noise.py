"""Noise filter: listicles and article signals are not offers.

A scan result must be a concrete offer with a claimable link, not a
post *about* offers. Rejected here:

- listicle titles: "5 Free Tools...", "10 AI services", "Top 7 apps",
  "The 8 checks before..." — roundups, not one claimable offer;
- Hacker News / dev.to signals whose title states no concrete offer
  (free tier/plan/credits, $0, giveaway, always free, ...). "Show HN:
  a hosting service" is a product launch, not a free offer;
- article-shaped titles (how X works, alternatives, update, tried,
  guide, tips) even when they mention "free".

Official seeds are curated provider pages and never filtered. Epic /
GamerPower / free-for-dev entries are structured offer data, so only
the listicle rule applies to them.
"""
from __future__ import annotations

import re

_LISTICLE_RE = re.compile(
    r"^\s*(?:top\s+)?\d+\s+(?:(?:free|best|great|awesome|online|"
    r"developer|self[- ]hosted|homelab|cli|ai|open[- ]source)\s+){0,3}"
    r"(?:tools?|ai|services?|apps?|websites?|platforms?|alternatives?|"
    r"libraries|frameworks?|apis?|models?|servers?|hosts?|providers?|"
    r"resources?|extensions?|plugins?|sites?|ways?|tips?|tricks?|"
    r"checks?|things?|reasons?|examples?|projects?|repos?|"
    r"open[- ]source\s+\w+)\b"
    r"|^\s*(?:top|best)\s+\d+\b"
    r"|\bthe\s+\d+\s+(?:checks?|things?|ways?|tips?|reasons?)\b"
    r"|\b\d+\s+(?:free\s+)?(?:tools?|ai\s+tools?|services?|apps?)\b"
    r"[^.]{0,40}\b(?:in|for)\s+20\d\d\b",
    re.I)

# Concrete-offer phrases a signal title must state to survive.
_CONCRETE_RE = re.compile(
    r"(free tier|free plan|free account|free credits?|free trial|"
    r"always free|free forever|free hosting|free domain|free server|"
    r"free api|free membership|free license|gratis|\$0(?:\.00)?\b|"
    r"\bgiveaway\b|100%\s*off|no credit card|tanpa kartu|"
    r"free\s+\d+\s*(?:mb|gb|tb|requests?|credits?|tokens?|users?|"
    r"projects?|sites?|domains?)\b)",
    re.I)

# Article/news shapes: reporting about offers, not an offer itself.
_ARTICLE_RE = re.compile(
    r"(\bhow\b[^.]{0,60}\b(?:works?|actually)\b|\balternatives?\b|"
    r"\bupdate\b|\bi (?:actually )?tried\b|\bguide\b|\btips\b|"
    r"\bvs\.?\b|\bcomparison\b|\breview\b|\bchecks?\b|"
    r"\bactually work|\bis .{0,40} enough\?|market insights|"
    r"\bmapped to\b|\bgenerator\b|\bstatic site generator\b|"
    r"\bvideo editor\b|\bphoto|organize decades)",
    re.I)

SIGNAL_SOURCES = {"hackernews", "devto"}

# Piracy / account-sharing: never a legit offer, any source (Gemini params).
_BLOCKED_RE = re.compile(
    r"\b(crack(?:ed|s)?|keygen|nulled|shared accounts?|account sharing|"
    r"premium accounts? free|free premium accounts?)\b", re.I)

# Whitelist override: a concrete claimable event beats article shape.
_WHITELIST_RE = re.compile(
    r"(\bgiveaway\b|100%\s*off|free license|lisensi gratis|"
    r"klaim gratis|free to keep)", re.I)

# Blog/news URL shapes from signal sources are articles, not claim pages.
_BLOG_URL_RE = re.compile(
    r"/(blog|news|articles?|posts?|stories|magazine)/|"
    r"\b(medium\.com|substack\.com|dev\.to)\b", re.I)

_URL_RE = re.compile(r"https?://([^/\s)\]]+)", re.I)


def noise_reason(title: str, source: str, url: str = "",
                 description: str = "") -> str | None:
    """Why this result is noise, or None when it may be a real offer."""
    title = (title or "").strip()
    if _BLOCKED_RE.search(title) or _BLOCKED_RE.search(description or ""):
        return "kata terlarang (crack/keygen/nulled/shared account)"
    if source == "official-seeds":
        return None
    if _LISTICLE_RE.search(title):
        return "judul listicle (daftar tools/AI/service), bukan satu penawaran"
    # >4 distinct outbound vendor domains in the text = roundup suspect.
    vendors = {h.lower().removeprefix("www.")
               for h in _URL_RE.findall(description or "")}
    if len(vendors) > 4:
        return f"listicle suspect: {len(vendors)} domain vendor outbound"
    if source in SIGNAL_SOURCES:
        if url and _BLOG_URL_RE.search(url) \
                and not _WHITELIST_RE.search(title):
            return "URL blog/artikel, bukan halaman klaim resmi"
        if _ARTICLE_RE.search(title) and not _WHITELIST_RE.search(title):
            return "postingan artikel/berita, bukan penawaran konkret"
        if not _CONCRETE_RE.search(title):
            return ("sinyal HN/dev.to tanpa penawaran konkret "
                    "(free tier/credits/$0/giveaway) di judul")
    return None


def is_noise(offer) -> str | None:
    return noise_reason(getattr(offer, "title", ""),
                        getattr(offer, "source", ""),
                        getattr(offer, "url", ""),
                        getattr(offer, "description", ""))
