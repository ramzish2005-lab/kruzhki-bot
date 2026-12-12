"""Тесты профилей авторов: создание, покупка, доля 60%, защита от повторов."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.db import Database  # noqa: E402
from tests.test_access import make_config  # noqa: E402

AUTHOR = 1001
BUYER = 1002


class TestProfiles(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "prof.db")
        await self.db.connect()
        self.cfg = make_config()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def make_author_profile(self, price: int = 50):
        await self.db.touch_user(AUTHOR, "author", "Автор", 3)
        await self.db.touch_user(BUYER, "buyer", "Покупатель", 3)
        return await self.db.create_profile(AUTHOR, "Мой уголок", "о чём-то", price)

    async def test_profile_created(self):
        profile = await self.make_author_profile(50)
        self.assertEqual(profile.title, "Мой уголок")
        self.assertEqual(profile.price_stars, 50)
        self.assertTrue(profile.is_active)

    async def test_profile_update_keeps_single_row(self):
        profile = await self.make_author_profile(50)
        updated = await self.db.create_profile(AUTHOR, "Новое имя", None, 70)

        self.assertEqual(updated.id, profile.id)
        self.assertEqual(updated.title, "Новое имя")
        self.assertEqual(updated.price_stars, 70)

    async def test_profiles_listed(self):
        await self.make_author_profile()
        items = await self.db.list_profiles()
        self.assertEqual(len(items), 1)

    async def test_hidden_profile_not_listed(self):
        await self.make_author_profile()
        await self.db.set_profile_active(AUTHOR, False)
        self.assertEqual(await self.db.list_profiles(), [])

    async def test_purchase_gives_author_60_percent(self):
        profile = await self.make_author_profile(50)

        result = await self.db.buy_profile(BUYER, profile.id, 60)

        self.assertIsNotNone(result)
        _profile, cut = result
        self.assertEqual(cut, 30)  # 60% от 50
        balance, earned = await self.db.coin_balance(AUTHOR)
        self.assertEqual(balance, 30)
        self.assertEqual(earned, 30)

    async def test_author_cannot_buy_own_profile(self):
        profile = await self.make_author_profile()
        self.assertIsNone(await self.db.buy_profile(AUTHOR, profile.id, 60))

    async def test_second_purchase_rejected(self):
        profile = await self.make_author_profile(50)
        await self.db.buy_profile(BUYER, profile.id, 60)

        self.assertIsNone(await self.db.buy_profile(BUYER, profile.id, 60))
        balance, _ = await self.db.coin_balance(AUTHOR)
        self.assertEqual(balance, 30, "повторно монеты не начисляются")

    async def test_hidden_profile_cannot_be_bought(self):
        profile = await self.make_author_profile()
        await self.db.set_profile_active(AUTHOR, False)
        self.assertIsNone(await self.db.buy_profile(BUYER, profile.id, 60))

    async def test_purchase_flag(self):
        profile = await self.make_author_profile()
        self.assertFalse(await self.db.has_profile_purchase(BUYER, profile.id))

        await self.db.buy_profile(BUYER, profile.id, 60)
        self.assertTrue(await self.db.has_profile_purchase(BUYER, profile.id))

    async def test_sales_counter(self):
        profile = await self.make_author_profile()
        await self.db.buy_profile(BUYER, profile.id, 60)

        fresh = await self.db.get_profile(profile.id)
        self.assertEqual(fresh.sales, 1)

    async def test_cut_respects_custom_percent(self):
        profile = await self.make_author_profile(100)
        result = await self.db.buy_profile(BUYER, profile.id, 25)

        self.assertIsNotNone(result)
        _p, cut = result
        self.assertEqual(cut, 25)

    async def test_profile_videos_attached(self):
        profile = await self.make_author_profile()
        video = await self.db.create_video(AUTHOR, "FILE", "UNIQ", 8)
        await self.db.publish_video(video.id, 9001)
        await self.db.attach_video_to_profile(profile.id, video.id)

        videos = await self.db.profile_videos(profile.id)
        self.assertEqual(len(videos), 1)

    async def test_coins_accumulate(self):
        profile = await self.make_author_profile(50)
        await self.db.touch_user(BUYER + 1, None, "B2", 3)

        await self.db.buy_profile(BUYER, profile.id, 60)
        await self.db.buy_profile(BUYER + 1, profile.id, 60)

        balance, earned = await self.db.coin_balance(AUTHOR)
        self.assertEqual(balance, 60)
        self.assertEqual(earned, 60)


if __name__ == "__main__":
    unittest.main()