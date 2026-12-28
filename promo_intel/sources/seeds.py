"""Curated official free-tier programs. Every URL is the provider's own
page and gets reachability-verified during scan like any other offer;
terms/prices are deliberately NOT asserted here — the official page is
the source of truth, so requirements say exactly that. Descriptions
state only what the product does, never quota/price claims.
"""
from __future__ import annotations

from ..models import Offer

# (title, category, official url, product function)
SEEDS = [
    ("Oracle Cloud Always Free", "server_cloud",
     "https://www.oracle.com/cloud/free/",
     "Cloud Oracle: VM, storage, dan database dengan tier Always Free."),
    ("Google Cloud Free Tier", "server_cloud",
     "https://cloud.google.com/free",
     "Cloud Google: compute, storage, dan layanan AI dengan free tier."),
    ("AWS Free Tier", "server_cloud",
     "https://aws.amazon.com/free/",
     "Cloud Amazon: EC2, S3, Lambda, dan layanan lain dengan free tier."),
    ("Microsoft Azure free account", "server_cloud",
     "https://azure.microsoft.com/en-us/pricing/purchase-options/azure-account",
     "Cloud Microsoft: VM, app service, dan database dengan akun gratis."),
    ("Cloudflare Free plan", "domain_hosting",
     "https://www.cloudflare.com/plans/free/",
     "CDN, DNS, dan proteksi DDoS untuk website; plan Free tanpa kartu."),
    ("Vercel Hobby plan", "domain_hosting",
     "https://vercel.com/pricing",
     "Hosting dan deploy frontend/serverless; plan Hobby untuk proyek pribadi."),
    ("Netlify Starter plan", "domain_hosting",
     "https://www.netlify.com/pricing/",
     "Hosting situs statis dan serverless functions; plan Starter gratis."),
    ("Supabase Free plan", "api_token",
     "https://supabase.com/pricing",
     "Backend siap pakai: Postgres, auth, storage, dan API; plan Free."),
    ("Neon Free plan", "api_token",
     "https://neon.tech/pricing",
     "Database Postgres serverless dengan branching; plan Free."),
    ("MongoDB Atlas free cluster", "api_token",
     "https://www.mongodb.com/pricing",
     "Database MongoDB terkelola di cloud; cluster gratis M0."),
    ("Google AI Studio — free tier API", "ai_membership",
     "https://aistudio.google.com/",
     "Playground dan API key model Gemini Google dengan free tier."),
    ("Hugging Face — akun gratis & Inference Providers", "ai_membership",
     "https://huggingface.co/pricing",
     "Hub model/dataset AI dan Inference Providers; akun gratis."),
    ("OpenRouter — model gratis", "ai_membership",
     "https://openrouter.ai/models?max_price=0",
     "Satu API untuk banyak model LLM; filter model berharga $0."),
    ("GitHub Free plan", "platform_membership",
     "https://github.com/pricing",
     "Hosting repo Git, issue, dan Actions; plan Free untuk individu."),
    ("Notion Free plan", "platform_membership",
     "https://www.notion.com/pricing",
     "Workspace catatan, dokumen, dan database; plan Free pribadi."),
    ("Figma Starter plan", "platform_membership",
     "https://www.figma.com/pricing/",
     "Desain UI/UX kolaboratif di browser; plan Starter gratis."),
]


def official_seeds() -> list[Offer]:
    return [Offer(
        title=title, category=category, url=url, source="official-seeds",
        description=desc,
        requirements="Cek syarat, batas kuota, dan kebutuhan kartu di halaman resmi.",
        permanent=True, verified=False,
        claim_url=url,
        warnings={"new_user_only": True},
    ) for title, category, url, desc in SEEDS]
