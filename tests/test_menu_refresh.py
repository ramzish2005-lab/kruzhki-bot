"""Тесты служебной рассылки клавиатуры и проверки сборки."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.db import Database  # noqa: E402
from bot.services.menu import refresh_menus  # noqa: E402
from tests.test_access import make_config  # noqa: E402

USER_A = 4001
USER_B = 4002


class FakeBot:
    """Запоминает отправленные сообщения вместе с клавиатурой."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, object]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs) -> None:
        self.sent.append((chat_id, kwargs.get("reply_markup")))


class TestMenuRefresh(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "m.db")
        await self.db.connect()
        self.cfg = make_config()
        self.bot = FakeBot()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def test_all_user_ids_returns_everyone(self):
        await self.db.touch_user(USER_A, "a", "A", 3)
        await self.db.touch_user(USER_B, "b", "B", 3)

        ids = await self.db.all_user_ids()
        self.assertEqual(sorted(ids), [USER_A, USER_B])

    async def test_refresh_sends_keyboard_with_shop_button(self):
        await self.db.touch_user(USER_A, "a", "A", 3)
        await self.db.touch_user(USER_B, "b", "B", 3)

        sent = await refresh_menus(self.bot, self.db, self.cfg)

        self.assertEqual(sent, 2)
        self.assertEqual({chat for chat, _ in self.bot.sent}, {USER_A, USER_B})
        for _chat, markup in self.bot.sent:
            texts = [button.text for row in markup.keyboard for button in row]
            self.assertIn("🛒 Магазин", texts)

    async def test_admin_keyboard_has_admin_buttons(self):
        admin_id = self.cfg.admin_ids[0]
        await self.db.touch_user(admin_id, "adm", "Админ", 3)

        await refresh_menus(self.bot, self.db, self.cfg)

        _chat, markup = self.bot.sent[0]
        texts = [button.text for row in markup.keyboard for button in row]
        self.assertIn("⚙️ Настройки", texts)

    async def test_refresh_without_users(self):
        self.assertEqual(await refresh_menus(self.bot, self.db, self.cfg), 0)


if __name__ == "__main__":
    unittest.main()
