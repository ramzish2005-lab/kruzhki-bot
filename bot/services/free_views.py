"""Автоначисление бесплатных просмотров: +N каждые M часов всем пользователям.

Проход идёт раз в 5 минут; начисление атомарное (по last_free_grant_at),
поэтому повторный проход или перезапуск бота ничего не удваивает.
"""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter

from .. import texts
from ..config import Config
from ..db import Database

log = logging.getLogger(__name__)

CHECK_INTERVAL = 300  # каждые 5 минут проверяем, кому пора
SEND_DELAY = 0.05


async def refill_once(bot: Bot, db: Database, cfg: Config) -> int:
    """Начисляет просмотры тем, кому пора. Возвращает число начисленных."""
    if cfg.free_refill_views <= 0:
        return 0

    user_ids = await db.refill_free_views(cfg.free_refill_views, cfg.free_refill_hours)
    sent = 0

    for user_id in user_ids:
        user = await db.get_user(user_id)
        if user is None:
            continue

        try:
            await bot.send_message(
                user_id,
                texts.FREE_REFILL_NOTIFY.format(
                    views=cfg.free_refill_views,
                    hours=cfg.free_refill_hours,
                    balance=user.balance,
                ),
            )
            sent += 1
        except TelegramRetryAfter as exc:
            log.warning("Flood limit, ждём %s сек", exc.retry_after)
            await asyncio.sleep(exc.retry_after)
        except TelegramForbiddenError:
            await db.set_blocked(user_id, True)
        except Exception as exc:  # noqa: BLE001
            log.info("Не удалось сообщить о бонусе %s: %s", user_id, exc)
        await asyncio.sleep(SEND_DELAY)

    if user_ids:
        log.info("Бесплатные просмотры начислены: %s чел.", len(user_ids))
    return sent


async def free_views_loop(bot: Bot, db: Database, cfg: Config) -> None:
    """Фоновый цикл автоначисления."""
    log.info(
        "Авто-бонус: +%s просмотров каждые %s ч",
        cfg.free_refill_views,
        cfg.free_refill_hours,
    )

    while True:
        try:
            await asyncio.sleep(CHECK_INTERVAL)
            await refill_once(bot, db, cfg)
        except asyncio.CancelledError:
            log.info("Цикл авто-бонуса остановлен")
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Ошибка в цикле авто-бонуса: %s", exc)
            await asyncio.sleep(CHECK_INTERVAL)
