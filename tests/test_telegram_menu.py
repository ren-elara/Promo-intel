import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from promo_intel import telegram_menu as tm
from promo_intel.models import CATEGORIES, Offer
from promo_intel.store import Store

CHAT = "12345"


class FakeApi:
    def __init__(self):
        self.calls = []

    def send(self, chat_id, text, markup):
        self.calls.append(("send", chat_id, text, markup))
        return {"ok": True, "result": {"message_id": 99}}

    def edit(self, chat_id, message_id, text, markup):
        self.calls.append(("edit", chat_id, message_id, text, markup))
        return {"ok": True}

    def answer(self, callback_id, text=None):
        self.calls.append(("answer", callback_id, text))
        return {"ok": True}


def offer(**kw):
    base = dict(title="Contoh", category="game",
                url="https://example.com/deal", source="test")
    return Offer(**{**base, **kw})


class MenuTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.td.name) / "t.db")
        self.store.upsert(offer(title="Game Gratis",
                                url="https://example.com/game"))
        self.store.upsert(offer(title="API Gratis", category="api_token",
                                url="https://example.com/api"))
        self.api = FakeApi()

    def tearDown(self):
        self.store.close()
        self.td.cleanup()

    def test_home_keyboard_has_all_categories_and_actions(self):
        kb = tm.home_keyboard(self.store)["inline_keyboard"]
        datas = [b["callback_data"] for row in kb for b in row]
        for key in CATEGORIES:
            self.assertIn(f"cat:{key}", datas)
        for data in ("rank:sa", "menu:reminders", "menu:stats", "menu:scan"):
            self.assertIn(data, datas)
        self.assertTrue(all(len(d.encode()) <= 64 for d in datas))

    def test_start_sends_menu_only_to_configured_chat(self):
        update = {"update_id": 1, "message": {
            "chat": {"id": int(CHAT)}, "text": "/menu"}}
        self.assertEqual(tm.handle_update(self.store, self.api, update, CHAT),
                         "menu-sent")
        self.assertEqual(self.api.calls[0][0], "send")
        update["message"]["chat"]["id"] = 999
        self.assertEqual(tm.handle_update(self.store, self.api, update, CHAT),
                         "ignored-chat")
        self.assertEqual(len(self.api.calls), 1)

    def callback(self, data, chat=CHAT):
        return {"update_id": 2, "callback_query": {
            "id": "cb1", "data": data,
            "message": {"chat": {"id": int(chat)}, "message_id": 7}}}

    def test_category_callback_edits_with_list_and_back(self):
        action = tm.handle_update(self.store, self.api,
                                  self.callback("cat:game"), CHAT,
                                  tm.ViewCache())
        self.assertEqual(action, "edited:cat:game")
        # answer + edit paralel: urutan calls tidak dijamin
        kinds = sorted(c[0] for c in self.api.calls)
        self.assertEqual(kinds, ["answer", "edit"])
        kind, chat, mid, text, markup = next(
            c for c in self.api.calls if c[0] == "edit")
        self.assertEqual((kind, chat, mid), ("edit", CHAT, 7))
        self.assertIn("Game Gratis", text)
        self.assertNotIn("API Gratis", text)
        self.assertEqual(
            markup["inline_keyboard"][0][0]["callback_data"], "menu:home")

    def test_answer_and_edit_run_in_parallel(self):
        barrier = threading.Barrier(2)

        class SlowApi(FakeApi):
            def answer(self, callback_id, text=None):
                barrier.wait(timeout=5)  # hanya lolos bila edit jalan bareng
                return super().answer(callback_id, text)

            def edit(self, chat_id, message_id, text, markup):
                barrier.wait(timeout=5)
                return super().edit(chat_id, message_id, text, markup)

        started = time.perf_counter()
        action = tm.handle_update(self.store, SlowApi(),
                                  self.callback("cat:game"), CHAT,
                                  tm.ViewCache())
        self.assertEqual(action, "edited:cat:game")
        self.assertLess(time.perf_counter() - started, 5)

    def test_answer_edit_single_helper_call_when_available(self):
        class CombinedApi(FakeApi):
            def answer_edit(self, callback_id, chat_id, message_id,
                            text, markup):
                self.calls.append(("answer_edit", callback_id, chat_id,
                                   message_id, text, markup))
                return {"ok": True}

        api = CombinedApi()
        tm.handle_update(self.store, api, self.callback("cat:game"), CHAT,
                         tm.ViewCache())
        self.assertEqual([c[0] for c in api.calls], ["answer_edit"])

    def test_view_cache_hit_and_invalidation_on_db_change(self):
        cache = tm.ViewCache()
        builds = []

        def builder():
            builds.append(1)
            return ("teks", {})

        self.assertEqual(cache.get(self.store, "k", builder), ("teks", {}))
        cache.get(self.store, "k", builder)
        self.assertEqual(len(builds), 1)  # tap kedua: hit, tanpa rebuild
        # scan/grab proses lain mengubah DB -> signature berubah -> rebuild
        self.store.upsert(offer(title="Baru", url="https://example.com/new"))
        os.utime(self.store.db_path, None)
        cache.get(self.store, "k", builder)
        self.assertEqual(len(builds), 2)
        cache.invalidate()
        cache.get(self.store, "k", builder)
        self.assertEqual(len(builds), 3)

    def test_home_and_stats_callbacks(self):
        cache = tm.ViewCache()
        tm.handle_update(self.store, self.api, self.callback("menu:home"),
                         CHAT, cache)
        edit = next(c for c in self.api.calls if c[0] == "edit")
        self.assertIn("menu", edit[3])
        self.api.calls.clear()
        tm.handle_update(self.store, self.api, self.callback("menu:stats"),
                         CHAT, cache)
        edit = next(c for c in self.api.calls if c[0] == "edit")
        self.assertIn("statistik", edit[3])

    def test_callback_from_other_chat_ignored(self):
        action = tm.handle_update(self.store, self.api,
                                  self.callback("cat:game", chat="999"), CHAT)
        self.assertEqual(action, "ignored-chat")
        self.assertEqual(self.api.calls, [])

    def test_scan_callback_answers_first_then_edits(self):
        with patch.object(tm, "run_scan",
                          return_value={"found": 3, "new": 1}) as scan:
            action = tm.handle_update(self.store, self.api,
                                      self.callback("menu:scan"), CHAT)
        self.assertEqual(action, "scan-done")
        scan.assert_called_once()
        self.assertEqual(self.api.calls[0][0], "answer")
        self.assertIn("Scan jalan", self.api.calls[0][2])
        self.assertEqual(self.api.calls[1][0], "edit")
        self.assertIn("3 ditemukan, 1 baru", self.api.calls[1][3])


if __name__ == "__main__":
    unittest.main()
