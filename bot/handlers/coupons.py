"""Погашение купонов на бесплатные просмотры."""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from .. import texts
from ..config import Config
from ..db import Database
from .common import ensure_user

router = Router(name="coupons")

COUPONS = {"KRUZHOK10": 10}


@router.message(Command("coupon"))
async def cmd_coupon(
    message: Message, command: CommandObject, db: Database, cfg: Config
) -> None:
    if message.from_user is None:
        return

    user = await ensure_user(message.from_user, db, cfg)
    if user.blocked:
        await message.answer(texts.ERROR)
        return

    code = (command.args or "").strip().upper()
    if not code:
        await message.answer("Введи купон командой: /coupon KRUZHOK10")
        return

    views = COUPONS.get(code)
    if views is None:
        await message.answer("Такого купона нет. Проверь код и попробуй ещё раз.")
        return

    if not await db.redeem_coupon(user.user_id, code, views):
        await message.answer("Ты уже активировал этот купон.")
        return

    updated = await db.get_user(user.user_id)
    balance = updated.balance if updated else views
    await message.answer(
        f"🎁 Купон принят! Начислено <b>+{views}</b> бесплатных просмотров.\n"
        f"Баланс: <b>{balance}</b> просмотров."
    )
