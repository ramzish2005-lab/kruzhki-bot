"""Тесты ленты: случайный порядок и запрет повторов одному пользователю."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot  # noqa: E402
from aiogram.types import Chat, Message, User as TgUser  # noqa: E402

from bot.db import Database  # noqa: E402
from bot.services.feed import show_next  # noqa: E402
from tests.test_feed_order import make_config  # noqa: E402
from tests.test_flow import FakeSession  # noqa: E402

USER_ID = 8101
MAIN_CHANNEL = -1001


class TestRandomFeed(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "rand.db")
        await self.db.connect()
        self.cfg = make_config(Path(self._tmp.name) / "rand.db")

        self.session = FakeSession()
        self.session.subscribed.add((MAIN_CHANNEL, USER_ID))
        self.bot = Bot(token="123:token", session=self.session)

        self.sent_notes: list[str] = []

        async def fake_send_video_note(chat_id: int, video_note: str, reply_markup=None):
            self.sent_notes.append(video_note)
            return None

        self.bot.send_video_note = fake_send_video_note  # type: ignore[assignment]

        self.message = Message(
            message_id=1,
            date=datetime.now(timezone.utc),
            chat=Chat(id=USER_ID, type="private"),
            from_user=TgUser(id=USER_ID, is_bot=False, first_name="Вася"),
            text="▶️ Смотреть кружки",
        ).as_(self.bot)

    async def asyncTearDown(self) -> None:
        await self.bot.session.close()
        await self.db.close()
        self._tmp.cleanup()

    async def add_videos(self, count: int) -> list[int]:
        ids = []
        for index in range(count):
            video = await self.db.create_video(4242, f"FILE_{index}", f"UNIQ_{index}", 8)
            await self.db.publish_video(video.id, 9001)
            ids.append(video.id)
        return ids

    def test_default_config_never_repeats(self):
        self.assertEqual(self.cfg.feed_repeat_minutes, 0)

    async def test_feed_gives_different_videos_not_the_same(self):
        await self.db.touch_user(USER_ID, "v", "Вася", 10)
        await self.add_videos(3)

        for _ in range(3):
            self.assertTrue(
                await show_next(self.message, self.bot, self.db, self.cfg, USER_ID)
            )

        self.assertEqual(len(self.sent_notes), 3)
        self.assertEqual(
            len(set(self.sent_notes)), 3, "одному юзеру кружок не повторяется"
        )

    async def test_feed_ends_when_all_videos_shown(self):
        await self.db.touch_user(USER_ID, "v", "Вася", 10)
        await self.add_videos(2)

        await show_next(self.message, self.bot, self.db, self.cfg, USER_ID)
        await show_next(self.message, self.bot, self.db, self.cfg, USER_ID)
        shown_before = len(self.sent_notes)

        ok = await show_next(self.message, self.bot, self.db, self.cfg, USER_ID)

        self.assertFalse(ok)
        self.assertEqual(len(self.sent_notes), shown_before, "третий кружок не шлём")

    async def test_seen_video_never_returns_even_after_days(self):
        await self.db.touch_user(USER_ID, None, "U", 5)
        video_id = (await self.add_videos(1))[0]
        await self.db.mark_seen(USER_ID, video_id)

        old = datetime.now(timezone.utc) - timedelta(days=30)
        await self.db.conn.execute(
            "UPDATE seen SET last_seen_at = ?, first_seen_at = ?",
            (old.isoformat(), old.isoformat()),
        )
        await self.db.conn.commit()

        self.assertIsNone(await self.db.next_video_for_user(USER_ID, False, 0))

    async def test_order_is_random(self):
        await self.add_videos(4)
        picked: set[int] = set()

        for index in range(40):
            user_id = 9000 + index
            await self.db.touch_user(user_id, None, "U", 5)
            video = await self.db.next_video_for_user(user_id, False, 0)
            self.assertIsNotNone(video)
            picked.add(video.id)

        self.assertGreater(len(picked), 1, "выдача должна быть случайной")

    async def test_seen_by_one_user_does_not_hide_from_another(self):
        await self.db.touch_user(USER_ID, "v", "Вася", 10)
        await self.db.touch_user(USER_ID + 1, "p", "Петя", 10)
        video_id = (await self.add_videos(1))[0]

        await self.db.mark_seen(USER_ID, video_id)

        self.assertIsNone(await self.db.next_video_for_user(USER_ID, False, 0))
        other = await self.db.next_video_for_user(USER_ID + 1, False, 0)
        self.assertIsNotNone(other)
        self.assertEqual(other.id, video_id)


if __name__ == "__main__":
    unittest.main()
