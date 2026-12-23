"""Профили авторов: создание, просмотр, покупка за звёзды, монеты автору.

Схема:
  * автор создаёт профиль (название, описание, цена в ⭐);
  * покупатель платит звёздами → доступ к кружкам автора;
  * AUTHOR_SHARE_PERCENT (60%) от цены начисляется автору монетами.
"""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, LabeledPrice, Message, PreCheckoutQuery

from .. import texts
from ..config import Config
from ..db import Database
from ..keyboards import (
    AuthorCB,
    MenuCB,
    authors_list,
    profile_moderation_kb,
    feed_menu,
    my_profile_kb,
    profile_kb,
)
from ..services.crypto import profile_label
from .common import ensure_user

router = Router(name="authors")
log = logging.getLogger(__name__)

PAYLOAD_PREFIX = "profile"


class ProfileForm(StatesGroup):
    title = State()
    bio = State()
    price = State()


def price_text(stars: int) -> str:
    return f"{stars} ⭐"


def payload(profile_id: int) -> str:
    return f"{PAYLOAD_PREFIX}:{profile_id}"


def parse_payload(raw: str) -> int | None:
    parts = raw.split(":")
    if len(parts) != 2 or parts[0] != PAYLOAD_PREFIX or not parts[1].isdigit():
        return None
    return int(parts[1])


def is_profile_payment(message: Message) -> bool:
    """Оплата именно профиля.

    Проверка обязана быть безопасной для ЛЮБОГО сообщения: раньше здесь стоял
    фильтр, падавший на обычных сообщениях, и это ломало все хендлеры,
    зарегистрированные после этого роутера.
    """
    payment = message.successful_payment
    if payment is None:
        return False
    return (payment.invoice_payload or "").startswith(f"{PAYLOAD_PREFIX}:")


def is_profile_checkout(query: PreCheckoutQuery) -> bool:
    return (query.invoice_payload or "").startswith(f"{PAYLOAD_PREFIX}:")


# ---------------------------------------------------------------- навигация


@router.message(F.text == "🔎 Лента авторов")
async def cmd_authors(message: Message, cfg: Config) -> None:
    await message.answer(
        texts.FEED_TEXT.format(share=cfg.author_share_percent),
        reply_markup=feed_menu(),
    )


@router.callback_query(MenuCB.filter(F.action == "authors"))
async def cb_authors(call: CallbackQuery, cfg: Config) -> None:
    await call.answer()
    if call.message:
        await call.message.answer(
            texts.FEED_TEXT.format(share=cfg.author_share_percent),
            reply_markup=feed_menu(),
        )


@router.callback_query(AuthorCB.filter(F.action == "feed"))
async def cb_feed(call: CallbackQuery, db: Database, cfg: Config) -> None:
    profiles = await db.list_profiles(limit=15)
    await call.answer()

    if not call.message:
        return

    if not profiles:
        await call.message.answer(texts.FEED_EMPTY, reply_markup=feed_menu())
        return

    items = [(p.id, p.title, p.price_stars, p.sales) for p in profiles]
    await call.message.answer(
        texts.FEED_TEXT.format(share=cfg.author_share_percent),
        reply_markup=authors_list(items),
    )


@router.callback_query(AuthorCB.filter(F.action == "open"))
async def cb_open(
    call: CallbackQuery, callback_data: AuthorCB, db: Database, cfg: Config
) -> None:
    await ensure_user(call.from_user, db, cfg)
    profile = (
        await db.get_profile(callback_data.profile_id)
        if callback_data.profile_id
        else await db.get_profile_by_owner(call.from_user.id)
    )

    if profile is None:
        await call.answer("Профиль не найден", show_alert=True)
        return

    is_owner = profile.owner_id == call.from_user.id
    if not is_owner and profile.approval_status != "approved":
        await call.answer("Профиль сейчас не опубликован", show_alert=True)
        return
    videos = await db.profile_videos(profile.id)
    bought = is_owner or await db.has_profile_purchase(call.from_user.id, profile.id)

    await call.answer()

    if is_owner:
        coins, earned = await db.coin_balance(call.from_user.id)
        text = texts.PROFILE_OWN.format(
            title=profile.title,
            bio=profile.bio or "—",
            videos=len(videos),
            price=price_text(profile.price_stars),
            sales=profile.sales,
            coins=coins,
            earned=earned,
            share=cfg.author_share_percent,
        )
    else:
        text = texts.PROFILE_VIEW.format(
            title=profile.title,
            bio=profile.bio or "—",
            videos=len(videos),
            price=price_text(profile.price_stars),
            sales=profile.sales,
        )

    if call.message:
        await call.message.answer(
            text,
            reply_markup=profile_kb(
                profile.id,
                price_text(profile.price_stars),
                bought,
                is_owner,
                profile_label(cfg, profile.price_stars)
                if cfg.crypto_enabled and not is_owner
                else None,
            ),
        )

    # Если доступ уже есть — сразу показываем кружки.
    if bought and videos and not is_owner:
        await call.message.answer(f"🎬 Кружков в профиле: <b>{len(videos)}</b>")


