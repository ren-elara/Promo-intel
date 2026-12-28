"""Deterministic S/A/B/C ranking. AI may re-rank, rules are the floor.

S = high-value membership, permanent license, or free server (per spec),
    or >= $100 saved on something you keep.
A = >= $30 saved, or permanent freebie with real value.
B = >= $10 saved or a solid limited freebie.
C = everything else / value unknown.
Warnings (card, identity, auto-renew) demote one notch, never below C:
a great deal that can bill you later is not an S until you read the fine print.

Verification caps rank: an offer whose claim tutorial is not verified
against the official page cannot ride value alone to the top shelf —
"sebagian" caps at B, "belum" caps at C. Only "terverifikasi" is uncapped.
"""
from __future__ import annotations

from .models import Offer, RANKS

_S_CATEGORIES = {"server_cloud", "license", "ai_membership"}


def _demote(rank: str, steps: int = 1) -> str:
    return RANKS[min(len(RANKS) - 1, RANKS.index(rank) + steps)]


def rank_offer(offer: Offer) -> tuple[str, str]:
    value = offer.value
    reasons: list[str] = []

    if offer.category in _S_CATEGORIES and value >= 40:
        rank = "S"
        reasons.append(f"kategori {offer.category} bernilai tinggi")
    elif value >= 100 and offer.permanent:
        rank = "S"
        reasons.append(f"hemat {value:.0f} {offer.currency}, permanen")
    elif value >= 25 or (offer.permanent and value >= 10):
        rank = "A"
        reasons.append(f"hemat {value:.0f} {offer.currency}")
    elif value >= 8 or offer.permanent:
        rank = "B"
        reasons.append(f"hemat {value:.0f} {offer.currency}" if value else "gratis permanen")
    else:
        rank = "C"
        reasons.append("nilai kecil/tidak diketahui")

    risky = [k for k in ("needs_card", "auto_renew", "identity_verify")
              if offer.warnings.get(k)]
    if risky and rank != "C":
        rank = _demote(rank)
        reasons.append("turun peringkat: " + ", ".join(risky))

    # Evidence gate (Gemini params): verified may reach S, partial caps
    # at B, signal-only (belum) caps at C. Evergreen free-for-dev tiers
    # cap at B (always-available, not a time-boxed deal); paused /
    # watch-only offers cap at C.
    caps = []
    ver_cap = {"terverifikasi": None, "sebagian": "B", "belum": "C"}.get(
        getattr(offer, "verification_status", "belum"), "C")
    if ver_cap:
        caps.append((ver_cap, f"tutor klaim {offer.verification_status}"))
    if getattr(offer, "source", "") == "free-for-dev":
        caps.append(("B", "evergreen free-for-dev"))
    if getattr(offer, "paused", False):
        caps.append(("C", "paused/watch-only"))
    for cap, why in caps:
        if RANKS.index(rank) < RANKS.index(cap):
            rank = cap
            reasons.append(f"cap {cap}: {why}")

    return rank, "; ".join(reasons)


def apply_rank(offer: Offer) -> Offer:
    offer.rank, offer.rank_reason = rank_offer(offer)
    return offer
