"""Инлайн-клавиатуры и типизированные callback-данные."""

from __future__ import annotations

from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from . import texts


class MenuCB(CallbackData, prefix="menu"):
    action: str  # feed | submit | status | help | refs | reward | authors


class CheckSubCB(CallbackData, prefix="sub"):
    target: str  # main | sponsors


class FeedCB(CallbackData, prefix="feed"):
    action: str  # next | like | stop
    item_id: int = 0
    source: str = "random"
    category: str = ""


class ModerationCB(CallbackData, prefix="mod"):
    action: str  # ok | no
    item_id: int


class PayCB(CallbackData, prefix="pay"):
    size: int
    method: str = "auto"  # auto — показать выбор, stars — сразу счёт в ⭐


class CryptoCB(CallbackData, prefix="crypto"):
    action: str  # pay | check
    purpose: str = "views"  # views | shop | profile
    target_id: int = 0


class ShopCB(CallbackData, prefix="shop"):
    views: int
    method: str = "auto"  # auto — выбор способа, stars — сразу счёт в ⭐


class SettingsCB(CallbackData, prefix="set"):
    action: str  # edit | reset | close
    key: str = ""


class PushCB(CallbackData, prefix="push"):
    notification_id: int


# Тексты нижних кнопок: такие сообщения — действия, а не «письма» админу.
REPLY_BUTTONS: frozenset[str] = frozenset(
    {
        "▶️ Смотреть кружки",
        "🔎 Лента авторов",
        "📤 Отправить кружок",
        "📊 Мои просмотры",
        "👥 Пригласить друга",
        "🏆 Получить награду",
        "🛒 Магазин",
        "🏠 Меню",
        "⚙️ Настройки",
        "📈 Статистика",
        "❤️ Избранное",
        "🔥 Популярное",
        "🗂 Категории",
    }
)


class AuthorCB(CallbackData, prefix="author"):
    action: str  # feed | open | buy | mine | create | hide
    profile_id: int = 0


class SponsorCB(CallbackData, prefix="sponsor"):
    index: int


class CategoryCB(CallbackData, prefix="cat"):
    action: str  # feed | submit
    category: str


class ProfileModCB(CallbackData, prefix="profilemod"):
    action: str  # approve | reject
    profile_id: int


def main_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="▶️ Смотреть кружки", callback_data=MenuCB(action="feed"))
    builder.button(text="🔎 Лента авторов", callback_data=MenuCB(action="authors"))
    builder.button(text="📤 Отправить кружок", callback_data=MenuCB(action="submit"))
    builder.button(text="🔥 Популярное", callback_data=MenuCB(action="popular"))
    builder.button(text="❤️ Избранное", callback_data=MenuCB(action="favorites"))
    builder.button(text="🗂 Категории", callback_data=MenuCB(action="categories"))
    builder.button(text="👥 Пригласить друга", callback_data=MenuCB(action="refs"))
    builder.button(text="🏆 Получить награду", callback_data=MenuCB(action="reward"))
    builder.button(text="🛒 Магазин", callback_data=MenuCB(action="shop"))
    builder.button(text="📊 Мои просмотры", callback_data=MenuCB(action="status"))
    builder.adjust(2, 2, 2, 2, 2)
    return builder.as_markup()


def reward_kb(admin_contact: str, ready: bool, link: str | None = None) -> InlineKeyboardMarkup:
    """Экран награды: позвать друга или написать админу."""
    builder = InlineKeyboardBuilder()
    if ready:
        builder.row(
            InlineKeyboardButton(
                text=f"✍️ Написать @{admin_contact}",
                url=f"https://t.me/{admin_contact}",
            )
        )
    elif link:
        builder.row(
            InlineKeyboardButton(
                text="👥 Пригласить друга",
                callback_data=MenuCB(action="refs").pack(),
            )
        )
    builder.row(
        InlineKeyboardButton(text="◀️ В меню", callback_data=MenuCB(action="status").pack())
    )
    return builder.as_markup()