@router.callback_query(AuthorCB.filter(F.action == "mine"))
async def cb_mine(call: CallbackQuery, db: Database, cfg: Config) -> None:
    await ensure_user(call.from_user, db, cfg)
    profile = await db.get_profile_by_owner(call.from_user.id)
    await call.answer()

    if not call.message:
        return

    if profile is None:
        await call.message.answer(
            "👤 <b>Мой профиль</b>\n"
            "━━━━━━━━━━━━━━\n"
            "У тебя пока нет профиля.\n"
            f"Создай его и получай <b>{cfg.author_share_percent}%</b> "
            "с каждой продажи.",
            reply_markup=my_profile_kb(False),
        )
        return

    videos = await db.profile_videos(profile.id)
    coins, earned = await db.coin_balance(call.from_user.id)
    await call.message.answer(
        texts.PROFILE_OWN.format(
            title=profile.title,
            bio=profile.bio or "—",
            videos=len(videos),
            price=price_text(profile.price_stars),
            sales=profile.sales,
            coins=coins,
            earned=earned,
            share=cfg.author_share_percent,
        ),
        reply_markup=my_profile_kb(True),
    )
    if profile.approval_status == "pending":
        await call.message.answer("⏳ Профиль ожидает проверки администратора.")
    elif profile.approval_status == "rejected":
        await call.message.answer("❌ Профиль отклонён. Измени его и отправь на повторную проверку.")
    else:
        shows, viewers, sales = await db.profile_analytics(profile.id)
        await call.message.answer(
            f"📈 <b>Статистика профиля</b>\nПоказы кружков: {shows}\n"
            f"Уникальные зрители: {viewers}\nПродажи доступа: {sales}"
        )


# ------------------------------------------------------------ создание


@router.callback_query(AuthorCB.filter(F.action == "create"))
async def cb_create(call: CallbackQuery, state: FSMContext, cfg: Config) -> None:
    await state.set_state(ProfileForm.title)
    await call.answer()
    if call.message:
        await call.message.answer(texts.PROFILE_CREATE_ASK_TITLE)


