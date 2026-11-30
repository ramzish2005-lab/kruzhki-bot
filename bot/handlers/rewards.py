"""Экран награды: пригласи N друзей — напиши админу за призом."""

from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message

from .. import texts
from ..config import Config
from ..db import Database, User
from ..keyboards import MenuCB, reward_kb
from .common import ensure_user
from .referrals import make_link

router = Router(name="rewards")
log = logging.getLogger(__name__)

REWARD_BUTTONS = {"🏆 Получить награду"}


def progress_bar(done: int, goal: int, width: int = 10) -> str:
    """Полоска прогресса: ▰▰▰▱▱▱▱▱▱▱"""
    if goal <= 0:
        return ""
    filled = min(width, round(done / goal * width))
    return "▰" * filled + "▱" * (width - filled)


def reward_payload(user: User, cfg: Config, link: str) -> tuple[str, bool]:
    goal = max(1, cfg.referral_goal)
    done = min(user.referrals, goal)
    left = max(0, goal - user.referrals)
    ready = user.referrals >= goal

    if ready:
        text = texts.REWARD_READY.format(
            count=user.referrals, goal=goal, admin=cfg.admin_contact
        )
        return text, True

    text = texts.REWARD_IN_PROGRESS.format(
        goal=goal,
        count=user.referrals,
        left=left,
        bar=progress_bar(user.referrals, goal),
        link=link,
    )
    return text, done >= goal


async def show_reward(
    bot: Bot, db: Database, cfg: Config, user_id: int, from_user
) -> tuple[str, object, bool]:
    user = await ensure_user(from_user, db, cfg)
    link = await make_link(bot, db, cfg, user_id)
    text, ready = reward_payload(user, cfg, link)
    markup = reward_kb(cfg.admin_contact, ready=ready, link=link)
    return text, markup, ready


@router.message(F.text.in_(REWARD_BUTTONS))
async def cmd_reward(message: Message, bot: Bot, db: Database, cfg: Config) -> None:
    assert message.from_user is not None
    text, markup, _ready = await show_reward(
        bot, db, cfg, message.from_user.id, message.from_user
    )
    await message.answer(text, reply_markup=markup, disable_web_page_preview=True)


@router.callback_query(MenuCB.filter(F.action == "reward"))
async def cb_reward(call: CallbackQuery, bot: Bot, db: Database, cfg: Config) -> None:
    text, markup, _ready = await show_reward(
        bot, db, cfg, call.from_user.id, call.from_user
    )
    await call.answer()
    if call.message:
        await call.message.answer(text, reply_markup=markup, disable_web_page_preview=True)