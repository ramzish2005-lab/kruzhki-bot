"""Тесты: кружок удаляется через TTL, потом снова доступен за просмотр."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot  # noqa: E402

from bot.db import Database  # noqa: E402
from bot.services.cleanup import delete_due  # noqa: E402
from tests.test_feed_order import make_config  # noqa: E402
from tests.test_flow import FakeSession  # noqa: E402

USER_ID = 7301


class TestViewTtl(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "ttl.db")
        await self.db.connect()
        self.cfg = make_config(Path(self._tmp.name) / "ttl.db")
        self.session = FakeSession()
        self.bot = Bot(token="123:token", session=self.session)

    async def asyncTearDown(self) -> None:
        await self.bot.session.close()
        await self.db.close()
        self._tmp.cleanup()

    async def add_video(self, uniq: str = "U1") -> int:
        video = await self.db.create_video(4242, f"F_{uniq}", uniq, 8)
        await self.db.publish_video(video.id, 9001)
        return video.id

    async def test_scheduled_message_is_deleted_when_due(self):
        await self.db.schedule_deletion(USER_ID, 555, 20)

        self.assertEqual(await self.db.due_deletions(), [], "ещё рано удалять")

        # Состариваем запись.
        old = datetime.now(timezone.utc) - timedelta(minutes=1)
        await self.db.conn.execute(
            "UPDATE pending_deletions SET delete_at = ?", (old.isoformat(),)
        )
        await self.db.conn.commit()

        due = await self.db.due_deletions()
        self.assertEqual(due, [(USER_ID, 555)])

        deleted = await delete_due(self.bot, self.db)
        self.assertEqual(deleted, 1)
        self.assertEqual(await self.db.due_deletions(), [], "после удаления очередь пуста")

    async def test_video_reappears_after_ttl(self):
        await self.db.touch_user(USER_ID, None, "U", 5)
        video_id = await self.add_video()

        first = await self.db.next_video_for_user(USER_ID, False, 20)
        self.assertIsNotNone(first)
        await self.db.mark_seen(USER_ID, video_id)

        # Сразу после просмотра кружок не повторяется.
        self.assertIsNone(await self.db.next_video_for_user(USER_ID, False, 20))

        # Прошло больше 20 минут — кружок снова в ленте (за новый просмотр).
        old = datetime.now(timezone.utc) - timedelta(minutes=30)
        await self.db.conn.execute(
            "UPDATE seen SET last_seen_at = ?, first_seen_at = ?",
            (old.isoformat(), old.isoformat()),
        )
        await self.db.conn.commit()

        again = await self.db.next_video_for_user(USER_ID, False, 20)
        self.assertIsNotNone(again, "после TTL кружок должен вернуться в ленту")
        self.assertEqual(again.id, video_id)

    async def test_ttl_zero_means_never_repeats(self):
        await self.db.touch_user(USER_ID, None, "U", 5)
        video_id = await self.add_video()
        await self.db.mark_seen(USER_ID, video_id)

        old = datetime.now(timezone.utc) - timedelta(days=30)
        await self.db.conn.execute(
            "UPDATE seen SET last_seen_at = ?", (old.isoformat(),)
        )
        await self.db.conn.commit()

        self.assertIsNone(await self.db.next_video_for_user(USER_ID, False, 0))


if __name__ == "__main__":
    unittest.main()