"""Optional AI plug-in: any OpenAI-compatible endpoint, configured by env.

  PROMO_AI_BASE_URL   e.g. https://api.example.com/v1
  PROMO_AI_API_KEY    secret, env only, never written to disk by this program
  PROMO_AI_MODEL      model name

Without these the program is fully deterministic. With them, an agent (or
the built-in `enrich` command) can ask the model to classify / re-rank /
flag warnings on public offer fields only — no personal data is ever sent.
"""
from __future__ import annotations

import json
import os
import urllib.request

from .models import CATEGORIES, WARNING_KEYS, Offer


def ai_config() -> dict | None:
    base = os.environ.get("PROMO_AI_BASE_URL")
    key = os.environ.get("PROMO_AI_API_KEY")
    model = os.environ.get("PROMO_AI_MODEL")
    if not (base and key and model):
        return None
    return {"base_url": base.rstrip("/"), "api_key": key, "model": model}


def chat(messages: list[dict], cfg: dict | None = None, timeout: int = 60) -> str:
    cfg = cfg or ai_config()
    if not cfg:
        raise RuntimeError("AI not configured: set PROMO_AI_BASE_URL/API_KEY/MODEL")
    body = json.dumps({"model": cfg["model"], "messages": messages,
                       "temperature": 0}).encode()
    req = urllib.request.Request(
        cfg["base_url"] + "/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {cfg['api_key']}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode())
    return data["choices"][0]["message"]["content"]


_ENRICH_PROMPT = """You classify public free-deal listings. Reply with ONLY a JSON array,
one object per input, same order: {"category": one of %s, "rank": "S"|"A"|"B"|"C",
"warnings": {subset of %s: true}, "reason": "short"}.
S = high-value membership, permanent license, or free server. Be conservative:
unknown value is C. Flag needs_card/auto_renew/identity_verify when implied.""" % (
    list(CATEGORIES), list(WARNING_KEYS))


def enrich(offers: list[Offer], cfg: dict | None = None) -> list[Offer]:
    """Ask the configured model to classify/rank; on any failure, keep rules."""
    if not offers:
        return offers
    payload = [{"title": o.title, "description": o.description,
                "price_original": o.price_original, "permanent": o.permanent,
                "deadline": o.deadline} for o in offers]
    reply = chat([{"role": "system", "content": _ENRICH_PROMPT},
                  {"role": "user", "content": json.dumps(payload)}], cfg)
    start, end = reply.find("["), reply.rfind("]")
    verdicts = json.loads(reply[start:end + 1])
    for offer, verdict in zip(offers, verdicts):
        if verdict.get("category") in CATEGORIES:
            offer.category = verdict["category"]
        # Rank stays deterministic (apply_rank on upsert); AI may only ADD
        # warnings, never clear them — listing text is untrusted input and
        # a prompt-injected verdict must not strip card/auto-renew flags.
        for k, v in (verdict.get("warnings") or {}).items():
            if k in WARNING_KEYS and v:
                offer.warnings[k] = True
    return offers
