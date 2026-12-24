"""Общий тестовый диспетчер: собирается один раз на процесс.

Роутеры в проекте — модульные синглтоны, поэтому подключить их к двум
разным Dispatcher нельзя. Здесь единая точка сборки для всех тестов.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from aiogram import Dispatcher

from bot.config import Config
from bot.db import Database
from bot.handlers import (
    admin,
    authors,
    coupons,
    crypto,
    feed,
    ingest,
    moderation,
    payments,
    push,
    referrals,
    rewards,
    settings as settings_handler,
    shop,
    sponsors,
    start,
    submit,
)
from run import DepsMiddleware

ROUTERS = (
    admin.router,
    settings_handler.router,
    referrals.router,
    rewards.router,
    coupons.router,
    authors.router,
    push.router,
    moderation.router,
    payments.router,
    crypto.router,
    shop.router,
    sponsors.router,
    ingest.router,
    submit.router,
    feed.router,
    start.router,
)

_tmp: tempfile.TemporaryDirectory | None = None
_dispatcher: Dispatcher | None = None
_middleware: DepsMiddleware | None = None


def get_dispatcher(config_factory) -> tuple[Dispatcher, DepsMiddleware]:
    """Возвращает (dispatcher, middleware). Собирает один раз за процесс."""
    global _tmp, _dispatcher, _middleware

    if _dispatcher is not None and _middleware is not None:
        return _dispatcher, _middleware

    _tmp = tempfile.TemporaryDirectory()
    placeholder = Path(_tmp.name) / "placeholder.db"
    _middleware = DepsMiddleware(config_factory(placeholder), Database(placeholder))

    dp = Dispatcher()
    dp.update.middleware(_middleware)
    for router in ROUTERS:
        dp.include_router(router)

    _dispatcher = dp
    return dp, _middleware


def bind(cfg: Config, db: Database) -> None:
    """Переключает зависимости диспетчера на конкретный тест."""
    assert _middleware is not None, "сначала вызови get_dispatcher()"
    _middleware.cfg = cfg
    _middleware.db = db
