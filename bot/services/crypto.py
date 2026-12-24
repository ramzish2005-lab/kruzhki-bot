"""Оплата криптой через @CryptoBot (Crypto Pay API).

Схема:
  * бот выставляет счёт (createInvoice) и отдаёт пользователю ссылку;
  * пользователь платит в @CryptoBot;
  * оплату ловит кнопка «Я оплатил» и фоновый цикл (getInvoices);
  * начисление идёт ровно один раз: статус счёта в БД + уникальный charge_id.

Крипта дешевле звёзд, поэтому в текстах так и пишем.
"""

from __future__ import annotations

import asyncio
import logging

import aiohttp
from aiogram import Bot

from .. import texts
from ..config import Config
from ..db import CryptoInvoice, Database

log = logging.getLogger(__name__)

API_MAINNET = "https://pay.crypt.bot/api"
API_TESTNET = "https://testnet-pay.crypt.bot/api"
TIMEOUT_SECONDS = 20
POLL_INTERVAL = 30
EXPIRES_IN = 3600  # счёт живёт час
MIN_AMOUNT = 0.1  # меньше CryptoBot не выставит


class CryptoError(RuntimeError):
    """Crypto Pay API ответил ошибкой или недоступен."""


def format_amount(value: float | str) -> str:
    """0.30 -> '0.3', 1.0 -> '1'."""
    return f"{float(value):.2f}".rstrip("0").rstrip(".")


def amount_label(cfg: Config) -> str:
    """Цена пакета для человека: '0.3 USDT'."""
    return f"{format_amount(cfg.crypto_price)} {cfg.crypto_asset}"


def profile_price(cfg: Config, price_stars: int) -> str:
    """Цена профиля (он задан в ⭐) в крипте, но не ниже MIN_AMOUNT."""
    value = max(MIN_AMOUNT, round(price_stars * cfg.crypto_star_rate, 2))
    return format_amount(value)


def profile_label(cfg: Config, price_stars: int) -> str:
    return f"{profile_price(cfg, price_stars)} {cfg.crypto_asset}"


class CryptoPay:
    """Минимальный клиент Crypto Pay API: createInvoice + getInvoices."""

    def __init__(self, token: str, testnet: bool = False) -> None:
        self.token = token
        self.base_url = API_TESTNET if testnet else API_MAINNET

    async def _call(self, method: str, **params) -> object:
        headers = {"Crypto-Pay-API-Token": self.token}
        timeout = aiohttp.ClientTimeout(total=TIMEOUT_SECONDS)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    f"{self.base_url}/{method}", json=params, headers=headers
                ) as response:
                    payload = await response.json(content_type=None)
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise CryptoError(f"{method}: {exc}") from exc

        if not isinstance(payload, dict) or not payload.get("ok"):
            error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(error, dict):
                detail = f"{error.get('code', '')} {error.get('name', '')}".strip()
                raise CryptoError(f"{method}: {detail or error}")
            raise CryptoError(f"{method}: {payload!r}")
        return payload.get("result")

    async def create_invoice(
        self, asset: str, amount: str, description: str, payload: str
    ) -> dict:
        result = await self._call(
            "createInvoice",
            asset=asset,
            amount=amount,
            description=description[:1024],
            payload=payload[:4096],
            expires_in=EXPIRES_IN,
        )
        if not isinstance(result, dict):
            raise CryptoError("createInvoice: пустой ответ")
        return result

    async def get_me(self) -> dict:
        result = await self._call("getMe")
        if not isinstance(result, dict):
            raise CryptoError("getMe: пустой ответ")
        return result

    async def get_balance(self) -> list[dict]:
        result = await self._call("getBalance")
        items = result if isinstance(result, list) else []
        return [item for item in items if isinstance(item, dict)]

    async def get_invoices(self, invoice_ids: list[str]) -> list[dict]:
        if not invoice_ids:
            return []
        result = await self._call("getInvoices", invoice_ids=",".join(invoice_ids))
        items = result.get("items") if isinstance(result, dict) else None
        return [item for item in items or [] if isinstance(item, dict)]


