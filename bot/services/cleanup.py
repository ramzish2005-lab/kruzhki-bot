"""Удаление кружков из чата через N минут.

Кружок приходит, живёт VIEW_TTL_MINUTES и исчезает. Чтобы посмотреть снова,
нужен новый просмотр — то есть докупить или пригласить друга.
"""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest

from ..config import Config
from ..db import Database

log = logging.getLogger(__name__)

CHECK_INTERVAL = 60  # как часто проверяем очередь, секунды


async def delete_due(bot: Bot, db: Database) -> int:
    """Удаляет просроченные сообщения. Возвращает сколько удалено."""
    deleted = 0
    for chat_id, message_id in await db.due_deletions():
        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
            deleted += 1
        except TelegramBadRequest:
            # Уже удалено вручную или слишком старое — просто убираем из очереди.
            pass
        except Exception as exc:  # noqa: BLE001
            log.info("Не удалось удалить %s/%s: %s", chat_id, message_id, exc)
        finally:
            await db.remove_deletion(chat_id, message_id)
    return deleted


async def cleanup_loop(bot: Bot, db: Database, cfg: Config) -> None:
    """Фоновый цикл удаления просроченных кружков."""
    log.info("Автоудаление кружков включено: через %s мин", cfg.view_ttl_minutes)

    while True:
        try:
            await asyncio.sleep(CHECK_INTERVAL)
            count = await delete_due(bot, db)
            if count:
                log.info("Удалено просроченных кружков: %s", count)
        except asyncio.CancelledError:
            log.info("Цикл автоудаления остановлен")
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Ошибка в цикле автоудаления: %s", exc)
            await asyncio.sleep(CHECK_INTERVAL)