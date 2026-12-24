"""Оплата криптой: счёт в @CryptoBot, проверка оплаты и начисление покупки."""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from .. import shop, texts
from ..config import Config
from ..db import Database
from ..keyboards import CryptoCB, crypto_invoice_kb
from ..services import crypto
from .common import ensure_user

router = Router(name="crypto")
log = logging.getLogger(__name__)


@router.message(Command("crypto"))
async def cmd_crypto(message: Message, cfg: Config) -> None:
    """Диагностика оплаты криптой: токен, сеть, приложение, баланс."""
    if message.from_user is None or not cfg.is_admin(message.from_user.id):
        return
    text = await crypto.diagnose(cfg)
    await message.answer(text, disable_web_page_preview=True)


@router.callback_query(CryptoCB.filter(F.action == "pay"))
async def cb_crypto_pay(
    call: CallbackQuery,
    callback_data: CryptoCB,
    bot: Bot,
    db: Database,
    cfg: Config,
) -> None:
    """Создаёт счёт в CryptoBot (или повторно показывает уже созданный)."""
    user = await ensure_user(call.from_user, db, cfg)

    if not cfg.crypto_enabled:
        await call.answer(texts.CRYPTO_UNAVAILABLE, show_alert=True)
        return

    purpose = callback_data.purpose
    target_id = callback_data.target_id
    views = 0

    if purpose == "shop":
        pack = shop.find_pack(target_id)
        if pack is None:
            await call.answer(texts.CRYPTO_UNAVAILABLE, show_alert=True)
            return
        views = pack.views
        amount = crypto.format_amount(pack.usd(cfg))
        what = texts.CRYPTO_VIEWS_WHAT.format(views=views)
        payload = f"shop:{user.user_id}:{views}"
    elif purpose == "profile":
        profile = await db.get_profile(target_id)
        if profile is None or not profile.is_active or profile.approval_status != "approved":
            await call.answer(texts.PROFILE_HIDDEN_BY_AUTHOR, show_alert=True)
            return
        if profile.owner_id == user.user_id:
            await call.answer(texts.PROFILE_SELF_PURCHASE, show_alert=True)
            return
        if await db.has_profile_purchase(user.user_id, profile.id):
            await call.answer(texts.PROFILE_ALREADY_BOUGHT, show_alert=True)
            return

        amount = crypto.profile_price(cfg, profile.price_stars)
        what = texts.CRYPTO_PROFILE_WHAT.format(title=profile.title)
        payload = f"profile:{profile.id}:{user.user_id}"
    else:
        purpose = "views"
        target_id = 0
        views = cfg.pay_pack_size
        amount = crypto.format_amount(cfg.crypto_price)
        what = texts.CRYPTO_VIEWS_WHAT.format(views=views)
        payload = f"views:{user.user_id}:{views}"

    existing = await db.active_crypto_invoice(user.user_id, purpose, target_id)
    if existing is not None and existing.amount == amount and existing.pay_url:
        await call.answer("Счёт уже создан — оплати по кнопке ниже")
        await _send_invoice(bot, user.user_id, existing.pay_url, what, amount, existing.asset, purpose, target_id)
        if purpose in {"views", "shop"}:
            await db.track_purchase_event(user.user_id, "invoice_created", views, "crypto", callback_data.source)
        return

    try:
        created = await crypto.get_client(cfg).create_invoice(
            asset=cfg.crypto_asset, amount=amount, description=what, payload=payload
        )
    except crypto.CryptoError as exc:
        log.warning("Не удалось создать счёт CryptoBot: %s", exc)
        if cfg.is_admin(call.from_user.id):
            await call.answer(
                f"Ошибка @CryptoBot:\n{str(exc)[:150]}\n\nДиагностика: /crypto",
                show_alert=True,
            )
        else:
            await call.answer(texts.CRYPTO_ERROR, show_alert=True)
        return

    invoice_id = str(created.get("invoice_id") or "")
    url = created.get("bot_invoice_url") or created.get("mini_app_invoice_url") or ""
    asset = str(created.get("asset") or cfg.crypto_asset)
    if not invoice_id or not url:
        log.error("CryptoBot вернул счёт без id или ссылки: %s", created)
        await call.answer(texts.CRYPTO_ERROR, show_alert=True)
        return

    await db.create_crypto_invoice(
        invoice_id=invoice_id,
        user_id=user.user_id,
        purpose=purpose,
        target_id=target_id,
        views=views,
        amount=amount,
        asset=asset,
        pay_url=url,
    )
    await call.answer()
    await _send_invoice(bot, user.user_id, url, what, amount, asset, purpose, target_id)
    if purpose in {"views", "shop"}:
        await db.track_purchase_event(user.user_id, "invoice_created", views, "crypto", callback_data.source)


async def _send_invoice(
    bot: Bot,
    chat_id: int,
    url: str,
    what: str,
    amount: str,
    asset: str,
    purpose: str,
    target_id: int,
) -> None:
    label = f"{crypto.format_amount(amount)} {asset}"
    await bot.send_message(
        chat_id,
        texts.CRYPTO_INVOICE.format(what=what, amount=label),
        reply_markup=crypto_invoice_kb(url, label, purpose, target_id),
        disable_web_page_preview=True,
    )


@router.callback_query(CryptoCB.filter(F.action == "check"))
async def cb_crypto_check(
    call: CallbackQuery,
    callback_data: CryptoCB,
    bot: Bot,
    db: Database,
    cfg: Config,
) -> None:
    """Кнопка «Я оплатил»: спрашивает CryptoBot и начисляет покупку."""
    if not cfg.crypto_enabled:
        await call.answer(texts.CRYPTO_UNAVAILABLE, show_alert=True)
        return

    invoice = await db.active_crypto_invoice(
        call.from_user.id, callback_data.purpose, callback_data.target_id
    )
    if invoice is None:
        await call.answer(texts.CRYPTO_NO_INVOICE, show_alert=True)
        return

    try:
        items = await crypto.get_client(cfg).get_invoices([invoice.invoice_id])
    except crypto.CryptoError as exc:
        log.warning("CryptoPay недоступен: %s", exc)
        await call.answer(texts.CRYPTO_ERROR, show_alert=True)
        return

    item = next(
        (row for row in items if str(row.get("invoice_id")) == invoice.invoice_id),
        None,
    )
    status = str(item.get("status")) if item else "active"

    if status == "paid":
        paid_amount = str(item.get("paid_amount") or invoice.amount)
        await crypto.settle_invoice(bot, db, cfg, invoice, paid_amount)
        await call.answer("Оплата получена ✅")
        return

    if status == "expired":
        await db.finish_crypto_invoice(invoice.invoice_id, "expired")
        await call.answer(texts.CRYPTO_EXPIRED, show_alert=True)
        return

    await call.answer(texts.CRYPTO_NOT_PAID, show_alert=True)
