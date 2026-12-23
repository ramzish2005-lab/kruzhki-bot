"""Проверка миграции: старая база (без профилей) должна обновиться сама."""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

import aiosqlite  # noqa: E402

from bot.db import Database  # noqa: E402

# Схема «как на сервере»: без profiles, coins, push-колонок.
OLD_SCHEMA = """
CREATE TABLE users (
    user_id INTEGER PRIMARY KEY,
    username TEXT, first_name TEXT,
    created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
    balance INTEGER NOT NULL DEFAULT 0,
    free_granted INTEGER NOT NULL DEFAULT 0,
    bonus_granted INTEGER NOT NULL DEFAULT 0,
    main_sub_ok INTEGER NOT NULL DEFAULT 0,
    total_views INTEGER NOT NULL DEFAULT 0,
    submitted INTEGER NOT NULL DEFAULT 0,
    approved INTEGER NOT NULL DEFAULT 0,
    blocked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE push_notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    text_key TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id TEXT NOT NULL UNIQUE,
    author_id INTEGER NOT NULL,
    file_id TEXT NOT NULL,
    file_unique_id TEXT,
    duration INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    published_at TEXT,
    moderated_by INTEGER,
    reject_reason TEXT,
    storage_message_id INTEGER
);
"""


async def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "old.db"

        # 1. Создаём «старую» базу и кладём данные.
        async with aiosqlite.connect(path) as conn:
            await conn.executescript(OLD_SCHEMA)
            await conn.execute(
                "INSERT INTO users (user_id, created_at, last_seen_at, balance) "
                "VALUES (1, '2026-01-01', '2026-01-01', 7)"
            )
            await conn.commit()
        print("OK: старая база создана (без profiles)")

        # 2. Открываем через новый код — миграция должна досоздать всё.
        db = Database(path)
        await db.connect()
        print("OK: миграция прошла без ошибок")

        # 3. Старые данные целы.
        user = await db.get_user(1)
        assert user is not None and user.balance == 7, "данные пользователя потерялись"
        print(f"OK: данные сохранены (баланс {user.balance})")

        # 4. Новые таблицы работают.
        profile = await db.create_profile(1, "Тест", "био", 50)
        assert profile.id > 0
        print("OK: профили работают")

        await db.add_coins(1, 30)
        balance, earned = await db.coin_balance(1)
        assert balance == 30
        print("OK: монеты работают")

        # 5. push-колонки появились.
        notif = await db.create_notification(1, "test")
        assert await db.push_is_active(notif, 1)
        print("OK: push-таблица обновлена")

        await db.close()

    print("\nMIGRATION OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
