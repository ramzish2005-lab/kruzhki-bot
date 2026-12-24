"""Админские команды: статистика, ручная выдача просмотров, блокировка."""

from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from .. import texts
from ..config import Config
from ..db import Database
from ..keyboards import ProfileModCB, profile_moderation_kb
from .common import menu_for

router = Router(name="admin")


def _admin_only(message: Message, cfg: Config) -> bool:
    assert message.from_user is not None
    return cfg.is_admin(message.from_user.id)


@router.message(Command("stats"))
@router.message(F.text == "📈 Статистика")
async def cmd_stats(message: Message, cfg: Config, db: Database) -> None:
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return
    stats = await db.stats()
    await message.answer(
        texts.ADMIN_STATS.format(
            users=stats.users,
            active=stats.active_24h,
            published=stats.published,
            pending=stats.pending,
            views=stats.views,
            payments=stats.payments,
            amount=stats.amount,
            sponsor_subs=stats.sponsor_subs,
        )
    )


@router.message(Command("funnel"))
async def cmd_funnel(message: Message, cfg: Config, db: Database) -> None:
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return
    from datetime import timedelta
    from ..db import iso, utcnow
    recent = await db.funnel(iso(utcnow() - timedelta(days=30)))
    total = await db.funnel()
    recent_purchase = await db.purchase_funnel(iso(utcnow() - timedelta(days=30)))
    total_purchase = await db.purchase_funnel()
    def stage(data, name):
        count, people = data.get(name, (0, 0))
        return f"{count} событий / {people} пользователей"
    await message.answer(
        "📊 <b>Воронка за 30 дней</b>\n"
        f"Зарегистрировались: {recent['registered']}\n"
        f"Посмотрели кружок: {recent['viewed']}\n"
        f"Приглашённые друзья: {recent['invited']}\n"
        f"Покупатели: {recent['buyers']}\n\n"
        "<b>За всё время</b>\n"
        f"Регистрации: {total['registered']} · просмотрели: {total['viewed']}\n"
        f"Приглашённые: {total['invited']} · покупатели: {total['buyers']}\n\n"
        "<b>Покупка за 30 дней</b>\n"
        f"Гейт: {stage(recent_purchase, 'gate_shown')}\n"
        f"Магазин: {stage(recent_purchase, 'shop_opened')}\n"
        f"Пакет: {stage(recent_purchase, 'package_selected')}\n"
        f"Счёт: {stage(recent_purchase, 'invoice_created')}\n"
        f"Оплата: {stage(recent_purchase, 'payment_completed')}\n\n"
        "<b>Покупка за всё время</b>\n"
        f"Гейт: {stage(total_purchase, 'gate_shown')} · магазин: {stage(total_purchase, 'shop_opened')}\n"
        f"Пакет: {stage(total_purchase, 'package_selected')}\n"
        f"Счёт: {stage(total_purchase, 'invoice_created')}\n"
        f"Оплата: {stage(total_purchase, 'payment_completed')}"
    )


@router.message(Command("profiles_pending"))
async def cmd_profiles_pending(message: Message, cfg: Config, db: Database) -> None:
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return
    profiles = await db.pending_profiles()
    if not profiles:
        await message.answer("Очередь профилей пуста.")
        return
    for profile in profiles:
        await message.answer(
            f"👤 <b>{profile.title}</b>\nАвтор: <code>{profile.owner_id}</code>\n"
            f"Цена: {profile.price_stars} ⭐\n{profile.bio or 'Описание не указано'}",
            reply_markup=profile_moderation_kb(profile.id),
        )


@router.callback_query(ProfileModCB.filter())
async def profile_moderation(
    call: CallbackQuery, callback_data: ProfileModCB, cfg: Config, db: Database, bot: Bot
) -> None:
    if not cfg.is_admin(call.from_user.id):
        await call.answer(texts.ADMIN_ONLY, show_alert=True)
        return
    profile = await db.get_profile(callback_data.profile_id)
    if profile is None or profile.approval_status != "pending":
        await call.answer("Профиль уже обработан", show_alert=True)
        return
    status = "approved" if callback_data.action == "approve" else "rejected"
    await db.set_profile_approval(profile.id, status)
    await db.set_profile_active(profile.owner_id, status == "approved")
    await call.answer("Профиль одобрен" if status == "approved" else "Профиль отклонён")
    if call.message:
        await call.message.edit_reply_markup(reply_markup=None)
    try:
        await bot.send_message(profile.owner_id,
            "✅ Твой профиль одобрен и опубликован." if status == "approved"
            else "❌ Профиль отклонён. Измени его и отправь на повторную проверку.")
    except Exception:  # noqa: BLE001
        pass


@router.message(Command("give"))
async def cmd_give(
    message: Message, command: CommandObject, cfg: Config, db: Database, bot: Bot
) -> None:
    """/give <user_id> <views> — ручное начисление просмотров."""
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return

    args = (command.args or "").split()
    if len(args) != 2 or not all(part.lstrip("-").isdigit() for part in args):
        await message.answer("Формат: /give <user_id> <views>")
        return

    user_id, views = int(args[0]), int(args[1])
    user = await db.get_user(user_id)
    if user is None:
        await message.answer("Пользователь не найден в базе.")
        return

    await db.add_views(user_id, views)
    updated = await db.get_user(user_id)
    await message.answer(
        f"Пользователю <code>{user_id}</code> начислено {views}. "
        f"Баланс: <b>{updated.balance if updated else '?'}</b>"
    )
    try:
        await bot.send_message(user_id, f"🎁 Тебе начислено {views} просмотров!")
    except Exception:  # noqa: BLE001
        pass


