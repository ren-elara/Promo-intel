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
                                   price_original=60, price_promo=0))
        self.assertEqual(rank, "S")

    def test_unknown_value_free_tier_is_not_s(self):
        # A free tier with unknown money value must not flood the S shelf.
        rank, _ = rank_offer(offer(category="server_cloud", permanent=True))
        self.assertEqual(rank, "B")

    def test_big_permanent_game_is_s(self):
        rank, _ = rank_offer(offer(price_original=120, price_promo=0,
                                   permanent=True))
        self.assertEqual(rank, "S")

    def test_card_and_autorenew_demotes(self):
        rank, reason = rank_offer(offer(
            category="ai_membership", permanent=True, price_original=50, price_promo=0,
            warnings={"needs_card": True, "auto_renew": True}))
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
                                permanent=True, deadline=soon))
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
                               price_original=60, price_promo=0))
            text = notify.format_scan_summary(store, {"found": 1, "new": 1})
            self.assertIn("Promo Intel", text)
            self.assertIn("[S]", text)
            self.assertLessEqual(len(text), 4096)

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