_client: CryptoPay | None = None
_client_key: tuple[str, bool] | None = None


def get_client(cfg: Config) -> CryptoPay:
    """Клиент на процесс. Пересоздаётся, если админ сменил токен в /settings."""
    global _client, _client_key
    key = (cfg.crypto_token, cfg.crypto_testnet)
    if _client is None or (_client_key is not None and _client_key != key):
        _client = CryptoPay(cfg.crypto_token, testnet=cfg.crypto_testnet)
        _client_key = key
    return _client


def set_client(client: CryptoPay | None) -> None:
    """Подмена клиента — нужно тестам."""
    global _client, _client_key
    _client = client
    _client_key = None  # ручная подмена: не пересоздавать


async def verify_token(token: str, testnet: bool = False) -> str:
    """Проверяет токен через getMe. Возвращает название приложения."""
    client = CryptoPay(token, testnet=testnet)
    result = await client.get_me()
    name = str(result.get("name") or result.get("bot_username") or "CryptoBot")
    return name


def mask_token(token: str) -> str:
    if not token:
        return "не задан"
    return f"••••{token[-4:]}" if len(token) > 4 else "••••"


def net_label(testnet: bool) -> str:
    return "testnet (testnet-pay.crypt.bot)" if testnet else "mainnet (pay.crypt.bot)"


async def diagnose(cfg: Config, client: CryptoPay | None = None) -> str:
    """Отчёт для админа: что именно не так с оплатой криптой."""
    lines = ["🪙 <b>Диагностика @CryptoBot</b>"]
    lines.append(f"Токен: <b>{mask_token(cfg.crypto_token)}</b>")
    lines.append(f"Сеть: <b>{net_label(cfg.crypto_testnet)}</b>")
    lines.append(
        f"Цена пакета: <b>{format_amount(cfg.crypto_price)} {cfg.crypto_asset}</b>"
    )

    if not cfg.crypto_token:
        lines.append("")
        lines.append("❌ Токен не задан — крипта выключена.")
        lines.append("Впиши его: /settings → «Токен @CryptoBot».")
        return "\n".join(lines)

    api = client or CryptoPay(cfg.crypto_token, testnet=cfg.crypto_testnet)

    try:
        me = await api.get_me()
    except CryptoError as exc:
        lines.append("")
        lines.append(f"❌ getMe: <code>{exc}</code>")
        lines.append("")
        lines.append("<b>Что проверить:</b>")
        lines.append("• токен от @CryptoBot → сеть должна быть <b>mainnet</b> (тестнет = 0)")
        lines.append("• токен от @CryptoTestnetBot → сеть должна быть <b>testnet</b> (тестнет = 1)")
        lines.append("• токен скопирован целиком, без пробелов")
        return "\n".join(lines)

    lines.append(
        f"Приложение: <b>{me.get('name') or '?'}</b> "
        f"(@{me.get('bot_username') or '?'})"
    )

    try:
        balances = await api.get_balance()
    except CryptoError as exc:
        lines.append(f"❌ getBalance: <code>{exc}</code>")
        return "\n".join(lines)

    if balances:
        parts = [
            f"{item.get('currency_code', '?')}: {item.get('available', '0')}"
            for item in balances
        ]
        lines.append("Баланс: " + ", ".join(parts))
    else:
        lines.append("Баланс: пусто")

    lines.append("")
    lines.append("✅ Токен рабочий. Если счёт всё равно не создаётся — пришли текст ошибки.")
    return "\n".join(lines)


# --------------------------------------------------------------- начисление


