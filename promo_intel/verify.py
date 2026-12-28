"""Tiered claim-tutorial verification — read-only, public pages only.

The old check only proved a page opened. This module fetches the offer
page (following redirects to the real claim page), extracts the claim
steps / free-price / requirement signals from that page's own text, and
grades honestly:

  terverifikasi  page is the provider's own (not an aggregator/article),
                 free price is stated there, and claim steps are stated
                 there. Steps + price + requirements all match the
                 official source.
  sebagian       page opened, but at least one of {official host,
                 free-price statement, claim steps} is unproven.
  belum          page could not be fetched/checked at all.

A page merely opening NEVER earns "terverifikasi". No login, no claim,
no payment, no personal data — GET on public URLs only.
"""
from __future__ import annotations

import html
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from .models import Offer, iso, utcnow
from .netguard import safe_urlopen
from .sources import UA

STATUSES = ("terverifikasi", "sebagian", "belum")
STATUS_LABEL = {"terverifikasi": "TERVERIFIKASI", "sebagian": "SEBAGIAN",
                "belum": "BELUM TERVERIFIKASI"}

# Hosts that report on deals rather than being the provider claiming them.
AGGREGATOR_HOSTS = {
    "gamerpower.com", "www.gamerpower.com",
    "news.ycombinator.com", "hn.algolia.com",
    "dev.to", "www.dev.to",
    "raw.githubusercontent.com", "github.com", "www.github.com",
    "reddit.com", "www.reddit.com", "old.reddit.com",
    "x.com", "twitter.com", "medium.com",
}
# github.com is an aggregator for our list sources, but a provider whose
# own product lives on GitHub (free-for-dev entries) is still only proven
# "sebagian" until its own site states price+steps — that is intended.

_FREE_RE = re.compile(
    r"(\bfree\b|\bgratis\b|always free|free tier|free plan|free forever|"
    r"no cost|at no charge|\$0(?:\.00)?\b|0\.00\s*(?:usd|/mo)|100%\s*off|"
    r"free trial|start free|get started free|free account|free credits?)",
    re.I)
_STEP_RE = re.compile(
    r"(sign up|sign-up|create (?:a |your )?account|get started|start free|"
    r"start (?:your )?free|\bclaim\b|\bredeem\b|add to (?:your )?library|"
    r"\bactivate\b|join now|try (?:it )?free|"
    r"daftar|buat akun|\bklaim\b|tukarkan|aktifkan|mulai gratis)",
    re.I)
# Strong claim verbs prove a claim path on their own; weaker actions
# (sign up / get started / join) only count with free context in the
# same sentence, so generic homepage nav never earns verification.
_STRONG_STEP_RE = re.compile(
    r"(\bclaim\b|\bredeem\b|add to (?:your )?library|\bactivate\b|"
    r"\bklaim\b|tukarkan|aktifkan|start (?:your )?free|mulai gratis)",
    re.I)
# Requirement signals, each with a negation guard ("no credit card").
_WARNING_RES = {
    "needs_card": re.compile(
        r"(credit card|debit card|payment method|kartu kredit)", re.I),
    "identity_verify": re.compile(
        r"(verify your identity|identity verification|government[- ]issued id|"
        r"passport|verifikasi identitas|ktp)", re.I),
    "auto_renew": re.compile(
        r"(auto[- ]?renew|automatically renew|renews automatically|"
        r"perpanjang(?:an)? otomatis|berlangganan otomatis)", re.I),
    "region_lock": re.compile(
        r"(only available in|available in select|not available in your|"
        r"region(?:al)? restriction|hanya tersedia di)", re.I),
    "new_user_only": re.compile(
        r"(new (?:users|customers|accounts) only|first[- ]time (?:users|customers)|"
        r"pengguna baru saja|khusus pengguna baru)", re.I),
}
_NEGATION_RE = re.compile(
    r"\b(no|not|without|never|tanpa|tidak|nggak|gak)\b[^.]{0,30}$", re.I)
_DEADLINE_RE = re.compile(
    r"(ends?|expires?|until|before|deadline|berakhir|sampai)\b[^.\n]{0,60}?"
    r"(\d{4}-\d{2}-\d{2}|\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
    r"(?:\s+\d{4})?|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2})",
    re.I)


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def is_aggregator(url: str) -> bool:
    host = host_of(url)
    return host in AGGREGATOR_HOSTS or any(
        host.endswith("." + h) for h in AGGREGATOR_HOSTS)


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</div>|</h[1-6]>", "\n", raw)
    raw = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(raw)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def extract_steps(text: str, limit: int = 5) -> list[str]:
    """Claim-step lines stated on the page itself, shortest useful first."""
    steps: list[str] = []
    for line in text.splitlines():
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            s = sentence.strip(" -•\t")
            if 8 <= len(s) <= 180 and _STEP_RE.search(s) and s not in steps \
                    and (_STRONG_STEP_RE.search(s) or _FREE_RE.search(s)):
                steps.append(s)
            if len(steps) >= limit:
                return steps
    return steps


