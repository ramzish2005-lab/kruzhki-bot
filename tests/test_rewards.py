"""Тесты награды: прогресс по друзьям, полоска, контакт админа."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot.db import Database  # noqa: E402
from bot.handlers.rewards import progress_bar, reward_payload  # noqa: E402
from bot.settings import BY_KEY, SettingError, parse_value  # noqa: E402
from tests.test_access import make_config  # noqa: E402


class TestProgress(unittest.TestCase):
    def test_bar_fills_proportionally(self):
        self.assertEqual(progress_bar(0, 5), "▱▱▱▱▱▱▱▱▱▱")
        self.assertEqual(progress_bar(5, 5), "▰▰▰▰▰▰▰▰▰▰")
        self.assertEqual(progress_bar(3, 5).count("▰"), 6)

    def test_bar_survives_zero_goal(self):
        self.assertEqual(progress_bar(3, 0), "")


class TestRewardScreen(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "r.db")
        await self.db.connect()
        self.cfg = make_config()

    async def asyncTearDown(self) -> None:
        await self.db.close()
        self._tmp.cleanup()

    async def make_user(self, referrals: int):
        await self.db.touch_user(1, None, "U", 3)
        for _ in range(referrals):
            await self.db.conn.execute(
                "UPDATE users SET referrals = referrals + 1 WHERE user_id = 1"
            )
        await self.db.conn.commit()
        user = await self.db.get_user(1)
        assert user is not None
        return user

    async def test_shows_remaining_until_goal(self):
        user = await self.make_user(2)
        text, ready = reward_payload(user, self.cfg, "https://t.me/x?start=ref_a")

        self.assertFalse(ready)
        self.assertIn("Осталось пригласить", text)
        self.assertIn("2 из 5", text)
        self.assertIn("https://t.me/x", text)

    async def test_ready_when_goal_reached(self):
        user = await self.make_user(5)
        text, ready = reward_payload(user, self.cfg, "https://t.me/x")

        self.assertTrue(ready)
        self.assertIn("Условие выполнено", text)
        self.assertIn("polinixxe", text)

    async def test_ready_when_more_than_goal(self):
        user = await self.make_user(9)
        _text, ready = reward_payload(user, self.cfg, "https://t.me/x")
        self.assertTrue(ready)

    async def test_one_short_of_goal_is_not_ready(self):
        user = await self.make_user(4)
        _text, ready = reward_payload(user, self.cfg, "https://t.me/x")
        self.assertFalse(ready)


class TestAdminContactSetting(unittest.TestCase):
    def test_text_setting_accepts_username(self):
        setting = BY_KEY["ADMIN_CONTACT"]
        self.assertEqual(parse_value(setting, "@polinixxe"), "polinixxe")
        self.assertEqual(parse_value(setting, " polinixxe "), "polinixxe")

    def test_text_setting_rejects_garbage(self):
        setting = BY_KEY["ADMIN_CONTACT"]
        with self.assertRaises(SettingError):
            parse_value(setting, "по-русски")
        with self.assertRaises(SettingError):
            parse_value(setting, "   ")

    def test_goal_setting_bounds(self):
        setting = BY_KEY["REFERRAL_GOAL"]
        self.assertEqual(parse_value(setting, "10"), 10)
        with self.assertRaises(SettingError):
            parse_value(setting, "0")


if __name__ == "__main__":
    unittest.main()