@router.message(ProfileForm.title)
async def on_title(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not 2 <= len(title) <= 40:
        await message.answer("Название: от 2 до 40 символов. Попробуй ещё раз.")
        return

    await state.update_data(title=title)
    await state.set_state(ProfileForm.bio)
    await message.answer(texts.PROFILE_ASK_BIO)


@router.message(ProfileForm.bio)
async def on_bio(message: Message, state: FSMContext) -> None:
    bio = (message.text or "").strip()
    if len(bio) > 100:
        await message.answer("Слишком длинно, максимум 100 символов.")
        return

    await state.update_data(bio=bio or None)
    await state.set_state(ProfileForm.price)
    await message.answer(
        texts.PROFILE_ASK_PRICE.format(min_price=5, share=60)
    )


@router.message(ProfileForm.price)
async def on_price(message: Message, state: FSMContext, db: Database, cfg: Config, bot: Bot) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("Нужно целое число. Например: 25")
        return

    price = int(raw)
    if price < cfg.profile_min_price:
        await message.answer(f"Минимум {cfg.profile_min_price} ⭐.")
        return
    if price > 10_000:
        await message.answer("Слишком дорого, максимум 10000 ⭐.")
        return

    data = await state.get_data()
    await state.clear()

    assert message.from_user is not None
    profile = await db.create_profile(
        message.from_user.id,
        data.get("title") or "Без названия",
        data.get("bio"),
        price,
        approval_status="pending",
    )

    await message.answer(
        f"👤 Профиль «{profile.title}» отправлен на проверку. После одобрения он появится в ленте авторов.",
        reply_markup=my_profile_kb(True),
    )
    for admin_id in cfg.admin_ids:
        try:
            await bot.send_message(
                admin_id,
                f"👤 <b>Профиль на проверку</b>\n{profile.title}\nАвтор: <code>{profile.owner_id}</code>\n"
                f"Цена: {profile.price_stars} ⭐\n{profile.bio or 'Описание не указано'}",
                reply_markup=profile_moderation_kb(profile.id),
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("Не удалось отправить профиль администратору %s: %s", admin_id, exc)


# ------------------------------------------------------------- покупка


@router.callback_query(AuthorCB.filter(F.action == "buy"))
async def cb_buy(
    call: CallbackQuery, callback_data: AuthorCB, bot: Bot, db: Database, cfg: Config
) -> None:
    profile = await db.get_profile(callback_data.profile_id)
    if profile is None:
        await call.answer("Профиль не найден", show_alert=True)
        return

    if profile.owner_id == call.from_user.id:
        await call.answer(texts.PROFILE_SELF_PURCHASE, show_alert=True)
        return

    if not profile.is_active or profile.approval_status != "approved":
        await call.answer("Профиль пока не опубликован", show_alert=True)
        return

    if await db.has_profile_purchase(call.from_user.id, profile.id):
        await call.answer(texts.PROFILE_ALREADY_BOUGHT, show_alert=True)
        return

    await call.answer()
    await bot.send_invoice(
        chat_id=call.from_user.id,
        title=f"Доступ: {profile.title}",
        description=f"Все кружки автора «{profile.title}»",
        payload=payload(profile.id),
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=profile.title, amount=profile.price_stars)],
    )


@router.pre_checkout_query(is_profile_checkout)
async def pre_checkout(query: PreCheckoutQuery, db: Database) -> None:
    profile_id = parse_payload(query.invoice_payload)
    if profile_id is None:
        await query.answer(ok=False, error_message="Ошибка заказа")
        return

    profile = await db.get_profile(profile_id)
    if profile is None or not profile.is_active or profile.approval_status != "approved":
        await query.answer(ok=False, error_message=texts.PROFILE_HIDDEN_BY_AUTHOR)
        return

    await query.answer(ok=True)


@router.message(is_profile_payment)
async def on_profile_paid(message: Message, bot: Bot, db: Database, cfg: Config) -> None:
    payment = message.successful_payment
    assert payment is not None and message.from_user is not None

    profile_id = parse_payload(payment.invoice_payload)
    if profile_id is None:
        return

    # Защита от повторной обработки: charge_id уникален.
    if not await db.register_payment(
        user_id=message.from_user.id,
        charge_id=payment.telegram_payment_charge_id,
        amount=payment.total_amount,
        currency=payment.currency,
        views=0,
    ):
        await message.answer(texts.PAY_ALREADY)
        return

    result = await db.buy_profile(
        message.from_user.id, profile_id, cfg.author_share_percent
    )
    if result is None:
        await message.answer(texts.PROFILE_ALREADY_BOUGHT)
        return

    profile, author_cut = result
    videos = await db.profile_videos(profile.id)

    await message.answer(
        texts.PROFILE_PAID_BONUS.format(title=profile.title, videos=len(videos))
    )

    # Уведомляем автора о продаже и монетах.
    try:
        await bot.send_message(
            profile.owner_id,
            texts.PROFILE_SOLD_NOTIFY.format(
                title=profile.title, coins=author_cut, videos=len(videos)
            ),
        )
    except Exception as exc:  # noqa: BLE001
        log.info("Автор %s не получил уведомление: %s", profile.owner_id, exc)


@router.callback_query(AuthorCB.filter(F.action == "hide"))
async def cb_hide(call: CallbackQuery, callback_data: AuthorCB, db: Database) -> None:
    profile = await db.get_profile(callback_data.profile_id)
    if profile is None or profile.owner_id != call.from_user.id:
        await call.answer("Это не твой профиль", show_alert=True)
        return

    await db.set_profile_active(call.from_user.id, False)
    await call.answer("Профиль скрыт из ленты")
    if call.message:
        await call.message.answer(
            "🙈 Профиль скрыт. Покупатели его больше не увидят.\n"
            "Создай профиль заново или измени настройки, чтобы вернуть."
        )