@router.message(Command("ban", "unban"))
async def cmd_ban(
    message: Message, command: CommandObject, cfg: Config, db: Database
) -> None:
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return

    raw = (command.args or "").strip()
    if not raw.lstrip("-").isdigit():
        await message.answer("Формат: /ban <user_id> или /unban <user_id>")
        return

    blocked = command.command == "ban"
    await db.set_blocked(int(raw), blocked)
    await message.answer(
        f"Пользователь <code>{raw}</code> {'заблокирован' if blocked else 'разблокирован'}."
    )


@router.message(Command("pending"))
async def cmd_pending(message: Message, cfg: Config, db: Database) -> None:
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return
    pending = await db.count_pending()
    await message.answer(f"Кружков на модерации: <b>{pending}</b>")


@router.message(Command("push_test"))
async def cmd_push_test(message: Message, cfg: Config, db: Database, bot: Bot) -> None:
    """Отправляет напоминание только тебе — для проверки текста и кнопки."""
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return

    assert message.from_user is not None
    from ..services.push import notify_user

    sent = await notify_user(bot, db, cfg, message.from_user.id)
    if sent:
        await message.answer("✅ Напоминание отправлено (смотри выше).")
    else:
        await message.answer(
            "⚠️ Не отправилось: возможно, в ленте нет кружков, "
            "которые ты ещё не видел. Добавь кружок в канал и попробуй снова."
        )


@router.message(Command("backup"))
async def cmd_backup(message: Message, cfg: Config, db: Database) -> None:
    """Присылает админу файл базы данных (резервная копия)."""
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return

    try:
        from aiogram.types import FSInputFile

        await db.checkpoint()  # сбрасываем WAL в основной файл
        if not cfg.db_path.exists():
            await message.answer("❌ Файл базы не найден.")
            return

        await message.answer("🗄 Отправляю резервную копию базы…")
        await message.answer_document(
            FSInputFile(cfg.db_path, filename="bot-backup.db"),
            caption=(
                f"Резервная копия базы\n"
                f"Пользователей: {await db.count_users()}"
            ),
        )
    except Exception as exc:  # noqa: BLE001
        await message.answer(f"❌ Не удалось сделать копию: {exc}")


@router.message(Command("push_all"))
async def cmd_push_all(message: Message, cfg: Config, db: Database, bot: Bot) -> None:
    """Разовая рассылка всем (то же, что делает цикл каждые N часов)."""
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return

    from ..services.push import send_wave

    await message.answer("📤 Рассылаю напоминания…")
    sent = await send_wave(bot, db, cfg)
    await message.answer(f"✅ Доставлено: <b>{sent}</b>")


@router.message(Command("refresh_menu"))
async def cmd_refresh_menu(message: Message, cfg: Config, db: Database, bot: Bot) -> None:
    """Рассылает всем новую нижнюю клавиатуру (иначе Telegram держит старую)."""
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return

    from ..services.menu import refresh_menus

    await message.answer("🔄 Обновляю клавиатуру у всех…")
    sent = await refresh_menus(bot, db, cfg)
    await message.answer(
        f"✅ Клавиатура обновлена: <b>{sent}</b>\n"
        "Если у тебя кнопка ещё не видна — нажми /start."
    )


@router.message(Command("version"))
async def cmd_version(message: Message, cfg: Config) -> None:
    """Проверка, что задеплоилась свежая версия."""
    if not _admin_only(message, cfg):
        return

    from ..version import BUILD, FEATURES

    await message.answer(
        f"🏷 Сборка: <b>{BUILD}</b>\n"
        f"В ней: {FEATURES}\n\n"
        "Если тут старое — Railway ещё не пересобрал бота."
    )


@router.message(Command("admin"))
async def cmd_admin(message: Message, cfg: Config, db: Database) -> None:
    if not _admin_only(message, cfg):
        await message.answer(texts.ADMIN_ONLY)
        return
    assert message.from_user is not None
    user = await db.get_user(message.from_user.id)
    await message.answer(
        "Админ-команды:\n"
        "/settings — ⚙️ лимиты и цены (меняются сразу)\n"
        "/funnel — 📊 воронка пользователей за 30 дней и всё время\n"
        "/profiles_pending — 👤 очередь модерации профилей\n"
        "/paysupport — поддержка пользователей по платежам\n"
        "/stats — статистика\n"
        "/pending — сколько на модерации\n"
        "/give <user_id> <views> — начислить просмотры\n"
        "/ban <user_id> — заблокировать\n"
        "/unban <user_id> — разблокировать\n"
        "/refresh_menu — обновить нижнюю клавиатуру у всех\n"
        "/version — какая сборка задеплоена",
        reply_markup=menu_for(user, cfg) if user else None,
    )
