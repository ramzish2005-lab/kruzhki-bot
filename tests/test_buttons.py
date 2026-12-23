"""Прогон всех кнопок нижнего меню: каждая должна дать ответ.

Проверяет случай «новый пользователь, не подписан на канал».
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot  # noqa: E402
from aiogram.types import Chat, Message, Update, User as TgUser  # noqa: E402

from bot.db import Database  # noqa: E402
from tests.test_feed_order import make_config  # noqa: E402
from tests.test_flow import FakeSession  # noqa: E402

USER_ID = 8001

BUTTONS = (
    "▶️ Смотреть кружки",
    "🔎 Лента авторов",
    "📤 Отправить кружок",
    "📊 Мои просмотры",
    "👥 Пригласить друга",
    "🏆 Получить награду",
    "🛒 Магазин",
    "/paysupport",
    "🏠 Меню",
)


class TestAllButtons(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from tests.harness import get_dispatcher

        cls.dp, cls.middleware = get_dispatcher(make_config)

    async def asyncSetUp(self) -> None:
        from tests.harness import bind

        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "b.db")
        await self.db.connect()
        self.cfg = make_config(Path(self._tmp.name) / "b.db")
        bind(self.cfg, self.db)

        self.session = FakeSession()
        self.bot = Bot(token="123:token", session=self.session)
        self._uid = 0

    async def asyncTearDown(self) -> None:
        await self.bot.session.close()
        await self.db.close()
        self._tmp.cleanup()

    async def press(self, text: str) -> None:
        self._uid += 1
        message = Message(
            message_id=self._uid,
            date=datetime.now(timezone.utc),
            chat=Chat(id=USER_ID, type="private"),
            from_user=TgUser(id=USER_ID, is_bot=False, first_name="Новый"),
            text=text,
        )
        await self.dp.feed_update(self.bot, Update(update_id=self._uid, message=message))

    async def test_every_button_gets_reply(self):
        """Ни одна кнопка не должна «молчать»."""
        silent: list[str] = []

        for button in BUTTONS:
            self.session.sent.clear()
            await self.press(button)
            if not self.session.sent:
                silent.append(button)

        self.assertEqual(silent, [], f"бот не ответил на кнопки: {silent}")

    async def test_no_exceptions_in_handlers(self):
        """Обработчик не должен падать: ошибка = молчание для пользователя."""

        async def boom(event):
            raise AssertionError(f"обработка упала: {event.exception!r}")

        self.dp.errors.register(boom)

        for button in BUTTONS:
            self.session.sent.clear()
            await self.press(button)


if __name__ == "__main__":
    unittest.main()