def reply_menu(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="▶️ Смотреть кружки"), KeyboardButton(text="🔎 Лента авторов")],
        [KeyboardButton(text="📤 Отправить кружок"), KeyboardButton(text="📊 Мои просмотры")],
        [KeyboardButton(text="🔥 Популярное"), KeyboardButton(text="❤️ Избранное")],
        [KeyboardButton(text="🗂 Категории")],
        [KeyboardButton(text="👥 Пригласить друга"), KeyboardButton(text="🏆 Получить награду")],
        [KeyboardButton(text="🛒 Магазин")],
    ]
    if is_admin:
        rows.append([KeyboardButton(text="⚙️ Настройки")])
        rows.append([KeyboardButton(text="📈 Статистика")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def sub_gate(url: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text="📣 Подписаться на канал", url=url))
    builder.row(
        InlineKeyboardButton(
            text="✅ Проверить подписку", callback_data=CheckSubCB(target="main").pack()
        )
    )
    return builder.as_markup()


def sponsor_gate(sponsors: list[tuple[str, str]], bonus: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for index, (title, url) in enumerate(sponsors):
        builder.row(
            InlineKeyboardButton(text=f"📣 {title}", url=url),
            InlineKeyboardButton(
                text="✅", callback_data=SponsorCB(index=index).pack()
            ),
        )
    builder.row(
        InlineKeyboardButton(
            text=f"🎁 Проверить и получить +{bonus}",
            callback_data=CheckSubCB(target="sponsors").pack(),
        )
    )
    return builder.as_markup()


def pay_gate(
    size: int, price_label: str, crypto_label: str | None = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"💳 Купить {size} просмотров — {price_label}",
            callback_data=PayCB(size=size).pack(),
        )
    )
    if crypto_label:
        builder.row(
            InlineKeyboardButton(
                text=f"🪙 Криптой — {crypto_label} (дешевле)",
                callback_data=CryptoCB(action="pay", purpose="views").pack(),
            )
        )
    return builder.as_markup()


def no_views_gate(
    size: int,
    price_label: str,
    referral_views: int,
    crypto_label: str | None = None,
) -> InlineKeyboardMarkup:
    """Когда просмотры кончились: рефералка или покупка."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"👥 Пригласить друга (+{referral_views} бесплатно)",
            callback_data=MenuCB(action="refs").pack(),
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"💳 Купить {size} просмотров — {price_label}",
            callback_data=PayCB(size=size).pack(),
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="🛒 Магазин — пакеты со скидкой",
            callback_data=MenuCB(action="shop").pack(),
        )
    )
    if crypto_label:
        builder.row(
            InlineKeyboardButton(
                text=f"🪙 Криптой — {crypto_label} (дешевле)",
                callback_data=CryptoCB(action="pay", purpose="views").pack(),
            )
        )
    return builder.as_markup()


def shop_kb(packs: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    """Кнопки пакетов магазина: (views, подпись)."""
    builder = InlineKeyboardBuilder()
    for views, label in packs:
        builder.row(
            InlineKeyboardButton(
                text=label, callback_data=ShopCB(views=views).pack()
            )
        )
    return builder.as_markup()


def shop_choice_kb(
    views: int, stars_label: str, crypto_label: str
) -> InlineKeyboardMarkup:
    """Способ оплаты пакета из магазина: звёзды или крипта."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"⭐ Звёздами — {stars_label}",
            callback_data=ShopCB(views=views, method="stars").pack(),
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"🪙 Криптой — {crypto_label} (дешевле)",
            callback_data=CryptoCB(action="pay", purpose="shop", target_id=views).pack(),
        )
    )
    return builder.as_markup()


