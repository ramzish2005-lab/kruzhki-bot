"""Тесты тихой пересылки сообщений админу."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot  # noqa: E402
from aiogram.types import Chat, Message, PhotoSize, User as TgUser  # noqa: E402

from bot.services.relay import RelayMiddleware  # noqa: E402
from tests.test_access import make_config  # noqa: E402
from tests.test_flow import FakeSession  # noqa: E402

USER_ID = 9101
ADMIN_ID = 1  # берём из make_config(admin_ids=(1,))


class TestRelay(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg = make_config()
        self.session = FakeSession()
        self.bot = Bot(token="123:token", session=self.session)
        self.middleware = RelayMiddleware(self.cfg)
        self.handler_calls = 0

    async def asyncTearDown(self) -> None:
        await self.bot.session.close()
        self._tmp.cleanup()

    async def fake_handler(self, event, data):
        self.handler_calls += 1
        return "handled"

    def message(
        self,
        text: str | None = None,
        user_id: int = USER_ID,
        photo: bool = False,
        username: str | None = "user",
    ) -> Message:
        return Message(
            message_id=5,
            date=datetime.now(timezone.utc),
            chat=Chat(id=user_id, type="private"),
            from_user=TgUser(
                id=user_id,
                is_bot=False,
                first_name="Вася",
                last_name="Петров",
                username=username,
            ),
            text=text,
            photo=[PhotoSize(file_id="p", file_unique_id="pu", width=1, height=1)]
            if photo
            else None,
        )

    def forwarded(self) -> list:
        return [m for m in self.session.requests if type(m).__name__ == "ForwardMessage"]

    def texts_to_user(self) -> list[str]:
        return [
            getattr(m, "text", "") or ""
            for m in self.session.requests
            if type(m).__name__ in ("SendMessage", "ForwardMessage")
            and getattr(m, "chat_id", None) == USER_ID
        ]

    async def run_middleware(self, message: Message) -> None:
        await self.middleware(self.fake_handler, message, {"bot": self.bot})

    async def test_plain_text_is_forwarded_to_admin(self):
        await self.run_middleware(self.message("привет, у меня не работает"))

        self.assertEqual(len(self.forwarded()), 1, "сообщение должно уйти админу")
        self.assertEqual(self.forwarded()[0].chat_id, ADMIN_ID)

    async def test_user_gets_no_reply(self):
        await self.run_middleware(self.message("вопрос админу"))

        self.assertEqual(self.texts_to_user(), [], "пользователю писать нельзя")

    async def test_button_press_not_forwarded(self):
        for button in (
            "▶️ Смотреть кружки",
            "📤 Отправить кружок",
            "📊 Мои просмотры",
            "👥 Пригласить друга",
            "🏆 Получить награду",
            "🔎 Лента авторов",
        ):
            await self.run_middleware(self.message(button))

        self.assertEqual(self.forwarded(), [], "нажатия кнопок не пересылаем")

    async def test_start_not_forwarded(self):
        await self.run_middleware(self.message("/start"))
        self.assertEqual(self.forwarded(), [])

    async def test_admin_messages_not_forwarded(self):
        await self.run_middleware(self.message("тест от админа", user_id=ADMIN_ID))
        self.assertEqual(self.forwarded(), [])

    async def test_media_forwarded(self):
        await self.run_middleware(self.message(photo=True))
        self.assertEqual(len(self.forwarded()), 1)

    async def test_handler_still_runs(self):
        await self.run_middleware(self.message("обычный текст"))
        self.assertEqual(self.handler_calls, 1, "обработчик должен выполниться")

    async def test_header_contains_user_id(self):
        await self.run_middleware(self.message("ищу помощь", username=None))

        headers = [
            getattr(m, "text", "") or ""
            for m in self.session.requests
            if type(m).__name__ == "SendMessage"
            and getattr(m, "chat_id", None) == ADMIN_ID
        ]
        self.assertTrue(headers, "админ должен получить заголовок с данными")
        self.assertIn(str(USER_ID), headers[0])

    async def test_arrow_commands_relayed(self):
        await self.run_middleware(self.message("/help"))
        self.assertEqual(len(self.forwarded()), 1, "прочие команды пересылаем")

    async def test_bot_sender_ignored(self):
        bot_user = TgUser(id=555, is_bot=True, first_name="Bot")
        message = Message(
            message_id=6,
            date=datetime.now(timezone.utc),
            chat=Chat(id=USER_ID, type="private"),
            from_user=bot_user,
            text="сообщение от бота",
        )
        await self.run_middleware(message)
        self.assertEqual(self.forwarded(), [])


if __name__ == "__main__":
    unittest.main()