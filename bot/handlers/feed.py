"""Лента: показ следующего кружка, лайки, остановка."""

from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from ..config import Config
from ..db import Database
from ..keyboards import CategoryCB, FeedCB, MenuCB, categories_kb, favorites_kb, feed_kb, main_menu
from ..services.feed import show_next, show_video_by_id
from ..catalog import CATEGORIES, CATEGORY_LABELS
from .common import ensure_user, menu_for, require_access_callback, require_access_message

router = Router(name="feed")

FEED_BUTTONS = {"▶️ Смотреть кружки"}


@router.message(F.text.in_(FEED_BUTTONS))
async def start_feed(message: Message, bot: Bot, db: Database, cfg: Config) -> None:
    user = await require_access_message(message, bot, db, cfg)
    if user is None:
        return
    shown = await show_next(message, bot, db, cfg, user.user_id)
    if shown:
        # Если этот пользователь — приглашённый друг, пора начислить награду.
        from .referrals import reward_if_subscribed

        await reward_if_subscribed(bot, db, cfg, user.user_id)


@router.message(F.text == "🔥 Популярное")
async def popular_reply(message: Message, bot: Bot, db: Database, cfg: Config) -> None:
    user = await require_access_message(message, bot, db, cfg)
    if user:
        shown = await show_next(message, bot, db, cfg, user.user_id, source="popular")
        if shown:
            from .referrals import reward_if_subscribed
            await reward_if_subscribed(bot, db, cfg, user.user_id)


@router.callback_query(MenuCB.filter(F.action == "popular"))
async def popular_menu(call: CallbackQuery, bot: Bot, db: Database, cfg: Config) -> None:
    user = await require_access_callback(call, bot, db, cfg)
    if user and call.message:
        await call.answer()
        shown = await show_next(call.message, bot, db, cfg, user.user_id, source="popular")
        if shown:
            from .referrals import reward_if_subscribed
            await reward_if_subscribed(bot, db, cfg, user.user_id)


@router.message(F.text == "❤️ Избранное")
async def favorites_reply(message: Message, db: Database) -> None:
    assert message.from_user is not None
    await send_favorites(message, db, message.from_user.id)


@router.callback_query(MenuCB.filter(F.action == "favorites"))
async def favorites_menu(call: CallbackQuery, db: Database) -> None:
    await call.answer()
    if call.message:
        await send_favorites(call.message, db, call.from_user.id)


async def send_favorites(message: Message, db: Database, user_id: int) -> None:
    videos = await db.favorite_videos(user_id)
    if not videos:
        await message.answer("❤️ Избранное пока пусто. Добавляй кружки кнопкой ⭐ под видео.")
        return
    items = [(v.id, f"🎬 {v.public_id} · {CATEGORY_LABELS.get(v.category, '🎬 Без категории')}") for v in videos]
    await message.answer("❤️ Твои сохранённые кружки:", reply_markup=favorites_kb(items))


@router.message(F.text == "🗂 Категории")
async def categories_reply(message: Message) -> None:
    await message.answer("Выбери категорию кружков:", reply_markup=categories_kb(list(CATEGORIES), action="feed"))


@router.callback_query(MenuCB.filter(F.action == "categories"))
async def categories_menu(call: CallbackQuery) -> None:
    await call.answer()
    if call.message:
        await call.message.answer("Выбери категорию кружков:", reply_markup=categories_kb(list(CATEGORIES), action="feed"))


@router.callback_query(CategoryCB.filter(F.action == "feed"))
async def category_feed(call: CallbackQuery, callback_data: CategoryCB, bot: Bot, db: Database, cfg: Config) -> None:
    user = await require_access_callback(call, bot, db, cfg)
    if user and call.message:
        await call.answer()
        shown = await show_next(call.message, bot, db, cfg, user.user_id, source="category", category=callback_data.category)
        if shown:
            from .referrals import reward_if_subscribed
            await reward_if_subscribed(bot, db, cfg, user.user_id)


@router.callback_query(MenuCB.filter(F.action == "feed"))
async def cb_start_feed(call: CallbackQuery, bot: Bot, db: Database, cfg: Config) -> None:
    user = await require_access_callback(call, bot, db, cfg)
    if user is None:
        return
    await call.answer()
    if call.message:
        await show_next(call.message, bot, db, cfg, user.user_id)


@router.callback_query(FeedCB.filter(F.action == "next"))
async def cb_next(
    call: CallbackQuery, callback_data: FeedCB, bot: Bot, db: Database, cfg: Config
) -> None:
    user = await require_access_callback(call, bot, db, cfg)
    if user is None:
        return
    await call.answer()
    if call.message:
        shown = await show_next(
            call.message, bot, db, cfg, user.user_id,
            source=callback_data.source, category=callback_data.category,
        )
        if shown:
            from .referrals import reward_if_subscribed

            await reward_if_subscribed(bot, db, cfg, user.user_id)


@router.callback_query(FeedCB.filter(F.action == "like"))
async def cb_like(
    call: CallbackQuery, callback_data: FeedCB, db: Database, cfg: Config
) -> None:
    user = await ensure_user(call.from_user, db, cfg)
    if not callback_data.item_id:
        await call.answer("Не удалось определить кружок", show_alert=True)
        return
    liked = await db.toggle_like(user.user_id, callback_data.item_id)
    await call.answer("❤️ Лайк поставлен" if liked else "Лайк снят")


@router.callback_query(FeedCB.filter(F.action == "favorite"))
async def cb_favorite(call: CallbackQuery, callback_data: FeedCB, db: Database) -> None:
    if not callback_data.item_id or await db.get_published_video(callback_data.item_id) is None:
        await call.answer("Кружок больше недоступен", show_alert=True)
        return
    is_favorite = await db.toggle_favorite(call.from_user.id, callback_data.item_id)
    await call.answer("⭐ Добавлено в избранное" if is_favorite else "Убрано из избранного")
    if call.message:
        await call.message.edit_reply_markup(reply_markup=feed_kb(
            callback_data.item_id, is_favorite, callback_data.source, callback_data.category
        ))


@router.callback_query(FeedCB.filter(F.action == "open"))
async def cb_open_favorite(call: CallbackQuery, callback_data: FeedCB, bot: Bot, db: Database, cfg: Config) -> None:
    await call.answer()
    if call.message:
        shown = await show_video_by_id(call.message, bot, db, cfg, call.from_user.id, callback_data.item_id)
        if shown:
            from .referrals import reward_if_subscribed
            await reward_if_subscribed(bot, db, cfg, call.from_user.id)


@router.callback_query(FeedCB.filter(F.action == "stop"))
async def cb_stop(call: CallbackQuery, bot: Bot, db: Database, cfg: Config) -> None:
    user = await ensure_user(call.from_user, db, cfg)
    await call.answer()
    if call.message:
        await call.message.answer(
            "Остановились. Возвращайся, когда захочешь 👋",
            reply_markup=menu_for(user, cfg),
        )
        await call.message.answer("Выбери действие 👇", reply_markup=main_menu())