def pay_choice_kb(
    size: int, stars_label: str, crypto_label: str
) -> InlineKeyboardMarkup:
    """Выбор способа оплаты пакета: звёзды или крипта (дешевле)."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"⭐ Звёздами — {stars_label}",
            callback_data=PayCB(size=size, method="stars").pack(),
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"🪙 Криптой — {crypto_label} (дешевле)",
            callback_data=CryptoCB(action="pay", purpose="views").pack(),
        )
    )
    return builder.as_markup()


def crypto_invoice_kb(
    url: str, amount_label: str, purpose: str, target_id: int
) -> InlineKeyboardMarkup:
    """Под счётом CryptoBot: кнопка оплаты и «Я оплатил»."""
    builder = InlineKeyboardBuilder()
    builder.row(InlineKeyboardButton(text=f"🪙 Оплатить {amount_label}", url=url))
    builder.row(
        InlineKeyboardButton(
            text="✅ Я оплатил",
            callback_data=CryptoCB(
                action="check", purpose=purpose, target_id=target_id
            ).pack(),
        )
    )
    return builder.as_markup()


def feed_kb(item_id: int, favorite: bool = False, source: str = "random", category: str = "") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⏭ Дальше", callback_data=FeedCB(action="next", item_id=item_id, source=source, category=category).pack())
    builder.button(text="❤️ Нравится", callback_data=FeedCB(action="like", item_id=item_id).pack())
    builder.button(text="💔 Убрать из избранного" if favorite else "⭐ В избранное", callback_data=FeedCB(action="favorite", item_id=item_id, source=source, category=category).pack())
    builder.button(text="⏹ Стоп", callback_data=FeedCB(action="stop", item_id=item_id).pack())
    builder.adjust(2, 1)
    return builder.as_markup()


def moderation_kb(item_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="✅ Принять", callback_data=ModerationCB(action="ok", item_id=item_id).pack()
    )
    builder.button(
        text="❌ Отклонить", callback_data=ModerationCB(action="no", item_id=item_id).pack()
    )
    builder.adjust(2)
    return builder.as_markup()


def profile_moderation_kb(profile_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Одобрить", callback_data=ProfileModCB(action="approve", profile_id=profile_id).pack())
    builder.button(text="❌ Отклонить", callback_data=ProfileModCB(action="reject", profile_id=profile_id).pack())
    builder.adjust(2)
    return builder.as_markup()


def referral_kb(link: str) -> InlineKeyboardMarkup:
    """Под реферальным экраном: поделиться ссылкой или вернуться в меню."""
    builder = InlineKeyboardBuilder()
    share_text = "Смотри+кружки+в+этом+боте+—+заходи+по+моей+ссылке"
    builder.row(
        InlineKeyboardButton(
            text="📤 Поделиться ссылкой",
            url=f"https://t.me/share/url?url={link}&text={share_text}",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="◀️ В меню", callback_data=MenuCB(action="status").pack()
        )
    )
    return builder.as_markup()


def back_to_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⬅️ В меню", callback_data=MenuCB(action="status").pack())
    return builder.as_markup()


def push_kb(notification_id: int) -> InlineKeyboardMarkup:
    """Кнопка под напоминанием: открыть один кружок бесплатно."""
    builder = InlineKeyboardBuilder()
    builder.button(
        text=texts.PUSH_BUTTON,
        callback_data=PushCB(notification_id=notification_id).pack(),
    )
    return builder.as_markup()


def feed_menu() -> InlineKeyboardMarkup:
    """Раздел «Лента авторов»."""
    builder = InlineKeyboardBuilder()
    builder.button(
        text="🎬 Смотреть авторов", callback_data=AuthorCB(action="feed").pack()
    )
    builder.button(
        text="👤 Мой профиль", callback_data=AuthorCB(action="mine").pack()
    )
    builder.button(text="◀️ В меню", callback_data=MenuCB(action="status").pack())
    builder.adjust(1)
    return builder.as_markup()


def authors_list(items: list[tuple[int, str, int, int]]) -> InlineKeyboardMarkup:
    """items: (profile_id, title, price, sales)."""
    builder = InlineKeyboardBuilder()
    for profile_id, title, price, sales in items:
        builder.row(
            InlineKeyboardButton(
                text=f"👤 {title} — {price} ⭐ ({sales} продаж)",
                callback_data=AuthorCB(action="open", profile_id=profile_id).pack(),
            )
        )
    builder.row(
        InlineKeyboardButton(text="◀️ Назад", callback_data=MenuCB(action="authors").pack())
    )
    return builder.as_markup()


def categories_kb(items: list[tuple[str, str]], action: str = "feed") -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for category, label in items:
        builder.row(InlineKeyboardButton(
            text=label, callback_data=CategoryCB(action=action, category=category).pack()
        ))
    builder.row(InlineKeyboardButton(text="◀️ В меню", callback_data=MenuCB(action="status").pack()))
    return builder.as_markup()


def favorites_kb(items: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for video_id, label in items:
        builder.row(InlineKeyboardButton(
            text=label, callback_data=FeedCB(action="open", item_id=video_id, source="favorites").pack()
        ))
    builder.row(InlineKeyboardButton(text="◀️ В меню", callback_data=MenuCB(action="status").pack()))
    return builder.as_markup()


def profile_kb(
    profile_id: int,
    price_label: str,
    bought: bool,
    is_owner: bool = False,
    crypto_label: str | None = None,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if is_owner:
        builder.row(
            InlineKeyboardButton(
                text="✏️ Изменить профиль",
                callback_data=AuthorCB(action="create").pack(),
            )
        )
        builder.row(
            InlineKeyboardButton(
                text="🙈 Скрыть профиль",
                callback_data=AuthorCB(action="hide", profile_id=profile_id).pack(),
            )
        )
    elif bought:
        builder.row(
            InlineKeyboardButton(
                text="🎬 Смотреть кружки",
                callback_data=AuthorCB(action="open", profile_id=profile_id).pack(),
            )
        )
    else:
        builder.row(
            InlineKeyboardButton(
                text=f"🛒 Купить доступ — {price_label}",
                callback_data=AuthorCB(action="buy", profile_id=profile_id).pack(),
            )
        )
        if crypto_label:
            builder.row(
                InlineKeyboardButton(
                    text=f"🪙 Криптой — {crypto_label} (дешевле)",
                    callback_data=CryptoCB(
                        action="pay", purpose="profile", target_id=profile_id
                    ).pack(),
                )
            )
    builder.row(
        InlineKeyboardButton(
            text="◀️ К авторам", callback_data=AuthorCB(action="feed").pack()
        )
    )
    builder.adjust(1)
    return builder.as_markup()


def my_profile_kb(has_profile: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if has_profile:
        builder.row(
            InlineKeyboardButton(
                text="👁 Открыть профиль",
                callback_data=AuthorCB(action="open").pack(),
            )
        )
        builder.row(
            InlineKeyboardButton(
                text="✏️ Изменить",
                callback_data=AuthorCB(action="create").pack(),
            )
        )
    else:
        builder.row(
            InlineKeyboardButton(
                text="➕ Создать профиль",
                callback_data=AuthorCB(action="create").pack(),
            )
        )
    builder.row(
        InlineKeyboardButton(text="◀️ Назад", callback_data=MenuCB(action="authors").pack())
    )
    return builder.as_markup()


def settings_panel(rows: list[tuple[str, str, str]]) -> InlineKeyboardMarkup:
    """rows: (key, label, formatted_value)."""
    builder = InlineKeyboardBuilder()
    for key, label, value in rows:
        builder.row(
            InlineKeyboardButton(
                text=f"{label}: {value}",
                callback_data=SettingsCB(action="edit", key=key).pack(),
            )
        )
    builder.row(
        InlineKeyboardButton(
            text="🔄 Сбросить всё к значениям из .env",
            callback_data=SettingsCB(action="reset").pack(),
        )
    )
    builder.row(
        InlineKeyboardButton(
            text="✖️ Закрыть", callback_data=SettingsCB(action="close").pack()
        )
    )
    return builder.as_markup()
