"""Тихая пересылка сообщений пользователей админу.

Пользователь пишет боту что угодно (текст, фото, видео, стикер) — копия
уходит админам. Пользователю при этом ничего не отправляется.

Нажатия нижних кнопок и /start не пересылаются: это действия, а не письма.
"""

from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot
from aiogram.types import Message, TelegramObject

from ..config import Config
from ..keyboards import REPLY_BUTTONS

log = logging.getLogger(__name__)

# Служебные команды, которые не считаются «письмом админу».
SKIP_COMMANDS = ("/start", "/menu", "/cancel")


class RelayMiddleware(BaseMiddleware):
    """Пересылает админам всё, что пользователь пишет боту."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg

    def should_relay(self, message: Message) -> bool:
        user = message.from_user
        if user is None or user.is_bot:
            return False  # посты из каналов и сообщения ботов не трогаем
        if self.cfg.is_admin(user.id):
            return False  # свои сообщения админу пересылать не нужно

        text = (message.text or "").strip()
        if text in REPLY_BUTTONS:
            return False  # это нажатие кнопки
        if any(text.startswith(command) for command in SKIP_COMMANDS):
            return False
        return True

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            try:
                await self.relay(event, data.get("bot"))
            except Exception as exc:  # noqa: BLE001 - пересылка не должна ломать бота
                log.warning("Не удалось переслать сообщение админу: %s", exc)

        return await handler(event, data)

    async def relay(self, message: Message, bot: Bot | None) -> None:
        if bot is None or not self.should_relay(message):
            return

        author = message.from_user
        assert author is not None
        header = (
            f"📩 <b>Сообщение от пользователя</b>\n"
            f"Имя: {author.full_name}\n"
            f"ID: <code>{author.id}</code>"
        )
        if author.username:
            header += f"\nЮзернейм: @{author.username}"

        for admin_id in self.cfg.admin_ids:
            try:
                # Сохраняем автора видимым: админ сможет ответить в один тап.
                await bot.forward_message(
                    chat_id=admin_id,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                )
                await bot.send_message(admin_id, header)
            except Exception as exc:  # noqa: BLE001
                log.info("Пересылка админу %s не удалась: %s", admin_id, exc)