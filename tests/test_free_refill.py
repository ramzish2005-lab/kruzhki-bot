"""Тесты авто-бонуса: +3 бесплатных просмотра раз в 12 часов."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.db import Database  # noqa: E402
from bot.services.free_views import refill_once  # noqa: E402
from tests.test_access import make_config  # noqa: E402

USER_ID = 5501


class FakeBot:
    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs) -> None:
        self.sent.append((chat_id, text))


class TestFreeRefill(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "refill.db")
        await self.db.connect()
        self.cfg = make_config(free_refill_views=3, free_refill_hours=12)
        self.bot = FakeBot()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def age_grant(self, hours: int, user_id: int = USER_ID) -> None:
        moment = datetime.now(timezone.utc) - timedelta(hours=hours)
        await self.db.conn.execute(
            "UPDATE users SET last_free_grant_at = ? WHERE user_id = ?",
            (moment.isoformat(timespec="seconds"), user_id),
        )
        await self.db.conn.commit()

    async def test_new_user_gets_nothing_extra(self):
        await self.db.touch_user(USER_ID, "u", "U", 3)

        await refill_once(self.bot, self.db, self.cfg)

        user = await self.db.get_user(USER_ID)
        self.assertEqual(user.balance, 3, "свежему юзеру бонус не нужен")
        self.assertEqual(self.bot.sent, [])

    async def test_grant_after_12_hours(self):
        await self.db.touch_user(USER_ID, "u", "U", 0)
        await self.age_grant(13)

        sent = await refill_once(self.bot, self.db, self.cfg)

        user = await self.db.get_user(USER_ID)
        self.assertEqual(user.balance, 3)
        self.assertEqual(sent, 1)
        self.assertIn("бесплатных просмотра", self.bot.sent[0][1])
        self.assertIn("12 ч", self.bot.sent[0][1])

    async def test_not_granted_twice_in_a_row(self):
        await self.db.touch_user(USER_ID, "u", "U", 0)
        await self.age_grant(13)

        await refill_once(self.bot, self.db, self.cfg)
        await refill_once(self.bot, self.db, self.cfg)

        user = await self.db.get_user(USER_ID)
        self.assertEqual(user.balance, 3, "второй проход ничего не добавляет")

    async def test_views_add_up_to_existing_balance(self):
        await self.db.touch_user(USER_ID, "u", "U", 10)
        await self.age_grant(13)

        await refill_once(self.bot, self.db, self.cfg)

        user = await self.db.get_user(USER_ID)
        self.assertEqual(user.balance, 13)

    async def test_disabled_when_zero_views(self):
        cfg = make_config(free_refill_views=0, free_refill_hours=12)
        await self.db.touch_user(USER_ID, "u", "U", 0)
        await self.age_grant(48)

        await refill_once(self.bot, self.db, cfg)

        user = await self.db.get_user(USER_ID)
        self.assertEqual(user.balance, 0)

    async def test_interval_is_respected(self):
        cfg = make_config(free_refill_views=3, free_refill_hours=24)
        await self.db.touch_user(USER_ID, "u", "U", 0)
        await self.age_grant(13)  # 13 часов — для 24-часового интервала рано

        await refill_once(self.bot, self.db, cfg)

        user = await self.db.get_user(USER_ID)
        self.assertEqual(user.balance, 0)

    async def test_blocked_user_skipped(self):
        await self.db.touch_user(USER_ID, "u", "U", 0)
        await self.db.set_blocked(USER_ID, True)
        await self.age_grant(13)

        await refill_once(self.bot, self.db, self.cfg)

        user = await self.db.get_user(USER_ID)
        self.assertEqual(user.balance, 0)

    async def test_many_users_refilled(self):
        for index in range(3):
            user_id = USER_ID + index
            await self.db.touch_user(user_id, "u", "U", 0)
            await self.age_grant(13, user_id)

        sent = await refill_once(self.bot, self.db, self.cfg)

        self.assertEqual(sent, 3)


if __name__ == "__main__":
    unittest.main()
