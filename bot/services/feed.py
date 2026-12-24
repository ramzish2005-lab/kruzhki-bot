"""Выдача кружков в ленте: списание просмотра, отправка, счётчики."""

from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message

from .. import texts
from ..config import Config
from ..db import Database
from ..keyboards import feed_kb, main_menu
from .access import Gate, resolve_gate
from .gates import send_gate

log = logging.getLogger(__name__)


async def show_next(
    message: Message, bot: Bot, db: Database, cfg: Config, user_id: int,
    source: str = "random", category: str = "",
) -> bool:
    """Отправляет следующий кружок. False — если показать нечего.

    Порядок проверок важен:
      1) есть ли доступ (подписка/просмотры) — иначе показываем гейт;
      2) есть ли непросмотренный кружок;
      3) только потом списываем просмотр.

    Просмотр списывается ДО отправки, чтобы перезапуск бота или «Назад»
    не давали бесплатных показов, и возвращается, если файл не отправился.
    """
    user = await db.get_user(user_id)
    if user is None:
        await message.answer(texts.ERROR, reply_markup=main_menu())
        return False

    # 1. Сначала доступ: если просмотры кончились — предлагаем друга или покупку,
    #    а не сообщение «кружки закончились».
    gate = await resolve_gate(bot, db, cfg, user)
    if gate is not Gate.OK:
        await send_gate(bot, message.chat.id, cfg, gate, db)
        return False

    # 2. Есть ли что показать. Случайный кружок, который юзер ещё не видел
    #    (feed_repeat_minutes=0 — повторов не бывает вообще).
    video = await db.next_video_for_user(
        user_id, cfg.feed_include_own, cfg.feed_repeat_minutes,
        category=category if source == "category" else None,
        favorites_only=source == "favorites",
        popular=source == "popular",
    )
    if video is None:
        await message.answer(texts.FEED_EMPTY_NEW, reply_markup=main_menu())
        return False

    # 3. Списываем просмотр.
    if not await db.spend_view(user_id):
        user = await db.get_user(user_id) or user
        gate = await resolve_gate(bot, db, cfg, user)
        await send_gate(bot, message.chat.id, cfg, gate, db)
        return False

    try:
        sent = await bot.send_video_note(
            chat_id=user_id,
            video_note=video.file_id,
            reply_markup=feed_kb(
                video.id, await db.is_favorite(user_id, video.id), source, category
            ),
        )
    except TelegramBadRequest as exc:
        log.warning("Не удалось отправить кружок %s: %s", video.public_id, exc)
        await db.add_views(user_id, 1)
        await message.answer(texts.ERROR, reply_markup=main_menu())
        return False

    # Кружок исчезнет через view_ttl_minutes: чтобы посмотреть снова — новый просмотр.
    if getattr(sent, "message_id", None):
        await db.schedule_deletion(user_id, sent.message_id, cfg.view_ttl_minutes)

    await db.mark_seen(user_id, video.id)
    user = await db.get_user(user_id)
    balance = user.balance if user else 0
    await message.answer(
        texts.FEED_VIEWS_LEFT.format(views=balance)
        + f"\n⏳ Исчезнет через {cfg.view_ttl_minutes} мин"
    )
    return True


async def show_video_by_id(
    message: Message, bot: Bot, db: Database, cfg: Config,
    user_id: int, video_id: int, source: str = "favorites",
) -> bool:
    """Открывает сохранённый кружок, соблюдая обычные правила доступа и оплаты."""
    user = await db.get_user(user_id)
    if user is None:
        await message.answer(texts.ERROR, reply_markup=main_menu())
        return False
    gate = await resolve_gate(bot, db, cfg, user)
    if gate is not Gate.OK:
        await send_gate(bot, message.chat.id, cfg, gate, db)
        return False
    video = await db.get_published_video(video_id)
    if video is None or (not cfg.feed_include_own and video.author_id == user_id):
        await message.answer("Этот кружок больше недоступен.", reply_markup=main_menu())
        return False
    if not await db.spend_view(user_id):
        user = await db.get_user(user_id) or user
        await send_gate(bot, message.chat.id, cfg, await resolve_gate(bot, db, cfg, user), db)
        return False
    try:
        sent = await bot.send_video_note(
            chat_id=user_id, video_note=video.file_id,
            reply_markup=feed_kb(video.id, await db.is_favorite(user_id, video.id), source),
        )
    except TelegramBadRequest as exc:
        log.warning("Не удалось отправить сохранённый кружок %s: %s", video.public_id, exc)
        await db.add_views(user_id, 1)
        await message.answer(texts.ERROR, reply_markup=main_menu())
        return False
    if getattr(sent, "message_id", None):
        await db.schedule_deletion(user_id, sent.message_id, cfg.view_ttl_minutes)
    await db.mark_seen(user_id, video.id)
    updated = await db.get_user(user_id)
    await message.answer(
        texts.FEED_VIEWS_LEFT.format(views=updated.balance if updated else 0)
        + f"\n⏳ Исчезнет через {cfg.view_ttl_minutes} мин"
    )
    return True
