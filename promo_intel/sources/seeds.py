"""Curated official free-tier programs. Every URL is the provider's own
page and gets reachability-verified during scan like any other offer;
terms/prices are deliberately NOT asserted here — the official page is
the source of truth, so requirements say exactly that.
"""
from __future__ import annotations

from ..models import Offer

# (title, category, official url)
SEEDS = [
    ("Oracle Cloud Always Free", "server_cloud",
     "https://www.oracle.com/cloud/free/"),
    ("Google Cloud Free Tier", "server_cloud",
     "https://cloud.google.com/free"),
    ("AWS Free Tier", "server_cloud",
     "https://aws.amazon.com/free/"),
    ("Microsoft Azure free account", "server_cloud",
     "https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account"),
    ("Cloudflare Free plan", "domain_hosting",
     "https://www.cloudflare.com/plans/free/"),
    ("Vercel Hobby plan", "domain_hosting",
     "https://vercel.com/pricing"),
    ("Netlify Starter plan", "domain_hosting",
     "https://www.netlify.com/pricing/"),
    ("Supabase Free plan", "api_token",
     "https://supabase.com/pricing"),
    ("Neon Free plan", "api_token",
     "https://neon.tech/pricing"),
    ("MongoDB Atlas free cluster", "api_token",
     "https://www.mongodb.com/pricing"),
    ("Google AI Studio — free tier API", "ai_membership",
     "https://aistudio.google.com/"),
    ("Hugging Face — akun gratis & Inference Providers", "ai_membership",
     "https://huggingface.co/pricing"),
    ("OpenRouter — model gratis", "ai_membership",
     "https://openrouter.ai/models?max_price=0"),
    ("GitHub Free plan", "platform_membership",
     "https://github.com/pricing"),
    ("Notion Free plan", "platform_membership",
     "https://www.notion.com/pricing"),
    ("Figma Starter plan", "platform_membership",
     "https://www.figma.com/pricing/"),
]


def official_seeds() -> list[Offer]:
    return [Offer(
        title=title, category=category, url=url, source="official-seeds",
        description="Program gratis resmi penyedia; detail kuota & syarat "
                    "di halaman resmi (berubah sewaktu-waktu).",
        requirements="Cek syarat, batas kuota, dan kebutuhan kartu di halaman resmi.",
        permanent=True, verified=False,
        warnings={"new_user_only": True},
    ) for title, category, url in SEEDS]
