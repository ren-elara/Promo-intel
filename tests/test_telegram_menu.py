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
        self.prefs = Path(self.td.name) / "prefs.json"

    def handle(self, update, cache=None):
        return tm.handle_update(self.store, self.api, update, CHAT,
                                cache or tm.ViewCache(), self.prefs)

    def tearDown(self):
        self.store.close()
        self.td.cleanup()

    def test_home_hub_and_category_grid(self):
        text, kb = tm.home_view(self.store, tm.load_prefs(self.prefs))
        self.assertIn("Scan berikut:", text)
        datas = [b["callback_data"] for row in kb["inline_keyboard"]
                 for b in row]
        self.assertEqual(datas, ["l:sa:0", "l:new:0", "l:exp:0",
                                 "cats", "rem", "sys"])
        _, kb = tm.categories_view(self.store, tm.load_prefs(self.prefs))
        rows = kb["inline_keyboard"]
        self.assertEqual([len(r) for r in rows], [2, 2, 2, 2, 1])
        datas = [b["callback_data"] for row in rows for b in row]
        for idx in range(len(CATEGORIES)):
            self.assertIn(f"l:c{idx}:0", datas)
        self.assertTrue(all(len(d.encode()) <= 64 for d in datas))

    def test_start_sends_menu_only_to_configured_chat(self):
        update = {"update_id": 1, "message": {
            "chat": {"id": int(CHAT)}, "text": "/menu"}}
        self.assertEqual(self.handle(update),
                         "menu-sent")
        self.assertEqual(self.api.calls[0][0], "send")
        update["message"]["chat"]["id"] = 999
        self.assertEqual(self.handle(update),
                         "ignored-chat")
        self.assertEqual(len(self.api.calls), 1)

    def callback(self, data, chat=CHAT):
        return {"update_id": 2, "callback_query": {
            "id": "cb1", "data": data,
            "message": {"chat": {"id": int(chat)}, "message_id": 7}}}

    def test_category_callback_edits_with_list_and_back(self):
        action = self.handle(self.callback("cat:game"))  # callback lama
        self.assertEqual(action, "edited:l:c6:0")
        # answer + edit paralel: urutan calls tidak dijamin
        kinds = sorted(c[0] for c in self.api.calls)
        self.assertEqual(kinds, ["answer", "edit"])
        kind, chat, mid, text, markup = next(
            c for c in self.api.calls if c[0] == "edit")
        self.assertEqual((kind, chat, mid), ("edit", CHAT, 7))
        self.assertIn("Game Gratis", text)
        self.assertNotIn("API Gratis", text)
        datas = [b.get("callback_data") for row in markup["inline_keyboard"]
                 for b in row]
        self.assertIn("h", datas)  # Kembali
        self.assertTrue(any(d and d.startswith("d:") for d in datas))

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
                                  tm.ViewCache(), self.prefs)
        self.assertEqual(action, "edited:l:c6:0")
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
                         tm.ViewCache(), self.prefs)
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
        self.handle(self.callback("menu:home"), cache)
        edit = next(c for c in self.api.calls if c[0] == "edit")
        self.assertIn("Promo Intel", edit[3])
        self.api.calls.clear()
        self.handle(self.callback("menu:stats"), cache)
        edit = next(c for c in self.api.calls if c[0] == "edit")
        self.assertIn("statistik", edit[3])

    def test_callback_from_other_chat_ignored(self):
        action = tm.handle_update(self.store, self.api,
                                  self.callback("cat:game", chat="999"),
                                  CHAT, tm.ViewCache(), self.prefs)
        self.assertEqual(action, "ignored-chat")
        self.assertEqual(self.api.calls, [])

    def test_scan_callback_answers_first_then_edits(self):
        with patch.object(tm, "run_scan",
                          return_value={"found": 3, "new": 1}) as scan:
            action = self.handle(self.callback("menu:scan"))
        self.assertEqual(action, "scan-done")
        scan.assert_called_once()
        self.assertEqual(self.api.calls[0][0], "answer")
        self.assertIn("Scan jalan", self.api.calls[0][2])
        self.assertEqual(self.api.calls[1][0], "edit")
        self.assertIn("3 ditemukan, 1 baru", self.api.calls[1][3])


    def test_list_pagination_detail_and_actions(self):
        for i in range(7):
            self.store.upsert(offer(title=f"Game {i}",
                                    url=f"https://example.com/g{i}"))
        text, kb = tm.list_view(self.store, "c6", 0, tm.load_prefs(self.prefs))
        self.assertIn("hal 1/2", text)
        picker = kb["inline_keyboard"][0]
        self.assertEqual([b["text"] for b in picker],
                         ["1", "2", "3", "4", "5"])
        detail_cb = picker[0]["callback_data"]
        self.assertLessEqual(len(detail_cb.encode()), 64)
        action = self.handle(self.callback(detail_cb))
        self.assertTrue(action.startswith("detail:"))
        edit = next(c for c in self.api.calls if c[0] == "edit")
        self.assertIn("Tutor klaim", edit[3])
        url_btns = [b for row in edit[4]["inline_keyboard"] for b in row
                    if "url" in b]
        self.assertEqual(len(url_btns), 1)
        # page 2 has the remaining 3 (7 new + 1 existing game)
        text2, _ = tm.list_view(self.store, "c6", 1, tm.load_prefs(self.prefs))
        self.assertIn("hal 2/2", text2)

    def test_pause_silent_and_scan_cooldown(self):
        action = self.handle(self.callback("pc:6:0"))
        self.assertEqual(action, "pause:game")
        prefs = tm.load_prefs(self.prefs)
        self.assertEqual(prefs["paused_categories"], ["game"])
        home, _ = tm.home_view(self.store, prefs)
        self.assertIn("Kategori pause: Game", home)
        action = self.handle(self.callback("silent"))
        self.assertEqual(action, "silent:on")
        self.assertTrue(tm.load_prefs(self.prefs)["silent"])
        with patch.object(tm, "run_scan",
                          return_value={"found": 1, "new": 0}) as scan:
            self.assertEqual(self.handle(self.callback("scan")), "scan-done")
            self.assertEqual(self.handle(self.callback("scan")),
                             "scan-cooldown")
            scan.assert_called_once()

    def test_bot_commands_map_to_views(self):
        self.assertEqual([c["command"] for c in tm.BOT_COMMANDS],
                         ["start", "menu", "kategori", "sa", "baru",
                          "habis", "pengingat", "sistem", "scan",
                          "statistik"])
        for cmd in ("/kategori", "/sa", "/baru", "/habis", "/pengingat",
                    "/sistem", "/statistik"):
            update = {"update_id": 3, "message": {
                "chat": {"id": int(CHAT)}, "text": cmd + "@pusat_promo_bot"}}
            self.assertEqual(self.handle(update), f"command:{cmd[1:]}")
            self.assertEqual(self.api.calls[-1][0], "send")
        with patch.object(tm, "run_scan",
                          return_value={"found": 1, "new": 0}) as scan:
            update = {"update_id": 4, "message": {
                "chat": {"id": int(CHAT)}, "text": "/scan"}}
            self.assertEqual(self.handle(update), "scan-done")
            self.assertEqual(self.handle(update), "scan-cooldown")
            scan.assert_called_once()
        update = {"update_id": 5, "message": {
            "chat": {"id": 999}, "text": "/kategori"}}
        self.assertEqual(self.handle(update), "ignored-chat")

    def test_evergreen_menu_cap(self):
        for i in range(8):
            self.store.upsert(offer(
                title=f"Evergreen {i}", category="server_cloud",
                url=f"https://vendor{i}.example.com/free",
                source="free-for-dev", permanent=True))
        text, _ = tm.list_view(self.store, "c2", 0, tm.load_prefs(self.prefs))
        self.assertIn("+3 evergreen", text)
        self.assertIn("(5)", text.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
