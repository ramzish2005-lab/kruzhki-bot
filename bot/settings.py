"""Настройки, которые админ меняет прямо в Telegram.

Значения хранятся в таблице settings и при старте накладываются поверх .env.
Изменения применяются сразу — перезапуск не нужен.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .config import Config
from .db import Database


class SettingError(ValueError):
    """Значение не подходит."""


@dataclass(frozen=True)
class Setting:
    key: str
    attr: str
    label: str
    kind: str  # "int" | "bool" | "text" | "float" | "secret"
    minimum: float = 0
    maximum: float = 1_000_000
    hint: str = ""
    upper: bool = False  # text/secret: привести к ВЕРХНЕМУ регистру
    allow_empty: bool = False  # secret: пустое значение разрешено (выключить)
    choices: tuple[str, ...] = ()  # допустимые значения (для text)

    def format(self, value: Any) -> str:
        if self.kind == "bool":
            return "вкл" if value else "выкл"
        if self.kind == "float":
            return f"{float(value):g}"
        if self.kind == "secret":
            text = str(value or "")
            if not text:
                return "не задан"
            return f"••••{text[-4:]}" if len(text) > 4 else "••••"
        return str(value)


SETTINGS: tuple[Setting, ...] = (
    Setting(
        key="MAX_SUBMISSIONS_PER_DAY",
        attr="max_submissions_per_day",
        label="Кружков за сутки",
        kind="int",
        maximum=1000,
        hint="Максимум отправок на модерацию за последние 24 часа (0 — без лимита)",
    ),
    Setting(
        key="FREE_VIEWS",
        attr="free_views",
        label="Бесплатных просмотров",
        kind="int",
        maximum=10_000,
        hint="Сколько кружков новый пользователь смотрит бесплатно",
    ),
    Setting(
        key="BONUS_VIEWS",
        attr="bonus_views",
        label="Бонус за спонсоров",
        kind="int",
        maximum=10_000,
        hint="Просмотры за подписку на каналы-партнёры (0 — отключить)",
    ),
    Setting(
        key="REFERRAL_VIEWS",
        attr="referral_views",
        label="Просмотров за друга",
        kind="int",
        maximum=10_000,
        hint="Сколько получает пригласивший, когда друг подпишется на канал",
    ),
    Setting(
        key="PAY_PACK_SIZE",
        attr="pay_pack_size",
        label="Просмотров в пакете",
        kind="int",
        minimum=1,
        maximum=10_000,
        hint="Сколько просмотров даёт одна покупка",
    ),
    Setting(
        key="PAY_PACK_STARS",
        attr="pay_pack_stars",
        label="Цена пакета (звёзды)",
        kind="int",
        minimum=1,
        maximum=1_000_000,
        hint="Цена в Telegram Stars",
    ),
    Setting(
        key="PAY_PACK_RUB",
        attr="pay_pack_rub",
        label="Цена пакета (рубли)",
        kind="int",
        minimum=1,
        maximum=1_000_000,
        hint="Используется только в режиме provider",
    ),
    Setting(
        key="VIEW_TTL_MINUTES",
        attr="view_ttl_minutes",
        label="Сколько минут живёт кружок",
        kind="int",
        minimum=1,
        maximum=1440,
        hint="Через сколько минут кружок исчезает из чата",
    ),
    Setting(
        key="FREE_REFILL_VIEWS",
        attr="free_refill_views",
        label="Бонус просмотров (авто)",
        kind="int",
        minimum=0,
        maximum=10_000,
        hint="Сколько бесплатных просмотров начислять всем автоматически (0 — выключить)",
    ),
    Setting(
        key="FREE_REFILL_HOURS",
        attr="free_refill_hours",
        label="Бонус: интервал, часов",
        kind="int",
        minimum=1,
        maximum=720,
        hint="Раз в сколько часов начислять бесплатные просмотры",
    ),
    Setting(
        key="FEED_REPEAT_MINUTES",
        attr="feed_repeat_minutes",
        label="Повтор кружка через, мин",
        kind="int",
        minimum=0,
        maximum=525_600,
        hint="0 — один и тот же кружок пользователю больше не приходит никогда",
    ),
    Setting(
        key="NOTIFY_HOURS",
        attr="notify_hours",
        label="Часов между напоминаниями",
        kind="int",
        minimum=1,
        maximum=168,
        hint="Раз в сколько часов бот сам пишет пользователям",
    ),
    Setting(
        key="PUSH_DELETE_OLD",
        attr="push_delete_old",
        label="Удалять старое напоминание",
        kind="bool",
        hint="1 — старое сообщение удаляется, 0 — остаётся, но кнопка гаснет",
    ),
    Setting(
        key="REFERRAL_GOAL",
        attr="referral_goal",
        label="Друзей для награды",
        kind="int",
        minimum=1,
        maximum=1000,
        hint="Сколько друзей нужно пригласить, чтобы получить награду",
    ),
    Setting(
        key="ADMIN_CONTACT",
        attr="admin_contact",
        label="Контакт админа",
        kind="text",
        maximum=64,
        hint="Username без @ — кому писать за наградой",
    ),
    Setting(
        key="FEED_INCLUDE_OWN",
        attr="feed_include_own",
        label="Показывать свои кружки",
        kind="bool",
        hint="1 — автор видит свои кружки в ленте, 0 — нет",
    ),
    Setting(
        key="CRYPTO_BOT_TOKEN",
        attr="crypto_token",
        label="Токен @CryptoBot",
        kind="secret",
        maximum=200,
        allow_empty=True,
        hint=(
            "Токен Crypto Pay: @CryptoBot → /pay → Create App → API token. "
            "Пришли 0, чтобы выключить крипту"
        ),
    ),
    Setting(
        key="CRYPTO_ASSET",
        attr="crypto_asset",
        label="Валюта крипты",
        kind="text",
        maximum=10,
        upper=True,
        choices=("USDT", "USDC", "TON", "BTC", "ETH", "BNB", "TRX", "SOL"),
        hint=(
            "Только крипта: USDT, USDC, TON, BTC, ETH, BNB, TRX, SOL. "
            "Рубли — это не крипта (для рублей есть звёзды/провайдер)"
        ),
    ),
    Setting(
        key="CRYPTO_TESTNET",
        attr="crypto_testnet",
        label="Крипта: тестовая сеть",
        kind="bool",
        hint="1 — testnet (@CryptoTestnetBot) для проверки, 0 — реальные деньги",
    ),
    Setting(
        key="SHOP_USD_RATE",
        attr="shop_usd_rate",
        label="Магазин: ₽ за $1",
        kind="float",
        minimum=1,
        maximum=1000,
        hint="Курс для показа цен магазина в долларах (цены заданы в рублях)",
    ),
    Setting(
        key="SHOP_STARS_PER_USD",
        attr="shop_stars_per_usd",
        label="Магазин: ⭐ за $1",
        kind="float",
        minimum=1,
        maximum=1000,
        hint="Сколько звёзд стоит 1 доллар при оплате пакетов звёздами",
    ),
    Setting(
        key="CRYPTO_PRICE",
        attr="crypto_price",
        label="Цена пакета (крипта)",
        kind="float",
        minimum=0.01,
        maximum=100_000,
        hint="Цена пакета в CRYPTO_ASSET (обычно USDT). Крипта дешевле звёзд",
    ),
    Setting(
        key="CRYPTO_STAR_RATE",
        attr="crypto_star_rate",
        label="Курс: крипта за 1 ⭐",
        kind="float",
        minimum=0.0001,
        maximum=1_000,
        hint="Сколько USDT стоит 1 ⭐ при покупке профиля автора криптой",
    ),
)

BY_KEY: dict[str, Setting] = {setting.key: setting for setting in SETTINGS}


def parse_value(setting: Setting, raw: str) -> Any:
    """Превращает ввод админа в значение нужного типа."""
    text = raw.strip().lower()

    if setting.kind == "bool":
        if text in ("1", "да", "yes", "y", "вкл", "on", "true"):
            return True
        if text in ("0", "нет", "no", "n", "выкл", "off", "false"):
            return False
        raise SettingError("Напиши 1 (включить) или 0 (выключить)")

    if setting.kind in ("text", "secret"):
        value = raw.strip().lstrip("@")
        if not value:
            if setting.kind == "secret" and setting.allow_empty:
                return ""
            raise SettingError("Нужно непустое значение")
        if setting.kind == "secret" and value in ("0", "нет", "no", "выкл", "off", "-"):
            if setting.allow_empty:
                return ""
        if len(value) > setting.maximum:
            raise SettingError(f"Максимум: {setting.maximum} символов")
        if setting.kind == "secret":
            if not re.fullmatch(r"[A-Za-z0-9_:.\-]+", value):
                raise SettingError("Токен: только латиница, цифры и символы : _ . -")
        elif not re.fullmatch(r"[A-Za-z0-9_]+", value):
            raise SettingError("Только латиница, цифры и _ (username без @)")
        result = value.upper() if setting.upper else value
        if setting.choices and result.upper() not in setting.choices:
            raise SettingError(
                "Можно только: " + ", ".join(setting.choices)
            )
        return result

    if setting.kind == "float":
        try:
            fraction = float(text.replace(",", "."))
        except ValueError as exc:
            raise SettingError("Нужно число, например 0.3") from exc
        if fraction < setting.minimum:
            raise SettingError(f"Минимум: {setting.minimum:g}")
        if fraction > setting.maximum:
            raise SettingError(f"Максимум: {setting.maximum:g}")
        return round(fraction, 4)

    try:
        number = int(text)
    except ValueError as exc:
        raise SettingError("Нужно целое число") from exc

    if number < setting.minimum:
        raise SettingError(f"Минимум: {setting.minimum}")
    if number > setting.maximum:
        raise SettingError(f"Максимум: {setting.maximum}")
    return number


def to_storage(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def apply_value(cfg: Config, setting: Setting, value: Any) -> None:
    setattr(cfg, setting.attr, value)


async def load_settings(db: Database, cfg: Config) -> list[str]:
    """Накладывает сохранённые настройки поверх .env. Возвращает список ключей."""
    stored = await db.get_settings()
    applied: list[str] = []

    for key, raw in stored.items():
        setting = BY_KEY.get(key)
        if setting is None:
            continue
        try:
            apply_value(cfg, setting, parse_value(setting, raw))
            applied.append(key)
        except SettingError:
            # Испорченное значение в базе не должно ломать запуск бота.
            continue
    return applied


async def save_setting(
    db: Database, cfg: Config, key: str, raw: str, admin_id: int | None = None
) -> tuple[Setting, Any]:
    """Проверяет, сохраняет и сразу применяет настройку."""
    setting = BY_KEY.get(key)
    if setting is None:
        raise SettingError("Неизвестная настройка")

    value = parse_value(setting, raw)
    await db.set_setting(key, to_storage(value), admin_id)
    apply_value(cfg, setting, value)
    return setting, value


def current_rows(cfg: Config) -> list[tuple[Setting, Any]]:
    return [(setting, getattr(cfg, setting.attr)) for setting in SETTINGS]
