"""Магазин просмотров: пакеты со скидками, оплата звёздами или криптой."""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, LabeledPrice, Message

from .. import texts
from ..config import Config
from ..db import Database
from ..keyboards import MenuCB, ShopCB, shop_choice_kb, shop_kb
from ..shop import PACKS, find_pack
from .common import ensure_user

router = Router(name="shop")
log = logging.getLogger(__name__)


async def show_shop(message: Message, user_id: int, db: Database, cfg: Config) -> None:
    """Экран магазина: баланс просмотров, монеты и список пакетов."""
    user = await db.get_user(user_id)
    await db.track_purchase_event(user_id, "shop_opened")
    coins, _earned = await db.coin_balance(user_id)
    lines = "\n".join(pack.line(cfg) for pack in PACKS)
    rows = [(pack.views, pack.button(cfg)) for pack in PACKS]
    await message.answer(
        texts.SHOP_TEXT.format(
            views=user.balance if user else 0, coins=coins, lines=lines
        ),
        reply_markup=shop_kb(rows),
    )


@router.message(F.text == "🛒 Магазин")
async def cmd_shop(message: Message, db: Database, cfg: Config) -> None:
    assert message.from_user is not None
    await ensure_user(message.from_user, db, cfg)
    await show_shop(message, message.from_user.id, db, cfg)


@router.callback_query(MenuCB.filter(F.action == "shop"))
async def cb_shop(call: CallbackQuery, db: Database, cfg: Config) -> None:
    await ensure_user(call.from_user, db, cfg)
    await call.answer()
    if call.message:
        await show_shop(call.message, call.from_user.id, db, cfg)


async def _send_stars_invoice(
    call: CallbackQuery, bot: Bot, cfg: Config, db: Database, views: int,
    source: str = "shop",
) -> None:
    pack = find_pack(views)
    if pack is None:
        await call.answer(texts.CRYPTO_UNAVAILABLE, show_alert=True)
        return

    payload = f"views:{call.from_user.id}:{pack.views}"
    if cfg.payment_mode == "provider":
        prices = [
            LabeledPrice(label=f"{pack.views} просмотров", amount=pack.price_rub * 100)
        ]
        currency = "RUB"
    else:
        prices = [
            LabeledPrice(label=f"{pack.views} просмотров", amount=pack.stars(cfg))
        ]
        currency = "XTR"

    try:
        await bot.send_invoice(
            chat_id=call.from_user.id,
            title=f"{pack.views} просмотров кружков",
            description=f"Пакет из магазина — {pack.usd_label(cfg)}",
            payload=payload,
            provider_token="" if cfg.payment_mode == "stars" else cfg.provider_token,
            currency=currency,
            prices=prices,
        )
        await db.track_purchase_event(call.from_user.id, "invoice_created", pack.views,
                                      "stars" if cfg.payment_mode == "stars" else "provider", source)
    except Exception as exc:  # noqa: BLE001
        log.exception("Не удалось выставить счёт магазина: %s", exc)
        await bot.send_message(call.from_user.id, texts.ERROR)


@router.callback_query(ShopCB.filter(F.method == "auto"))
async def cb_pack(
    call: CallbackQuery, callback_data: ShopCB, bot: Bot, db: Database, cfg: Config
) -> None:
    pack = find_pack(callback_data.views)
    if pack is None:
        await call.answer(texts.CRYPTO_UNAVAILABLE, show_alert=True)
        return

    await call.answer()
    await db.track_purchase_event(call.from_user.id, "package_selected", pack.views, source=callback_data.source)
    if not cfg.crypto_enabled:
        await _send_stars_invoice(call, bot, cfg, db, pack.views, callback_data.source)
        return

    invoice_method = "⭐ Звёздами" if cfg.payment_mode == "stars" else "💳 Картой"
    invoice_label = f"{invoice_method} — {pack.pay_label(cfg)}"
    await bot.send_message(
        call.from_user.id,
        texts.SHOP_CHOICE.format(
            views=pack.views,
            method=invoice_method,
            price=pack.pay_label(cfg),
            crypto=pack.crypto_label(cfg),
        ),
        reply_markup=shop_choice_kb(
            pack.views, invoice_label, pack.crypto_label(cfg), callback_data.source
        ),
    )


@router.callback_query(ShopCB.filter(F.method == "stars"))
async def cb_pack_stars(
    call: CallbackQuery, callback_data: ShopCB, bot: Bot, db: Database, cfg: Config
) -> None:
    await call.answer()
    await _send_stars_invoice(call, bot, cfg, db, callback_data.views, callback_data.source)
