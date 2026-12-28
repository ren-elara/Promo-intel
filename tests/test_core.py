import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from promo_intel.models import Offer, dedup_key, iso, utcnow
from promo_intel.rank import rank_offer
from promo_intel.store import Store


def offer(**kw):
    base = dict(title="Contoh", category="game",
                url="https://example.com/deal", source="test")
    return Offer(**{**base, **kw})


class TestDedup(unittest.TestCase):
    def test_same_title_url_same_id(self):
        self.assertEqual(dedup_key("Free Game!", "https://www.example.com/deal/"),
                         dedup_key("free game", "https://example.com/deal"))

    def test_upsert_dedups_and_keeps_first_seen(self):
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "t.db")
            self.assertTrue(store.upsert(offer()))
            first = store.offers()[0]["first_seen"]
            self.assertFalse(store.upsert(offer(title="CONTOH")))
            rows = store.offers()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["first_seen"], first)


class TestRank(unittest.TestCase):
    def test_server_permanent_is_s(self):
        rank, _ = rank_offer(offer(category="server_cloud", permanent=True,
                                   price_original=60, price_promo=0,
                                   verification_status="terverifikasi"))
        self.assertEqual(rank, "S")

    def test_unknown_value_free_tier_is_not_s(self):
        # A free tier with unknown money value must not flood the S shelf.
        rank, _ = rank_offer(offer(category="server_cloud", permanent=True,
                                   verification_status="terverifikasi"))
        self.assertEqual(rank, "B")

    def test_big_permanent_game_is_s(self):
        rank, _ = rank_offer(offer(price_original=120, price_promo=0,
                                   permanent=True,
                                   verification_status="terverifikasi"))
        self.assertEqual(rank, "S")

    def test_card_and_autorenew_demotes(self):
        rank, reason = rank_offer(offer(
            category="ai_membership", permanent=True, price_original=50, price_promo=0,
            warnings={"needs_card": True, "auto_renew": True},
            verification_status="terverifikasi"))
        self.assertEqual(rank, "A")
        self.assertIn("needs_card", reason)

    def test_unknown_value_is_c(self):
        self.assertEqual(rank_offer(offer())[0], "C")


class TestExpiryAndState(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.td.name) / "t.db")

    def tearDown(self):
        self.store.close(); self.td.cleanup()

    def test_expired_archived_permanent_kept(self):
        past = iso(utcnow() - timedelta(hours=1))
        self.store.upsert(offer(title="Lewat", deadline=past))
        self.store.upsert(offer(title="Abadi", url="https://example.com/forever",
                                deadline=past, permanent=True))
        titles = [d["title"] for d in self.store.offers()]
        self.assertEqual(titles, ["Abadi"])
        self.assertEqual(self.store.stats()["archived"], 1)

    def test_claim_collect_persist_across_rescan(self):
        o = offer()
        self.store.upsert(o)
        self.store.set_state(o.id, claimed=True, collected=True)
        self.store.upsert(offer())  # rescan must not wipe user state
        row = self.store.offers()[0]
        self.assertTrue(row["claimed"] and row["collected"])
        sec = self.store.sections()
        self.assertEqual(len(sec["claimed"]), 1)
        self.assertEqual(len(sec["collection"]), 1)

    def test_reminders_deadline_and_autorenew(self):
        soon = iso(utcnow() + timedelta(hours=12))
        o = offer(deadline=soon)
        self.store.upsert(o)
        self.assertEqual([r["type"] for r in self.store.reminders()],
                         ["deadline_24h"])
        o2 = offer(title="Langganan", url="https://example.com/sub",
                   category="platform_membership",
                   warnings={"auto_renew": True})
        self.store.upsert(o2)
        self.store.set_state(o2.id, claimed=True, renew_at=soon)
        types = {r["type"] for r in self.store.reminders()}
        self.assertIn("cancel_auto_renew_24h", types)

    def test_sections_big_and_expiring(self):
        soon = iso(utcnow() + timedelta(hours=30))
        self.store.upsert(offer(title="Besar", category="license", price_original=80, price_promo=0,
                                permanent=True, deadline=soon,
                                verification_status="terverifikasi"))
        sec = self.store.sections()
        self.assertEqual(len(sec["big"]), 1)
        self.assertEqual(len(sec["expiring"]), 1)
        self.assertEqual(len(sec["permanent"]), 1)