async def settle_invoice(
    bot: Bot,
    db: Database,
    cfg: Config,
    invoice: CryptoInvoice,
    paid_amount: str | None = None,
) -> bool:
    """Начисляет покупку по оплаченному счёту. True — если начислили сейчас."""
    if not await db.finish_crypto_invoice(invoice.invoice_id, "paid"):
        return False  # уже обрабатывали

    amount = paid_amount or invoice.amount
    try:
        # В payments сумма хранится в сотых: 0.30 USDT -> 30.
        amount_hundredths = int(round(float(amount) * 100))
    except ValueError:
        amount_hundredths = 0

    await db.register_payment(
        user_id=invoice.user_id,
        charge_id=f"crypto:{invoice.invoice_id}",
        amount=amount_hundredths,
        currency=invoice.asset,
        views=invoice.views if invoice.purpose == "views" else 0,
    )

    if invoice.purpose in {"views", "shop"}:
        await db.track_purchase_event(invoice.user_id, "payment_completed", invoice.views, "crypto", "crypto")

    if invoice.purpose == "profile":
        await _settle_profile(bot, db, cfg, invoice)
        return True

    user = await db.get_user(invoice.user_id)
    from ..keyboards import payment_success_kb
    await _notify(
        bot,
        invoice.user_id,
        texts.CRYPTO_PAID_VIEWS.format(
            views=invoice.views, balance=user.balance if user else invoice.views
        ),
        reply_markup=payment_success_kb(),
    )
    return True


async def _settle_profile(
    bot: Bot, db: Database, cfg: Config, invoice: CryptoInvoice
) -> None:
    # allow_inactive: пользователь уже заплатил, доступ обязан открыться.
    result = await db.buy_profile(
        invoice.user_id, invoice.target_id, cfg.author_share_percent, allow_inactive=True
    )
    if result is None:
        await _notify(bot, invoice.user_id, texts.PROFILE_ALREADY_BOUGHT)
        return

    profile, author_cut = result
    videos = await db.profile_videos(profile.id)
    await _notify(
        bot,
        invoice.user_id,
        texts.PROFILE_PAID_BONUS.format(title=profile.title, videos=len(videos)),
    )
    await _notify(
        bot,
        profile.owner_id,
        texts.PROFILE_SOLD_NOTIFY.format(
            title=profile.title, coins=author_cut, videos=len(videos)
        ),
    )


async def _notify(bot: Bot, chat_id: int, text: str, reply_markup=None) -> None:
    try:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)
    except Exception as exc:  # noqa: BLE001
        log.info("Не удалось отправить сообщение %s: %s", chat_id, exc)


async def check_active_invoices(bot: Bot, db: Database, cfg: Config) -> int:
    """Спрашивает CryptoBot про активные счета. Возвращает число начисленных."""
    if not cfg.crypto_enabled:
        return 0

    invoices = await db.active_crypto_invoices()
    if not invoices:
        return 0

    by_id = {invoice.invoice_id: invoice for invoice in invoices}
    try:
        remote = await get_client(cfg).get_invoices(list(by_id))
    except CryptoError as exc:
        log.warning("CryptoPay недоступен: %s", exc)
        return 0

    settled = 0
    for item in remote:
        invoice = by_id.get(str(item.get("invoice_id")))
        if invoice is None:
            continue
        status = str(item.get("status"))
        if status == "paid":
            paid_amount = str(item.get("paid_amount") or invoice.amount)
            if await settle_invoice(bot, db, cfg, invoice, paid_amount):
                settled += 1
        elif status == "expired":
            await db.finish_crypto_invoice(invoice.invoice_id, "expired")
    return settled


async def crypto_loop(bot: Bot, db: Database, cfg: Config) -> None:
    """Фоновая проверка счетов: пользователю не нужно ничего нажимать."""
    log.info("Проверка крипто-счетов включена (каждые %s сек)", POLL_INTERVAL)

    while True:
        try:
            await asyncio.sleep(POLL_INTERVAL)
            settled = await check_active_invoices(bot, db, cfg)
            if settled:
                log.info("Оплат криптой подтверждено: %s", settled)
        except asyncio.CancelledError:
            log.info("Цикл проверки крипто-счетов остановлен")
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("Ошибка в цикле крипто-счетов: %s", exc)
            await asyncio.sleep(POLL_INTERVAL)
