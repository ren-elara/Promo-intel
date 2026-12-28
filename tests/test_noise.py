import tempfile
import unittest
from pathlib import Path

from promo_intel.grab import grab
from promo_intel.models import Offer
from promo_intel.models import canonical_url, root_domain
from promo_intel.noise import noise_reason
from promo_intel.rank import rank_offer
from promo_intel.scanner import scan
from promo_intel.store import Store


class NoiseFilterTest(unittest.TestCase):
    def test_listicle_titles_rejected(self):
        for title in ("5 Free Developer Infrastructure Services in 2026",
                      "10 Free Online Tools for Developers",
                      "7 Free CLI Tools That Will Make You Drop Your Terminal",
                      "Top 5 AI apps for students",
                      "Free AI API Tiers: The 8 Checks Before You Depend on One"):
            self.assertIsNotNone(noise_reason(title, "devto"), title)

    def test_signal_without_concrete_offer_rejected(self):
        for title, source in (
                ("Show HN: omina: A Hosting service for selfhosted apps",
                 "hackernews"),
                ("Launch HN: Manufact (YC S25) – MCP Cloud", "hackernews"),
                ("Show HN: Vanity Domain Generator", "hackernews"),
                ("Free Servers I Actually Tried: A, B, C", "devto"),
                ("How Cloudflare Workers' free limits actually work", "devto"),
                ("Free LLM API update (Dec 23, 2026)", "devto")):
            self.assertIsNotNone(noise_reason(title, source), title)

    def test_concrete_signals_survive(self):
        for title, source in (
                ("Show HN: Generous free tier for SERP and AI web scraping",
                 "hackernews"),
                ("Show HN: Zipsite, free 100mb static site hosting",
                 "hackernews"),
                ("Free 578-page dbt eBook from Packt (Christmas giveaway)",
                 "devto"),
                ("$0 credits for new AI API accounts", "hackernews")):
            self.assertIsNone(noise_reason(title, source), title)

    def test_official_seeds_never_filtered(self):
        self.assertIsNone(noise_reason("5 tools plan", "official-seeds"))
        self.assertIsNone(noise_reason("Oracle Cloud Always Free",
                                       "official-seeds"))

    def test_structured_sources_only_listicle_rule(self):
        self.assertIsNone(noise_reason("3on3 FreeStyle Pack Giveaway",
                                       "gamerpower"))
        self.assertIsNone(noise_reason("Workers — free tier (Major Cloud)",
                                       "free-for-dev"))


class GeminiParamsTest(unittest.TestCase):
    def test_blocked_keywords_any_source(self):
        for title in ("Photoshop crack free download",
                      "Keygen for premium software",
                      "Nulled theme pack",
                      "Free shared account Netflix"):
            self.assertIsNotNone(noise_reason(title, "gamerpower"), title)
            self.assertIsNotNone(noise_reason(title, "official-seeds"), title)

    def test_blog_url_and_outbound_vendor_suspect(self):
        self.assertIsNotNone(noise_reason(
            "Free tier for my API", "devto",
            url="https://dev.to/x/free-tier-api"))
        desc = " ".join(f"https://vendor{i}.com/free" for i in range(6))
        self.assertIsNotNone(noise_reason(
            "Free credits roundup", "hackernews",
            url="https://example.com/x", description=desc))

    def test_whitelist_giveaway_beats_article_shape(self):
        self.assertIsNone(noise_reason(
            "Free eBook giveaway: how to claim", "devto",
            url="https://dev.to/x/ebook-giveaway"))

    def test_canonical_url_strips_tracking(self):
        self.assertEqual(
            canonical_url("https://www.Example.com/free/?utm_source=x"
                          "&fbclid=y&plan=free#top"),
            "example.com/free?plan=free")
        self.assertEqual(root_domain("https://app.vendor.co.uk/x"),
                         "co.uk")  # known two-label simplification

    def test_rank_caps_evergreen_and_paused(self):
        evergreen = Offer(title="Cloud free tier", category="server_cloud",
                          url="https://example.com/free",
                          source="free-for-dev", permanent=True,
                          price_original=100.0, price_promo=0.0,
                          verification_status="terverifikasi")
        self.assertEqual(rank_offer(evergreen)[0], "B")
        paused = Offer(title="AI gratis", category="ai_membership",
                       url="https://example.com/ai", source="official-seeds",
                       permanent=True, price_original=100.0,
                       price_promo=0.0, verification_status="terverifikasi",
                       paused=True)
        self.assertEqual(rank_offer(paused)[0], "C")


class CleanAndGrabTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_archive_noise_keeps_record(self):
        offer = Offer(title="5 Free Tools in 2026", category="api_token",
                      url="https://dev.to/x/5-free-tools", source="devto")
        self.store.upsert(offer)
        archived = self.store.archive_noise(
            {offer.id: noise_reason(offer.title, offer.source)})
        self.assertEqual(archived, 1)
        self.assertEqual(self.store.offers(), [])
        rows = self.store.offers(status="archived")
        self.assertEqual(len(rows), 1)
        self.assertIn("noise", rows[0]["verification_evidence"][-1])

    def test_scan_filters_noise_before_store(self):
        import promo_intel.scanner as scanner
        real = scanner.ADAPTERS["devto"]
        scanner.ADAPTERS["devto"] = lambda: [
            Offer(title="5 Free AI Tools in 2026", category="api_token",
                  url="https://dev.to/x/list", source="devto"),
            Offer(title="Free eBook giveaway", category="api_token",
                  url="https://dev.to/x/ebook", source="devto"),
        ]
        try:
            result = scan(self.store, ["devto"], verify=False)
        finally:
            scanner.ADAPTERS["devto"] = real
        self.assertEqual(result["filtered_noise"], 1)
        self.assertEqual([d["title"] for d in self.store.offers()],
                         ["Free eBook giveaway"])

    def test_grab_pins_claim_url_and_function_without_inventing_steps(self):
        offer = Offer(title="Cloudflare Free plan", category="domain_hosting",
                      url="https://www.cloudflare.com/plans/free/",
                      source="official-seeds",
                      description="Program gratis resmi penyedia; detail.")
        self.store.upsert(offer)
        result = grab(self.store, verify=False)
        self.assertEqual(result["claim_url_filled"], 1)
        row = self.store.offers()[0]
        self.assertEqual(row["claim_url"], offer.url)
        self.assertIn("CDN", row["description"])
        self.assertEqual(row["claim_steps"], [])  # never invented
        self.assertEqual(row["rank"], "C")  # belum = cap C


if __name__ == "__main__":
    unittest.main()