if __name__ == "__main__":
    unittest.main()


class TestNotifyFormat(unittest.TestCase):
    def test_scan_summary_has_big_and_reminders(self):
        from promo_intel import notify
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "t.db")
            store.upsert(offer(category="server_cloud", permanent=True,
                               price_original=60, price_promo=0,
                               verification_status="terverifikasi"))
            text = notify.format_scan_summary(store, {"found": 1, "new": 1})
            self.assertIn("Promo Intel", text)
            self.assertIn("[S]", text)
            self.assertLessEqual(len(text), 4096)

    def test_scan_summary_and_report_include_product_description(self):
        from promo_intel import notify
        from promo_intel.report import daily_report, short_description
        long_desc = "Server cloud gratis " + "dengan kuota besar " * 30
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "t.db")
            store.upsert(offer(category="server_cloud", permanent=True,
                               price_original=60, price_promo=0,
                               description=long_desc,
                               verification_status="terverifikasi"))
            for text in (notify.format_scan_summary(store), daily_report(store)):
                self.assertIn("Produk: Server cloud gratis", text)
                self.assertLessEqual(len(short_description(
                    {"description": long_desc})), 161)
            self.assertTrue(short_description(
                {"description": long_desc}).endswith("…"))

    def test_reminders_include_product_description(self):
        from promo_intel import notify
        soon = iso(utcnow() + timedelta(hours=2))
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "t.db")
            store.upsert(offer(title="Game Gratis", deadline=soon,
                               description="Game petualangan luar angkasa."))
            text = notify.format_reminders(store)
            self.assertIn("Produk: Game petualangan luar angkasa.", text)

    def test_reminders_empty_is_honest(self):
        from promo_intel import notify
        with tempfile.TemporaryDirectory() as td:
            store = Store(Path(td) / "t.db")
            self.assertIn("tidak ada", notify.format_reminders(store))

    def test_send_without_chat_id_fails_clean(self):
        from promo_intel import notify
        import os
        old = os.environ.pop("PROMO_TELEGRAM_CHAT_ID", None)
        orig = notify.CONFIG
        notify.CONFIG = Path("/nonexistent/telegram.json")
        try:
            self.assertFalse(notify.send("halo")["ok"])
        finally:
            notify.CONFIG = orig
            if old:
                os.environ["PROMO_TELEGRAM_CHAT_ID"] = old


class TestTutorialVerification(unittest.TestCase):
    """Page opening alone must never earn TERVERIFIKASI."""

    def _verify(self, text, final="https://provider.example/free", **kw):
        from promo_intel.verify import verify_offer
        o = offer(title="Provider Free Tier", url="https://provider.example/free",
                  source="test", **kw)
        return verify_offer(o, fetcher=lambda url: (200, final, text))

    def test_official_price_and_steps_verified(self):
        o = self._verify(
            "Provider Free Tier\nStart free today. Create your account "
            "to activate the free plan, no credit card required.")
        self.assertEqual(o.verification_status, "terverifikasi")
        self.assertTrue(o.verified)
        self.assertTrue(o.claim_steps)
        self.assertFalse(o.warnings["needs_card"])  # negation respected

    def test_page_opens_but_no_steps_is_partial(self):
        o = self._verify("Provider Free Tier\nOur free plan is generous "
                         "and loved by teams everywhere in the world.")
        self.assertEqual(o.verification_status, "sebagian")
        self.assertFalse(o.verified)

    def test_aggregator_never_fully_verified(self):
        o = self._verify(
            "Provider Free Tier free. Sign up and claim now, create account.",
            final="https://www.gamerpower.com/open/provider-giveaway")
        self.assertEqual(o.verification_status, "sebagian")

    def test_fetch_failure_is_belum(self):
        from promo_intel.verify import verify_offer
        o = offer(title="Mati", url="https://provider.example/x", source="test")
        def boom(url):
            raise OSError("connection refused")
        o = verify_offer(o, fetcher=boom)
        self.assertEqual(o.verification_status, "belum")
        self.assertIn("gagal dicek", o.verification_evidence[0])

    def test_requirements_detected_from_official_text(self):
        o = self._verify(
            "Provider Free Tier\nStart free trial. A credit card is required "
            "and the plan will auto-renew unless cancelled. Create account.")
        self.assertTrue(o.warnings["needs_card"])
        self.assertTrue(o.warnings["auto_renew"])

    def test_rank_capped_when_unverified(self):
        big = dict(category="server_cloud", permanent=True,
                   price_original=200, price_promo=0)
        self.assertEqual(rank_offer(offer(**big))[0], "C")  # belum -> cap C
        self.assertEqual(rank_offer(offer(
            verification_status="sebagian", **big))[0], "B")
        self.assertEqual(rank_offer(offer(
            verification_status="terverifikasi", **big))[0], "S")

    def test_epic_api_counts_as_official_proof(self):
        from promo_intel.verify import verify_offer
        o = offer(title="Game (Epic Games)", source="epic", price_promo=0.0,
                  deadline="2027-01-01T00:00:00Z")
        o = verify_offer(o, fetcher=lambda url: (_ for _ in ()).throw(
            AssertionError("epic must not need page fetch")))
        self.assertEqual(o.verification_status, "terverifikasi")
        self.assertTrue(o.claim_steps)

    def test_generic_homepage_nav_is_not_a_claim_step(self):
        # "free" somewhere + nav "Sign up / Download" is not a tutorial.
        o = self._verify(
            "Provider Free Tier\nContact us Sign up. Download reports and "
            "install the app. Check when a domain was registered.")
        self.assertEqual(o.verification_status, "sebagian")
        self.assertEqual(o.claim_steps, [])