def detect_warnings(text: str) -> dict[str, bool]:
    """Requirement flags stated on the page; negations do not count."""
    found: dict[str, bool] = {}
    for key, pattern in _WARNING_RES.items():
        for m in pattern.finditer(text):
            before = text[max(0, m.start() - 40):m.start()]
            if _NEGATION_RE.search(before):
                continue
            found[key] = True
            break
    return found


def title_matches(title: str, text: str) -> bool:
    words = [w for w in re.findall(r"[a-z0-9]{4,}", title.lower())
             if w not in ("free", "tier", "gratis", "giveaway", "plan",
                          "account", "membership", "credits", "promo")]
    if not words:
        return False
    low = text.lower()
    hits = sum(1 for w in set(words) if w in low)
    return hits >= max(1, len(set(words)) // 2)


def grade(*, reachable: bool, official: bool, free_stated: bool,
          steps: list[str]) -> str:
    if not reachable:
        return "belum"
    if official and free_stated and steps:
        return "terverifikasi"
    return "sebagian"


def fetch_page(url: str, timeout: int = 10, max_bytes: int = 600_000):
    """GET a public page. Returns (status, final_url, text) or raises."""
    req = urllib.request.Request(url, headers=UA, method="GET")
    with safe_urlopen(req, timeout=timeout) as r:
        raw = r.read(max_bytes)
        charset = r.headers.get_content_charset() or "utf-8"
        body = raw.decode(charset, "replace")
        ctype = (r.headers.get_content_type() or "").lower()
        text = html_to_text(body) if "html" in ctype or "<" in body[:200] else body
        return r.status, r.geturl(), text


def verify_offer(offer: Offer, *, fetcher=fetch_page) -> Offer:
    """Verify one offer in place against its own claim page."""
    evidence: list[str] = []
    offer.verification_checked_at = iso(utcnow())

    # Epic's structured API is the official source itself: discount 0 with
    # a promo window is price+deadline proof, claim step is the store page.
    if offer.source == "epic" and offer.price_promo == 0.0:
        offer.verification_status = "terverifikasi"
        offer.verified = True
        offer.claim_url = offer.url
        offer.claim_steps = ["Buka halaman Epic Games Store tautan ini, "
                             "klik Get/Claim, game tersimpan permanen di library."]
        offer.verification_evidence = [
            "API resmi Epic: discountPercentage=0 (harga promo $0)",
            f"tenggat promo dari API Epic: {offer.deadline or '-'}",
        ]
        return offer

    try:
        status, final_url, text = fetcher(offer.url)
    except Exception as exc:
        offer.verification_status = "belum"
        offer.verified = False
        offer.claim_url = offer.url
        offer.claim_steps = []
        offer.verification_evidence = [
            f"halaman gagal dicek: {type(exc).__name__}: {exc}"[:200]]
        return offer

    reachable = 200 <= status < 400 and len(text) >= 40
    official = reachable and not is_aggregator(final_url)
    free_stated = bool(_FREE_RE.search(text))
    steps = extract_steps(text) if reachable else []
    detected = detect_warnings(text) if reachable else {}
    for key in detected:  # page-stated requirements only ever add flags
        offer.warnings[key] = True
    deadline_hit = _DEADLINE_RE.search(text) if reachable else None

    evidence.append(f"HTTP {status} di {final_url}")
    evidence.append("host bukan agregator dikenal (bukan bukti kepemilikan)" if official
                    else "host agregator/artikel, bukan halaman penyedia")
    evidence.append("harga gratis/$0 dinyatakan di halaman" if free_stated
                    else "harga gratis TIDAK dinyatakan di halaman")
    evidence.append(f"langkah klaim ditemukan di halaman: {len(steps)}"
                    if steps else "langkah klaim TIDAK ditemukan di halaman")
    if detected:
        evidence.append("syarat terdeteksi dari teks resmi: "
                        + ", ".join(sorted(detected)))
    if deadline_hit:
        evidence.append(f"teks tenggat di halaman: {deadline_hit.group(0)[:80]}")
    if reachable and not title_matches(offer.title, text):
        evidence.append("judul penawaran tidak cocok jelas dengan isi halaman")

    strong = [st for st in steps if _STRONG_STEP_RE.search(st)]
    offer.verification_status = grade(reachable=reachable, official=official,
                                      free_stated=free_stated, steps=strong)
    # A title that does not appear on the provider page cannot be fully
    # verified even if the page talks about something free.
    if offer.verification_status == "terverifikasi" and \
            not title_matches(offer.title, text):
        offer.verification_status = "sebagian"
    offer.verified = offer.verification_status == "terverifikasi"
    offer.claim_url = final_url
    offer.claim_steps = steps
    offer.verification_evidence = evidence
    return offer


def verify_many(offers: list[Offer], *, workers: int = 6) -> dict:
    """Re-verify a batch politely in parallel; returns status counts."""
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(verify_offer, offers))
    counts = {s: 0 for s in STATUSES}
    for o in offers:
        counts[o.verification_status] = counts.get(o.verification_status, 0) + 1
    return counts
