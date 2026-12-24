"""Точка входа: сборка бота, middleware с зависимостями, запуск polling."""

from __future__ import annotations

import asyncio
import html
import logging
import sys
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent, TelegramObject
from aiogram.utils.callback_answer import CallbackAnswerMiddleware

from bot.config import Config, ConfigError, load_config
from bot.db import Database
from bot.handlers import (
    admin,
    authors,
    coupons,
    crypto as crypto_handler,
    feed,
    ingest,
    moderation,
    payments,
    push as push_handler,
    referrals,
    rewards,
    settings as settings_handler,
    shop as shop_handler,
    sponsors,
    start,
    submit,
)
from bot.services.cleanup import cleanup_loop
from bot.services.crypto import crypto_loop
from bot.services.free_views import free_views_loop
from bot.services.push import notification_loop
from bot.settings import load_settings
from bot.services.relay import RelayMiddleware

log = logging.getLogger(__name__)


class DepsMiddleware(BaseMiddleware):
    """Прокидывает cfg и db в каждый хендлер как именованные аргументы."""

    def __init__(self, cfg: Config, db: Database) -> None:
        self.cfg = cfg
        self.db = db

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        data["cfg"] = self.cfg
        data["db"] = self.db
        return await handler(event, data)


_error_throttle: dict[str, float] = {}
ERROR_ALERT_INTERVAL = 300.0  # одинаковые ошибки — не чаще раза в 5 минут


def make_error_handler(cfg: Config):
    """Логирует ошибки и коротко пишет о них админам в Telegram."""

    async def on_error(event: ErrorEvent, bot: Bot) -> bool:
        log.exception("Ошибка при обработке апдейта: %s", event.exception)

        try:
            signature = f"{type(event.exception).__name__}: {event.exception}"
            now = time.monotonic()
            if now - _error_throttle.get(signature, 0.0) < ERROR_ALERT_INTERVAL:
                return True  # такую же ошибку только что отправляли
            _error_throttle[signature] = now

            text = (
                "⚠️ <b>Ошибка в боте</b>\n"
                f"<code>{html.escape(signature[:300])}</code>"
            )
            for admin_id in cfg.admin_ids:
                try:
                    await bot.send_message(admin_id, text)
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001 - обработчик ошибок не должен падать
            pass
        return True

    return on_error


def build_dispatcher(cfg: Config, db: Database) -> Dispatcher:
    dp = Dispatcher()
    dp.update.middleware(DepsMiddleware(cfg, db))
    # Тихая пересылка сообщений пользователей админам (пользователю — ничего).
    dp.message.middleware(RelayMiddleware(cfg))
    dp.callback_query.middleware(CallbackAnswerMiddleware())

    # Порядок важен: админ/модерация раньше пользовательских хендлеров.
    dp.include_router(admin.router)
    dp.include_router(settings_handler.router)
    dp.include_router(referrals.router)
    dp.include_router(rewards.router)
    dp.include_router(coupons.router)
    dp.include_router(authors.router)
    dp.include_router(push_handler.router)
    dp.include_router(moderation.router)
    dp.include_router(payments.router)
    dp.include_router(crypto_handler.router)
    dp.include_router(shop_handler.router)
    dp.include_router(sponsors.router)
    dp.include_router(ingest.router)
    dp.include_router(submit.router)
    dp.include_router(feed.router)
    dp.include_router(start.router)
    return dp


async def check_bot_rights(bot: Bot, cfg: Config) -> None:
    """Предупреждает о каналах, где бот не админ: без этого подписка не проверяется."""
    targets: list[tuple[str, int]] = [("новостной канал", cfg.main_channel_id)]
    if cfg.source_channel_id:
        targets.append(("канал с кружками", cfg.source_channel_id))
    if cfg.storage_channel_id:
        targets.append(("хранилище", cfg.storage_channel_id))
    targets.extend((f"спонсор «{s.title}»", s.chat_id) for s in cfg.sponsors)

    for label, chat_id in targets:
        try:
            me = await bot.get_me()
            member = await bot.get_chat_member(chat_id=chat_id, user_id=me.id)
        except Exception as exc:  # noqa: BLE001
            log.warning("⚠️  %s (%s): нет доступа — %s", label, chat_id, exc)
            continue
        if member.status not in ("administrator", "creator"):
            log.warning(
                "⚠️  %s (%s): бот не админ (статус %s) — проверка подписки не сработает",
                label,
                chat_id,
                member.status,
            )
        else:
            log.info("✅ %s (%s): права админа есть", label, chat_id)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
    )

    try:
        cfg = load_config()
    except ConfigError as exc:
        log.error("Конфигурация не загружена: %s", exc)
        sys.exit(1)

    db = Database(cfg.db_path)
    await db.connect()
    log.info("База данных: %s", cfg.db_path)

    applied = await load_settings(db, cfg)
    if applied:
        log.info("Настройки из базы: %s", ", ".join(applied))
    log.info(
        "Тариф: %s бесплатных, пакет %s за %s ⭐",
        cfg.free_views,
        cfg.pay_pack_size,
        cfg.pay_pack_stars,
    )

    bot = Bot(
        token=cfg.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = build_dispatcher(cfg, db)
    dp.errors.register(make_error_handler(cfg))

    try:
        me = await bot.get_me()
        log.info("Бот запущен: @%s", me.username)
        await check_bot_rights(bot, cfg)
        await bot.delete_webhook(drop_pending_updates=True)

        # Фоновые задачи: напоминания, удаление кружков, крипта, авто-бонус.
        tasks = [
            asyncio.create_task(notification_loop(bot, db, cfg)),
            asyncio.create_task(cleanup_loop(bot, db, cfg)),
            asyncio.create_task(crypto_loop(bot, db, cfg)),
            asyncio.create_task(free_views_loop(bot, db, cfg)),
        ]

        try:
            await dp.start_polling(
                bot, allowed_updates=dp.resolve_used_update_types()
            )
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
    finally:
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
