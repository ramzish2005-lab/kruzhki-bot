"""Служебная рассылка: обновлённая нижняя клавиатура всем пользователям.

Telegram держит старую reply-клавиатуру в чате, пока бот не пришлёт новую.
После изменения меню админ шлёт /refresh_menu — и кнопки обновляются у всех.
"""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from ..config import Config
from ..db import Database
from ..keyboards import reply_menu

log = logging.getLogger(__name__)

SEND_DELAY = 0.05
REFRESH_TEXT = "🔄 Меню обновилось — появился «🛒 Магазин» 👇"


async def refresh_menus(bot: Bot, db: Database, cfg: Config, limit: int = 2000) -> int:
    """Присылает всем актуальную нижнюю клавиатуру. Возвращает число доставок."""
    user_ids = await db.all_user_ids(limit=limit)
    sent = 0

    for user_id in user_ids:
        try:
            await bot.send_message(
                user_id,
                REFRESH_TEXT,
                reply_markup=reply_menu(is_admin=cfg.is_admin(user_id)),
            )
            sent += 1
        except TelegramRetryAfter as exc:
            log.warning("Flood limit, ждём %s сек", exc.retry_after)
            await asyncio.sleep(exc.retry_after)
        except TelegramForbiddenError:
            await db.set_blocked(user_id, True)
        except Exception as exc:  # noqa: BLE001
            log.info("Не удалось обновить меню %s: %s", user_id, exc)
        await asyncio.sleep(SEND_DELAY)

    log.info("Клавиатура обновлена: %s из %s", sent, len(user_ids))
    return sent