class HardeningTest(unittest.TestCase):
    def test_netguard_blocks_internal(self):
        from promo_intel.netguard import assert_public_url
        for url in ("http://127.0.0.1/admin", "http://localhost/x",
                    "http://169.254.169.254/latest/meta-data",
                    "file:///etc/passwd", "javascript:alert(1)"):
            with self.assertRaises(ValueError, msg=url):
                assert_public_url(url)

    def test_netguard_fakeip_dns_via_doh(self):
        import ipaddress
        import socket
        from promo_intel import netguard
        orig_gai, orig_doh = socket.getaddrinfo, netguard._doh_addresses
        socket.getaddrinfo = lambda *a, **k: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("198.18.63.106", 443))]
        try:
            netguard._doh_addresses = lambda h: [ipaddress.ip_address("104.16.124.96")]
            netguard.assert_public_url("https://www.cloudflare.com/plans/free/")
            netguard._doh_addresses = lambda h: [ipaddress.ip_address("127.0.0.1")]
            with self.assertRaises(ValueError):
                netguard.assert_public_url("https://evil.example/x")
            netguard._doh_addresses = lambda h: []
            with self.assertRaises(ValueError):
                netguard.assert_public_url("https://unknown.example/x")
        finally:
            socket.getaddrinfo, netguard._doh_addresses = orig_gai, orig_doh

    def test_idr_value_not_usd_scale(self):
        o = Offer(title="X", category="game", url="https://example.com",
                  source="t", price_original=150000, price_promo=0,
                  currency="IDR")
        self.assertEqual(o.value, 0.0)

    def test_ai_warnings_add_only(self):
        from promo_intel.ai import enrich
        import promo_intel.ai as ai
        o = Offer(title="X", category="game", url="https://example.com",
                  source="t", warnings={"needs_card": True})
        orig = ai.chat
        ai.chat = lambda msgs, cfg=None, timeout=60: (
            '[{"category":"game","rank":"S",'
            '"warnings":{"needs_card":false,"auto_renew":true}}]')
        try:
            enrich([o], cfg={"base_url": "x", "api_key": "y", "model": "z"})
        finally:
            ai.chat = orig
        self.assertTrue(o.warnings["needs_card"])
        self.assertTrue(o.warnings["auto_renew"])

    def test_server_refuses_public_bind_without_token(self):
        import os
        from promo_intel.server import serve
        from promo_intel.store import Store
        import tempfile
        store = Store(tempfile.mktemp(suffix=".db"))
        os.environ.pop("PROMO_INTEL_TOKEN", None)
        with self.assertRaises(SystemExit):
            serve(store, host="0.0.0.0", port=0)
        store.close()
