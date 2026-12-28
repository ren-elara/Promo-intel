"""Core data model: one Offer = one free/discounted deal found in public."""
from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

CATEGORIES = {
    "ai_membership": "Membership AI gratis",
    "api_token": "API & token gratis",
    "server_cloud": "Server / cloud PC gratis",
    "domain_hosting": "Domain & hosting gratis",
    "license": "Lisensi permanen software resmi",
    "platform_membership": "Membership platform gratis terbatas",
    "game": "Game gratis Steam/Epic",
    "discount_code": "Diskon tersembunyi & kode redeem",
}

WARNING_KEYS = (
    "needs_card",        # perlu kartu
    "identity_verify",   # verifikasi identitas
    "auto_renew",        # perpanjangan otomatis
    "region_lock",       # wilayah tertentu
    "new_user_only",     # khusus pengguna baru
)

RANKS = ("S", "A", "B", "C")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


_TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "fbclid", "gclid", "msclkid", "ref", "referrer", "source", "mc_cid",
    "mc_eid", "igshid", "_ga",
}


def canonical_url(url: str) -> str:
    """Canonical form for dedup: lowercase host (no www), tracking
    params stripped, fragment dropped, trailing slash trimmed.
    Meaningful query params are kept (sorted) so distinct offer pages
    on one host do not collapse into each other."""
    from urllib.parse import parse_qsl, urlencode, urlsplit
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return (url or "").strip().lower()
    host = (parts.hostname or "").lower().removeprefix("www.")
    if parts.port:
        host = f"{host}:{parts.port}"
    path = re.sub(r"/+$", "", parts.path or "")
    query = urlencode(sorted(
        (k, v) for k, v in parse_qsl(parts.query)
        if k.lower() not in _TRACKING_PARAMS))
    return host + path + (f"?{query}" if query else "")


def root_domain(url: str) -> str:
    """Registrable-ish root domain (last two labels) for evergreen dedup."""
    host = canonical_url(url).split("/")[0].split(":")[0]
    labels = [p for p in host.split(".") if p]
    return ".".join(labels[-2:]) if len(labels) >= 2 else host


def dedup_key(title: str, url: str) -> str:
    """Stable identity for dedup: normalized title + host/path.

    Query is stripped entirely (tracking included) — this exact form
    is load-bearing: changing it would re-id every stored offer and
    duplicate the DB on the next scan. canonical_url() above is the
    finer-grained form for within-batch dedup of new candidates."""
    host = re.sub(r"^https?://(www\.)?", "", url.lower()).split("?")[0].rstrip("/")
    raw = f"{normalize_title(title)}|{host}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


@dataclass
class Offer:
    title: str
    category: str
    url: str                       # official link the user claims through, manually
    source: str                    # adapter name that found it
    description: str = ""
    price_original: float | None = None
    price_promo: float | None = None
    currency: str = "USD"
    requirements: str = ""
    deadline: str | None = None    # ISO-8601 UTC, None = no known deadline
    permanent: bool = False        # free forever / keep forever
    verified: bool = False         # True only when verification_status == terverifikasi
    # Tiered claim-tutorial verification (see verify.py):
    # terverifikasi = official page states free price + claim steps
    # sebagian      = page opened, price/steps/official host unproven
    # belum         = page could not be checked
    verification_status: str = "belum"
    verification_checked_at: str | None = None
    verification_evidence: list = field(default_factory=list)
    claim_steps: list = field(default_factory=list)  # steps from official page
    claim_url: str = ""            # final URL after redirects (real claim page)
    warnings: dict = field(default_factory=lambda: {k: False for k in WARNING_KEYS})
    rank: str = "C"
    rank_reason: str = ""
    first_seen: str | None = None
    last_seen: str | None = None
    status: str = "active"         # active | archived (expired)
    paused: bool = False           # watch_only/paused: rank capped at C

    def __post_init__(self):
        if self.category not in CATEGORIES:
            raise ValueError(f"unknown category: {self.category}")
        for k in WARNING_KEYS:
            self.warnings.setdefault(k, False)
        now = iso(utcnow())
        self.first_seen = self.first_seen or now
        self.last_seen = self.last_seen or now

    @property
    def id(self) -> str:
        return dedup_key(self.title, self.url)

    @property
    def value(self) -> float:
        """Money saved, when both prices are known."""
        if self.price_original is None:
            return 0.0
        if self.currency.upper() not in ("USD", "EUR", "GBP"):
            return 0.0  # thresholds are USD-scale; IDR 150000 is not $150000
        return max(0.0, self.price_original - (self.price_promo or 0.0))

    def is_expired(self, now: datetime | None = None) -> bool:
        dl = parse_iso(self.deadline)
        return bool(dl and dl <= (now or utcnow()) and not self.permanent)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["id"] = self.id
        d["category_label"] = CATEGORIES[self.category]
        d["value"] = self.value
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Offer":
        allowed = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in allowed})
