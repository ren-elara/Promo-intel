import sys
import tempfile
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
                                  self.callback("cat:game"), CHAT)
        self.assertEqual(action, "edited:cat:game")
        self.assertEqual(self.api.calls[0][0], "answer")
        kind, chat, mid, text, markup = self.api.calls[1]
        self.assertEqual((kind, chat, mid), ("edit", CHAT, 7))
        self.assertIn("Game Gratis", text)
        self.assertNotIn("API Gratis", text)
        self.assertEqual(
            markup["inline_keyboard"][0][0]["callback_data"], "menu:home")

    def test_home_and_stats_callbacks(self):
        tm.handle_update(self.store, self.api, self.callback("menu:home"), CHAT)
        self.assertIn("menu", self.api.calls[-1][3])
        tm.handle_update(self.store, self.api, self.callback("menu:stats"), CHAT)
        self.assertIn("statistik", self.api.calls[-1][3])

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
