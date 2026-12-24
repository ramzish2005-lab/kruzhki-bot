"""SQLite-хранилище: пользователи, кружки, просмотры, лайки, платежи.

Модель квот простая и защищена от сброса на клиенте:
  * при первом входе начисляется FREE_VIEWS;
  * после подписки на спонсоров один раз начисляется BONUS_VIEWS;
  * оплата начисляет пакет;
  * каждый показ кружка списывает 1 просмотр.
Всё считается только на сервере.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id          INTEGER PRIMARY KEY,
    username         TEXT,
    first_name       TEXT,
    created_at       TEXT NOT NULL,
    last_seen_at     TEXT NOT NULL,
    balance          INTEGER NOT NULL DEFAULT 0,
    free_granted     INTEGER NOT NULL DEFAULT 0,
    bonus_granted    INTEGER NOT NULL DEFAULT 0,
    main_sub_ok      INTEGER NOT NULL DEFAULT 0,
    main_sub_checked TEXT,
    last_free_grant_at TEXT,
    total_views      INTEGER NOT NULL DEFAULT 0,
    submitted        INTEGER NOT NULL DEFAULT 0,
    approved         INTEGER NOT NULL DEFAULT 0,
    blocked          INTEGER NOT NULL DEFAULT 0,
    ref_code         TEXT,
    referred_by      INTEGER,
    referrals        INTEGER NOT NULL DEFAULT 0,
    submit_category TEXT NOT NULL DEFAULT 'other'
);

CREATE TABLE IF NOT EXISTS videos (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    public_id          TEXT NOT NULL UNIQUE,
    author_id          INTEGER NOT NULL,
    file_id            TEXT NOT NULL,
    file_unique_id     TEXT,
    category           TEXT NOT NULL DEFAULT 'other',
    duration           INTEGER NOT NULL DEFAULT 0,
    status             TEXT NOT NULL DEFAULT 'pending',
    created_at         TEXT NOT NULL,
    published_at       TEXT,
    moderated_by       INTEGER,
    reject_reason      TEXT,
    storage_message_id INTEGER
);

CREATE INDEX IF NOT EXISTS idx_videos_status ON videos(status, id);

CREATE TABLE IF NOT EXISTS seen (
    user_id       INTEGER NOT NULL,
    video_id      INTEGER NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    times         INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (user_id, video_id)
);

CREATE TABLE IF NOT EXISTS likes (
    user_id    INTEGER NOT NULL,
    video_id   INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_likes_video ON likes(video_id);

CREATE TABLE IF NOT EXISTS favorites (
    user_id INTEGER NOT NULL,
    video_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, video_id)
);

CREATE TABLE IF NOT EXISTS payments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    charge_id  TEXT NOT NULL UNIQUE,
    amount     INTEGER NOT NULL,
    currency   TEXT NOT NULL,
    views      INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS coupon_redemptions (
    code       TEXT NOT NULL,
    user_id    INTEGER NOT NULL,
    views      INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (code, user_id)
);
CREATE TRIGGER IF NOT EXISTS trg_coupon_redemption_grant
AFTER INSERT ON coupon_redemptions
BEGIN
    UPDATE users SET balance = balance + NEW.views WHERE user_id = NEW.user_id;
END;

CREATE TABLE IF NOT EXISTS purchase_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    event      TEXT NOT NULL,
    views      INTEGER NOT NULL DEFAULT 0,
    method     TEXT NOT NULL DEFAULT '',
    source     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_purchase_events_created ON purchase_events(created_at, event);

CREATE TABLE IF NOT EXISTS crypto_invoices (
    invoice_id TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL,
    purpose    TEXT NOT NULL,
    target_id  INTEGER NOT NULL DEFAULT 0,
    views      INTEGER NOT NULL DEFAULT 0,
    amount     TEXT NOT NULL,
    asset      TEXT NOT NULL,
    pay_url    TEXT NOT NULL DEFAULT '',
    status     TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    paid_at    TEXT
);

CREATE INDEX IF NOT EXISTS idx_crypto_status ON crypto_invoices(status);

CREATE TABLE IF NOT EXISTS sponsor_checks (
    user_id    INTEGER NOT NULL,
    sponsor_id INTEGER NOT NULL,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (user_id, sponsor_id)
);

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by INTEGER
);

CREATE TABLE IF NOT EXISTS referral_rewards (
    invitee_id  INTEGER PRIMARY KEY,
    referrer_id INTEGER NOT NULL,
    views       INTEGER NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS push_notifications (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL,
    text_key   TEXT NOT NULL,
    created_at TEXT NOT NULL,
    message_id INTEGER,
    active     INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS free_grants (
    user_id         INTEGER NOT NULL,
    notification_id INTEGER NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (user_id, notification_id)
);

CREATE TABLE IF NOT EXISTS profiles (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    bio         TEXT,
    price_stars INTEGER NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    is_active   INTEGER NOT NULL DEFAULT 1,
    views_total INTEGER NOT NULL DEFAULT 0,
    sales       INTEGER NOT NULL DEFAULT 0,
    approval_status TEXT NOT NULL DEFAULT 'approved'
);

CREATE TABLE IF NOT EXISTS profile_purchases (
    buyer_id   INTEGER NOT NULL,
    profile_id INTEGER NOT NULL,
    paid_stars INTEGER NOT NULL,
    author_cut INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (buyer_id, profile_id)
);

CREATE TABLE IF NOT EXISTS profile_videos (
    profile_id INTEGER NOT NULL,
    video_id   INTEGER NOT NULL,
    added_at   TEXT NOT NULL,
    PRIMARY KEY (profile_id, video_id)
);

CREATE TABLE IF NOT EXISTS coins (
    user_id    INTEGER PRIMARY KEY,
    balance    INTEGER NOT NULL DEFAULT 0,
    earned     INTEGER NOT NULL DEFAULT 0,
    spent      INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pending_deletions (
    chat_id    INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    delete_at  TEXT NOT NULL,
    PRIMARY KEY (chat_id, message_id)
);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime | None = None) -> str:
    return (moment or utcnow()).isoformat(timespec="seconds")


def new_public_id() -> str:
    return secrets.token_hex(4)


@dataclass(frozen=True)
class User:
    user_id: int
    username: str | None
    first_name: str | None
    balance: int
    free_granted: bool
    bonus_granted: bool
    main_sub_ok: bool
    total_views: int
    submitted: int
    approved: int
    blocked: bool
    ref_code: str | None = None
    referred_by: int | None = None
    referrals: int = 0

    @property
    def display_name(self) -> str:
        if self.username:
            return f"@{self.username}"
        return self.first_name or f"id{self.user_id}"


@dataclass(frozen=True)
class Video:
    id: int
    public_id: str
    author_id: int
    file_id: str
    duration: int
    status: str
    category: str = "other"


@dataclass(frozen=True)
class Profile:
    id: int
    owner_id: int
    title: str
    bio: str | None
    price_stars: int
    is_active: bool
    views_total: int
    sales: int
    approval_status: str = "approved"


@dataclass(frozen=True)
class CryptoInvoice:
    """Счёт CryptoBot (Crypto Pay API). invoice_id хранится строкой."""

    invoice_id: str
    user_id: int
    purpose: str  # "views" | "profile"
    target_id: int
    views: int
    amount: str
    asset: str
    pay_url: str
    status: str


@dataclass(frozen=True)
class Stats:
    users: int
    active_24h: int
    published: int
    pending: int
    views: int
    payments: int
    amount: int
    sponsor_subs: int


_USER_COLUMNS = (
    "user_id, username, first_name, balance, free_granted, bonus_granted, "
    "main_sub_ok, total_views, submitted, approved, blocked, "
    "ref_code, referred_by, referrals"
)


def _row_to_user(row: aiosqlite.Row) -> User:
    return User(
        user_id=row["user_id"],
        username=row["username"],
        first_name=row["first_name"],
        balance=row["balance"],
        free_granted=bool(row["free_granted"]),
        bonus_granted=bool(row["bonus_granted"]),
        main_sub_ok=bool(row["main_sub_ok"]),
        total_views=row["total_views"],
        submitted=row["submitted"],
        approved=row["approved"],
        blocked=bool(row["blocked"]),
        ref_code=row["ref_code"],
        referred_by=row["referred_by"],
        referrals=row["referrals"] or 0,
    )


class Database:
    """Тонкая обёртка над aiosqlite: один коннект на процесс бота."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        if self.path.parent and str(self.path.parent) not in ("", "."):
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL")
        await self._conn.executescript(SCHEMA)
        await self._migrate()
        await self._conn.commit()

    async def _migrate(self) -> None:
        """Досоздаёт колонки, если база старше текущей схемы."""
        async with self.conn.execute("PRAGMA table_info(users)") as cur:
            existing = {row["name"] for row in await cur.fetchall()}

        new_columns = {
            "ref_code": "TEXT",
            "referred_by": "INTEGER",
            "referrals": "INTEGER NOT NULL DEFAULT 0",
            "main_sub_checked": "TEXT",
            "last_free_grant_at": "TEXT",
            "submit_category": "TEXT NOT NULL DEFAULT 'other'",
        }
        for name, ddl in new_columns.items():
            if name not in existing:
                await self.conn.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl}")

        async with self.conn.execute("PRAGMA table_info(videos)") as cur:
            video_columns = {row["name"] for row in await cur.fetchall()}
        if "category" not in video_columns:
            await self.conn.execute(
                "ALTER TABLE videos ADD COLUMN category TEXT NOT NULL DEFAULT 'other'"
            )
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_videos_category_status ON videos(category, status)"
        )
        async with self.conn.execute("PRAGMA table_info(profiles)") as cur:
            profile_columns = {row["name"] for row in await cur.fetchall()}
        if "approval_status" not in profile_columns:
            await self.conn.execute(
                "ALTER TABLE profiles ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'approved'"
            )

        # У старых пользователей бесплатные просмотры уже выдавались при входе —
        # отсчитываем 12 часов от регистрации, чтобы не сыпать бонус сразу.
        await self.conn.execute(
            "UPDATE users SET last_free_grant_at = created_at "
            "WHERE last_free_grant_at IS NULL"
        )

        # Напоминания: id сообщения и флаг «ещё актуально».
        async with self.conn.execute("PRAGMA table_info(push_notifications)") as cur:
            push_columns = {row["name"] for row in await cur.fetchall()}
        if push_columns:
            if "message_id" not in push_columns:
                await self.conn.execute(
                    "ALTER TABLE push_notifications ADD COLUMN message_id INTEGER"
                )
            if "active" not in push_columns:
                await self.conn.execute(
                    "ALTER TABLE push_notifications "
                    "ADD COLUMN active INTEGER NOT NULL DEFAULT 1"
                )

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database.connect() не был вызван")
        return self._conn

    # ------------------------------------------------------------------ users

    async def touch_user(
        self,
        user_id: int,
        username: str | None,
        first_name: str | None,
        free_views: int,
    ) -> tuple[User, bool]:
        """Регистрирует/обновляет пользователя. Возвращает (user, is_new)."""
        now = iso()
        async with self.conn.execute(
            "SELECT 1 FROM users WHERE user_id = ?", (user_id,)
        ) as cur:
            is_new = await cur.fetchone() is None

        if is_new:
            await self.conn.execute(
                "INSERT INTO users (user_id, username, first_name, created_at, "
                "last_seen_at, balance, free_granted, last_free_grant_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, ?)",
                (user_id, username, first_name, now, now, max(0, free_views), now),
            )
        else:
            await self.conn.execute(
                "UPDATE users SET username = ?, first_name = ?, last_seen_at = ? "
                "WHERE user_id = ?",
                (username, first_name, now, user_id),
            )
        await self.conn.commit()
        user = await self.get_user(user_id)
        assert user is not None
        return user, is_new

    async def get_user(self, user_id: int) -> User | None:
        async with self.conn.execute(
            f"SELECT {_USER_COLUMNS} FROM users WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        return _row_to_user(row) if row else None

    async def set_main_sub(self, user_id: int, ok: bool) -> None:
        await self.conn.execute(
            "UPDATE users SET main_sub_ok = ?, main_sub_checked = ? WHERE user_id = ?",
            (1 if ok else 0, iso(), user_id),
        )
        await self.conn.commit()

    async def main_sub_fresh(self, user_id: int, ttl_seconds: int) -> bool | None:
        """Результат недавней проверки подписки или None, если пора перепроверить."""
        async with self.conn.execute(
            "SELECT main_sub_ok, main_sub_checked FROM users WHERE user_id = ?",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        if not row or not row["main_sub_checked"]:
            return None

        try:
            checked = datetime.fromisoformat(row["main_sub_checked"])
        except ValueError:
            return None
        if checked.tzinfo is None:
            checked = checked.replace(tzinfo=timezone.utc)

        if datetime.now(timezone.utc) - checked > timedelta(seconds=ttl_seconds):
            return None
        return bool(row["main_sub_ok"])

    async def grant_bonus_once(self, user_id: int, bonus_views: int) -> bool:
        """Начисляет бонус за спонсоров ровно один раз. True — если начислено сейчас."""
        cur = await self.conn.execute(
            "UPDATE users SET balance = balance + ?, bonus_granted = 1 "
            "WHERE user_id = ? AND bonus_granted = 0",
            (max(0, bonus_views), user_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def add_views(self, user_id: int, views: int) -> None:
        await self.conn.execute(
            "UPDATE users SET balance = balance + ? WHERE user_id = ?", (views, user_id)
        )
        await self.conn.commit()

    async def redeem_coupon(self, user_id: int, code: str, views: int) -> bool:
        """Активирует купон для пользователя один раз и атомарно начисляет просмотры."""
        cur = await self.conn.execute(
            "INSERT INTO coupon_redemptions (code, user_id, views, created_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(code, user_id) DO NOTHING",
            (code, user_id, views, iso()),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def spend_view(self, user_id: int) -> bool:
        """Списывает один просмотр атомарно. False — если баланс пуст."""
        cur = await self.conn.execute(
            "UPDATE users SET balance = balance - 1, total_views = total_views + 1 "
            "WHERE user_id = ? AND balance > 0",
            (user_id,),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def ensure_ref_code(self, user_id: int) -> str:
        """Выдаёт пользователю личный реферальный код (если ещё нет)."""
        user = await self.get_user(user_id)
        if user and user.ref_code:
            return user.ref_code

        code = new_public_id()
        # Код должен быть уникальным: повторяем при совпадении.
        for _ in range(5):
            async with self.conn.execute(
                "SELECT 1 FROM users WHERE ref_code = ?", (code,)
            ) as cur:
                taken = await cur.fetchone() is not None
            if not taken:
                break
            code = new_public_id()

        await self.conn.execute(
            "UPDATE users SET ref_code = ? WHERE user_id = ?", (code, user_id)
        )
        await self.conn.commit()
        return code

    async def find_by_ref_code(self, code: str) -> User | None:
        async with self.conn.execute(
            f"SELECT {_USER_COLUMNS} FROM users WHERE ref_code = ?", (code,)
        ) as cur:
            row = await cur.fetchone()
        return _row_to_user(row) if row else None

    async def set_referrer(self, user_id: int, referrer_id: int) -> bool:
        """Привязывает «кто пригласил». Только один раз и не сам себя."""
        if user_id == referrer_id:
            return False

        user = await self.get_user(user_id)
        if user is None or user.referred_by is not None:
            return False

        await self.conn.execute(
            "UPDATE users SET referred_by = ? WHERE user_id = ? AND referred_by IS NULL",
            (referrer_id, user_id),
        )
        await self.conn.commit()
        return True

    async def reward_referrer(self, invitee_id: int, views: int) -> tuple[int, int] | None:
        """Начисляет пригласившему просмотры за друга. Строго один раз на друга.

        Возвращает (id пригласившего, всего друзей у него) или None,
        если награда уже была выдана.
        """
        user = await self.get_user(invitee_id)
        if user is None or user.referred_by is None:
            return None

        # Антифрод: друг должен реально посмотреть хотя бы один кружок.
        # Иначе награду можно накрутить пустыми аккаунтами.
        if user.total_views < 1:
            return None

        try:
            # Уникальный индекс по invitee_id не даст наградить дважды.
            await self.conn.execute(
                "INSERT INTO referral_rewards (invitee_id, referrer_id, views, created_at) "
                "VALUES (?, ?, ?, ?)",
                (invitee_id, user.referred_by, views, iso()),
            )
        except aiosqlite.IntegrityError:
            await self.conn.rollback()
            return None

        await self.conn.execute(
            "UPDATE users SET referrals = referrals + 1, balance = balance + ? "
            "WHERE user_id = ?",
            (views, user.referred_by),
        )
        await self.conn.commit()

        referrer = await self.get_user(user.referred_by)
        return user.referred_by, (referrer.referrals if referrer else 0)

    async def set_blocked(self, user_id: int, blocked: bool) -> None:
        await self.conn.execute(
            "UPDATE users SET blocked = ? WHERE user_id = ?",
            (1 if blocked else 0, user_id),
        )
        await self.conn.commit()

    # ----------------------------------------------------------------- videos

    async def video_exists_by_unique_id(self, file_unique_id: str | None) -> bool:
        if not file_unique_id:
            return False
        async with self.conn.execute(
            "SELECT 1 FROM videos WHERE file_unique_id = ? LIMIT 1", (file_unique_id,)
        ) as cur:
            return await cur.fetchone() is not None

    async def create_video(
        self, author_id: int, file_id: str, file_unique_id: str | None, duration: int,
        category: str = "other",
    ) -> Video:
        public_id = new_public_id()
        cur = await self.conn.execute(
            "INSERT INTO videos (public_id, author_id, file_id, file_unique_id, "
            "duration, category, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
            (public_id, author_id, file_id, file_unique_id, duration, category, iso()),
        )
        await self.conn.execute(
            "UPDATE users SET submitted = submitted + 1 WHERE user_id = ?", (author_id,)
        )
        await self.conn.commit()
        video_id = int(cur.lastrowid or 0)
        return Video(
            id=video_id,
            public_id=public_id,
            author_id=author_id,
            file_id=file_id,
            duration=duration,
            status="pending",
            category=category,
        )

    async def get_video(self, video_id: int) -> Video | None:
        async with self.conn.execute(
            "SELECT id, public_id, author_id, file_id, duration, status "
            "FROM videos WHERE id = ?",
            (video_id,),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        return Video(
            id=row["id"],
            public_id=row["public_id"],
            author_id=row["author_id"],
            file_id=row["file_id"],
            duration=row["duration"],
            status=row["status"],
        )

    async def set_storage_message(self, video_id: int, message_id: int | None) -> None:
        await self.conn.execute(
            "UPDATE videos SET storage_message_id = ? WHERE id = ?", (message_id, video_id)
        )
        await self.conn.commit()

    async def publish_video(self, video_id: int, admin_id: int) -> bool:
        cur = await self.conn.execute(
            "UPDATE videos SET status = 'published', published_at = ?, moderated_by = ? "
            "WHERE id = ? AND status = 'pending'",
            (iso(), admin_id, video_id),
        )
        if cur.rowcount > 0:
            await self.conn.execute(
                "UPDATE users SET approved = approved + 1 "
                "WHERE user_id = (SELECT author_id FROM videos WHERE id = ?)",
                (video_id,),
            )
        await self.conn.commit()
        return cur.rowcount > 0

    async def reject_video(self, video_id: int, admin_id: int, reason: str | None) -> bool:
        cur = await self.conn.execute(
            "UPDATE videos SET status = 'rejected', moderated_by = ?, reject_reason = ? "
            "WHERE id = ? AND status = 'pending'",
            (admin_id, reason, video_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def count_published(self) -> int:
        async with self.conn.execute(
            "SELECT COUNT(*) AS c FROM videos WHERE status = 'published'"
        ) as cur:
            row = await cur.fetchone()
        return int(row["c"]) if row else 0

    async def count_pending(self) -> int:
        async with self.conn.execute(
            "SELECT COUNT(*) AS c FROM videos WHERE status = 'pending'"
        ) as cur:
            row = await cur.fetchone()
        return int(row["c"]) if row else 0

    async def next_video_for_user(
        self, user_id: int, include_own: bool, seen_ttl_minutes: int = 0,
        category: str | None = None, favorites_only: bool = False,
        popular: bool = False,
    ) -> Video | None:
        """Следующий непросмотренный опубликованный кружок.

        seen_ttl_minutes > 0: просмотр «истекает» через N минут — тогда кружок
        снова попадает в ленту и за него снова спишется просмотр.
        """
        own_filter = "" if include_own else "AND v.author_id != ?"
        params: list[object] = [user_id]

        seen_condition = "s.video_id IS NULL"
        if seen_ttl_minutes > 0:
            cutoff = iso(utcnow() - timedelta(minutes=seen_ttl_minutes))
            seen_condition = "(s.video_id IS NULL OR s.last_seen_at < ?)"
            params.append(cutoff)

        category_filter = ""
        if category:
            category_filter = "AND v.category = ?"
            params.append(category)
        if not include_own:
            params.append(user_id)
        favorite_join = "JOIN favorites f ON f.video_id = v.id AND f.user_id = ?" if favorites_only else ""
        if favorites_only:
            params.insert(0, user_id)
        order = "(SELECT COUNT(*) FROM likes l WHERE l.video_id = v.id) DESC, v.id DESC" if popular else "RANDOM()"

        sql = (
            "SELECT v.id, v.public_id, v.author_id, v.file_id, v.duration, v.status, v.category "
            "FROM videos v " + favorite_join + " "
            "LEFT JOIN seen s ON s.video_id = v.id AND s.user_id = ? "
            f"WHERE v.status = 'published' AND {seen_condition} {category_filter} "
            f"{own_filter} "
            f"ORDER BY {order} LIMIT 1"
        )
        async with self.conn.execute(sql, tuple(params)) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        return Video(
            id=row["id"],
            public_id=row["public_id"],
            author_id=row["author_id"],
            file_id=row["file_id"],
            duration=row["duration"],
            status=row["status"],
            category=row["category"],
        )

    async def favorite_videos(self, user_id: int, limit: int = 20) -> list[Video]:
        async with self.conn.execute(
            "SELECT v.id, v.public_id, v.author_id, v.file_id, v.duration, v.status, v.category "
            "FROM favorites f JOIN videos v ON v.id = f.video_id "
            "WHERE f.user_id = ? AND v.status = 'published' "
            "ORDER BY f.created_at DESC LIMIT ?", (user_id, limit)
        ) as cur:
            rows = await cur.fetchall()
        return [Video(row["id"], row["public_id"], row["author_id"], row["file_id"],
                      row["duration"], row["status"], row["category"]) for row in rows]

    async def get_published_video(self, video_id: int) -> Video | None:
        async with self.conn.execute(
            "SELECT id, public_id, author_id, file_id, duration, status, category "
            "FROM videos WHERE id = ? AND status = 'published'", (video_id,)
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        return Video(row["id"], row["public_id"], row["author_id"], row["file_id"],
                     row["duration"], row["status"], row["category"])

    async def submission_count_since(self, user_id: int, cutoff: str) -> int:
        async with self.conn.execute(
            "SELECT COUNT(*) AS c FROM videos WHERE author_id = ? AND created_at >= ?",
            (user_id, cutoff),
        ) as cur:
            row = await cur.fetchone()
        return int(row["c"]) if row else 0

    async def set_submit_category(self, user_id: int, category: str) -> None:
        await self.conn.execute("UPDATE users SET submit_category = ? WHERE user_id = ?", (category, user_id))
        await self.conn.commit()

    async def submit_category(self, user_id: int) -> str:
        async with self.conn.execute("SELECT submit_category FROM users WHERE user_id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
        return str(row["submit_category"] or "other") if row else "other"

    async def profile_analytics(self, profile_id: int) -> tuple[int, int, int]:
        async with self.conn.execute(
            "SELECT COALESCE(SUM(s.times), 0) AS shows, "
            "COUNT(DISTINCT s.user_id) AS viewers, "
            "(SELECT COUNT(*) FROM profile_purchases p WHERE p.profile_id = ?) AS sales "
            "FROM profile_videos pv LEFT JOIN seen s ON s.video_id = pv.video_id "
            "WHERE pv.profile_id = ?", (profile_id, profile_id)
        ) as cur:
            row = await cur.fetchone()
        return (int(row["shows"]), int(row["viewers"]), int(row["sales"])) if row else (0, 0, 0)

    async def funnel(self, cutoff: str | None = None) -> dict[str, int]:
        where_users = "WHERE created_at >= ?" if cutoff else ""
        seen_filter = "WHERE first_seen_at >= ?" if cutoff else ""
        referral_filter = "WHERE created_at >= ?" if cutoff else ""
        payment_filter = "WHERE created_at >= ?" if cutoff else ""
        async with self.conn.execute(
            "SELECT "
            f"(SELECT COUNT(*) FROM users {where_users}) AS registered, "
            f"(SELECT COUNT(DISTINCT user_id) FROM seen {seen_filter}) AS viewed, "
            f"(SELECT COUNT(*) FROM referral_rewards {referral_filter}) AS invited, "
            "(SELECT COUNT(DISTINCT buyer_id) FROM ("
            f"SELECT user_id AS buyer_id FROM payments {payment_filter} UNION "
            f"SELECT buyer_id FROM profile_purchases {payment_filter})) AS buyers",
            ((cutoff, cutoff, cutoff, cutoff, cutoff) if cutoff else ()),
        ) as cur:
            row = await cur.fetchone()
        assert row is not None
        return {key: int(row[key]) for key in ("registered", "viewed", "invited", "buyers")}

    async def is_favorite(self, user_id: int, video_id: int) -> bool:
        async with self.conn.execute(
            "SELECT 1 FROM favorites WHERE user_id = ? AND video_id = ?",
            (user_id, video_id),
        ) as cur:
            return await cur.fetchone() is not None

    async def toggle_favorite(self, user_id: int, video_id: int) -> bool:
        if await self.is_favorite(user_id, video_id):
            await self.conn.execute(
                "DELETE FROM favorites WHERE user_id = ? AND video_id = ?", (user_id, video_id)
            )
            await self.conn.commit()
            return False
        await self.conn.execute(
            "INSERT OR IGNORE INTO favorites (user_id, video_id, created_at) VALUES (?, ?, ?)",
            (user_id, video_id, iso()),
        )
        await self.conn.commit()
        return True

    async def mark_seen(self, user_id: int, video_id: int) -> None:
        now = iso()
        await self.conn.execute(
            "INSERT INTO seen (user_id, video_id, first_seen_at, last_seen_at, times) "
            "VALUES (?, ?, ?, ?, 1) "
            "ON CONFLICT(user_id, video_id) DO UPDATE SET "
            "last_seen_at = excluded.last_seen_at, times = seen.times + 1",
            (user_id, video_id, now, now),
        )
        await self.conn.commit()

    async def toggle_like(self, user_id: int, video_id: int) -> bool:
        """Ставит/снимает лайк. True — лайк теперь стоит."""
        async with self.conn.execute(
            "SELECT 1 FROM likes WHERE user_id = ? AND video_id = ?", (user_id, video_id)
        ) as cur:
            exists = await cur.fetchone() is not None
        if exists:
            await self.conn.execute(
                "DELETE FROM likes WHERE user_id = ? AND video_id = ?", (user_id, video_id)
            )
            await self.conn.commit()
            return False
        await self.conn.execute(
            "INSERT INTO likes (user_id, video_id, created_at) VALUES (?, ?, ?)",
            (user_id, video_id, iso()),
        )
        await self.conn.commit()
        return True

    # --------------------------------------------------------------- payments

    async def register_payment(
        self, user_id: int, charge_id: str, amount: int, currency: str, views: int
    ) -> bool:
        """Идемпотентно фиксирует платёж и начисляет просмотры."""
        try:
            await self.conn.execute(
                "INSERT INTO payments (user_id, charge_id, amount, currency, views, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (user_id, charge_id, amount, currency, views, iso()),
            )
        except aiosqlite.IntegrityError:
            await self.conn.rollback()
            return False
        await self.conn.execute(
            "UPDATE users SET balance = balance + ? WHERE user_id = ?", (views, user_id)
        )
        await self.conn.commit()
        return True

    async def track_purchase_event(
        self, user_id: int, event: str, views: int = 0,
        method: str = "", source: str = "",
    ) -> None:
        await self.conn.execute(
            "INSERT INTO purchase_events (user_id, event, views, method, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, event, views, method, source, iso()),
        )
        await self.conn.commit()

    async def purchase_funnel(self, cutoff: str | None = None) -> dict[str, tuple[int, int]]:
        sql = (
            "SELECT event, COUNT(*) AS events, COUNT(DISTINCT user_id) AS users "
            "FROM purchase_events "
        )
        params: tuple[object, ...] = ()
        if cutoff:
            sql += "WHERE created_at >= ? "
            params = (cutoff,)
        sql += "GROUP BY event"
        async with self.conn.execute(sql, params) as cur:
            rows = await cur.fetchall()
        return {str(row["event"]): (int(row["events"]), int(row["users"])) for row in rows}

    # ----------------------------------------------------------------- crypto

    async def create_crypto_invoice(
        self,
        invoice_id: str,
        user_id: int,
        purpose: str,
        target_id: int,
        views: int,
        amount: str,
        asset: str,
        pay_url: str,
    ) -> None:
        await self.conn.execute(
            "INSERT OR REPLACE INTO crypto_invoices (invoice_id, user_id, purpose, "
            "target_id, views, amount, asset, pay_url, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'active', ?)",
            (invoice_id, user_id, purpose, target_id, views, amount, asset, pay_url, iso()),
        )
        await self.conn.commit()

    @staticmethod
    def _row_to_crypto(row: aiosqlite.Row) -> CryptoInvoice:
        return CryptoInvoice(
            invoice_id=str(row["invoice_id"]),
            user_id=int(row["user_id"]),
            purpose=row["purpose"],
            target_id=int(row["target_id"]),
            views=int(row["views"]),
            amount=str(row["amount"]),
            asset=row["asset"],
            pay_url=row["pay_url"] or "",
            status=row["status"],
        )

    async def get_crypto_invoice(self, invoice_id: str) -> CryptoInvoice | None:
        async with self.conn.execute(
            "SELECT * FROM crypto_invoices WHERE invoice_id = ?", (str(invoice_id),)
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_crypto(row) if row else None

    async def active_crypto_invoice(
        self, user_id: int, purpose: str, target_id: int
    ) -> CryptoInvoice | None:
        """Неоплаченный счёт пользователя под ту же покупку (чтобы не плодить счета)."""
        async with self.conn.execute(
            "SELECT * FROM crypto_invoices WHERE user_id = ? AND purpose = ? "
            "AND target_id = ? AND status = 'active' ORDER BY created_at DESC LIMIT 1",
            (user_id, purpose, target_id),
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_crypto(row) if row else None

    async def active_crypto_invoices(self, limit: int = 50) -> list[CryptoInvoice]:
        async with self.conn.execute(
            "SELECT * FROM crypto_invoices WHERE status = 'active' "
            "ORDER BY created_at LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [self._row_to_crypto(row) for row in rows]

    async def finish_crypto_invoice(self, invoice_id: str, status: str) -> bool:
        """Переводит счёт в paid/expired. False — если он уже был обработан."""
        cur = await self.conn.execute(
            "UPDATE crypto_invoices SET status = ?, paid_at = ? "
            "WHERE invoice_id = ? AND status = 'active'",
            (status, iso() if status == "paid" else None, str(invoice_id)),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def mark_sponsor_checked(self, user_id: int, sponsor_id: int) -> None:
        await self.conn.execute(
            "INSERT INTO sponsor_checks (user_id, sponsor_id, checked_at) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, sponsor_id) DO UPDATE SET checked_at = excluded.checked_at",
            (user_id, sponsor_id, iso()),
        )
        await self.conn.commit()

    # --------------------------------------------------------------- settings

    async def get_setting(self, key: str) -> str | None:
        async with self.conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ) as cur:
            row = await cur.fetchone()
        return row["value"] if row else None

    async def get_settings(self) -> dict[str, str]:
        async with self.conn.execute("SELECT key, value FROM settings") as cur:
            rows = await cur.fetchall()
        return {row["key"]: row["value"] for row in rows}

    async def set_setting(self, key: str, value: str, admin_id: int | None = None) -> None:
        await self.conn.execute(
            "INSERT INTO settings (key, value, updated_at, updated_by) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at, updated_by = excluded.updated_by",
            (key, value, iso(), admin_id),
        )
        await self.conn.commit()

    async def delete_setting(self, key: str) -> None:
        await self.conn.execute("DELETE FROM settings WHERE key = ?", (key,))
        await self.conn.commit()

    # ------------------------------------------------------------------ push

    async def push_recipients(self, limit: int = 500) -> list[User]:
        """Кому можно писать: не заблокированные, кто заходил в бота."""
        async with self.conn.execute(
            f"SELECT {_USER_COLUMNS} FROM users "
            "WHERE blocked = 0 ORDER BY last_seen_at DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [_row_to_user(row) for row in rows]

    async def all_user_ids(self, limit: int = 2000) -> list[int]:
        """Все id пользователей бота (для служебных рассылок админа)."""
        async with self.conn.execute(
            "SELECT user_id FROM users ORDER BY last_seen_at DESC LIMIT ?", (limit,)
        ) as cur:
            rows = await cur.fetchall()
        return [int(row["user_id"]) for row in rows]

    async def refill_free_views(self, views: int, hours: int, limit: int = 500) -> list[int]:
        """Начисляет бесплатные просмотры тем, кому пора (раз в N часов).

        Возвращает id пользователей, которым начислили сейчас.
        Атомарный UPDATE-гард не даёт начислить дважды, даже если два цикла
        проверят одного пользователя одновременно.
        """
        if views <= 0:
            return []

        cutoff = iso(utcnow() - timedelta(hours=max(1, hours)))
        async with self.conn.execute(
            "SELECT user_id FROM users WHERE blocked = 0 "
            "AND (last_free_grant_at IS NULL OR last_free_grant_at <= ?) "
            "ORDER BY last_free_grant_at LIMIT ?",
            (cutoff, limit),
        ) as cur:
            rows = await cur.fetchall()

        granted: list[int] = []
        now = iso()
        for row in rows:
            user_id = int(row["user_id"])
            cur = await self.conn.execute(
                "UPDATE users SET balance = balance + ?, last_free_grant_at = ? "
                "WHERE user_id = ? "
                "AND (last_free_grant_at IS NULL OR last_free_grant_at <= ?)",
                (views, now, user_id, cutoff),
            )
            if cur.rowcount > 0:
                granted.append(user_id)

        if granted:
            await self.conn.commit()
        return granted

    async def unseen_count(self, user_id: int, include_own: bool = False) -> int:
        """Сколько опубликованных кружков пользователь ещё не видел."""
        own_filter = "" if include_own else "AND v.author_id != ?"
        params: list[object] = [user_id]
        if not include_own:
            params.append(user_id)
        async with self.conn.execute(
            "SELECT COUNT(*) AS c FROM videos v "
            "LEFT JOIN seen s ON s.video_id = v.id AND s.user_id = ? "
            f"WHERE v.status = 'published' AND s.video_id IS NULL {own_filter}",
            tuple(params),
        ) as cur:
            row = await cur.fetchone()
        return int(row["c"]) if row else 0

    async def create_notification(self, user_id: int, text_key: str) -> int:
        cur = await self.conn.execute(
            "INSERT INTO push_notifications (user_id, text_key, created_at) "
            "VALUES (?, ?, ?)",
            (user_id, text_key, iso()),
        )
        await self.conn.commit()
        return int(cur.lastrowid or 0)

    async def deactivate_pushes(self, user_id: int) -> list[int]:
        """Гасит прошлые напоминания и возвращает id их сообщений для удаления."""
        async with self.conn.execute(
            "SELECT id, message_id FROM push_notifications "
            "WHERE user_id = ? AND active = 1",
            (user_id,),
        ) as cur:
            rows = await cur.fetchall()

        message_ids = [int(r["message_id"]) for r in rows if r["message_id"]]
        if rows:
            await self.conn.execute(
                "UPDATE push_notifications SET active = 0 "
                "WHERE user_id = ? AND active = 1",
                (user_id,),
            )
            await self.conn.commit()
        return message_ids

    async def set_push_message(self, notification_id: int, message_id: int) -> None:
        await self.conn.execute(
            "UPDATE push_notifications SET message_id = ? WHERE id = ?",
            (message_id, notification_id),
        )
        await self.conn.commit()

    async def push_is_active(self, notification_id: int, user_id: int) -> bool:
        async with self.conn.execute(
            "SELECT active FROM push_notifications WHERE id = ? AND user_id = ?",
            (notification_id, user_id),
        ) as cur:
            row = await cur.fetchone()
        return bool(row and row["active"])

    async def claim_notification(self, user_id: int, notification_id: int) -> bool:
        """Отмечает кнопку нажатой. False — уже использовалась."""
        try:
            await self.conn.execute(
                "INSERT INTO free_grants (user_id, notification_id, created_at) "
                "VALUES (?, ?, ?)",
                (user_id, notification_id, iso()),
            )
        except aiosqlite.IntegrityError:
            await self.conn.rollback()
            return False
        await self.conn.commit()
        return True

    async def notification_owner(self, notification_id: int) -> int | None:
        async with self.conn.execute(
            "SELECT user_id FROM push_notifications WHERE id = ?", (notification_id,)
        ) as cur:
            row = await cur.fetchone()
        return int(row["user_id"]) if row else None

    # -------------------------------------------------------------- profiles

    async def create_profile(
        self, owner_id: int, title: str, bio: str | None, price_stars: int,
        approval_status: str = "approved",
    ) -> Profile:
        now = iso()
        await self.conn.execute(
            "INSERT INTO profiles (owner_id, title, bio, price_stars, created_at, "
            "updated_at, approval_status) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(owner_id) DO UPDATE SET title = excluded.title, "
            "bio = excluded.bio, price_stars = excluded.price_stars, "
            "updated_at = excluded.updated_at, is_active = 1, "
            "approval_status = excluded.approval_status",
            (owner_id, title, bio, price_stars, now, now, approval_status),
        )
        await self.conn.commit()
        profile = await self.get_profile_by_owner(owner_id)
        assert profile is not None
        return profile

    @staticmethod
    def _row_to_profile(row: aiosqlite.Row) -> Profile:
        return Profile(
            id=row["id"],
            owner_id=row["owner_id"],
            title=row["title"],
            bio=row["bio"],
            price_stars=row["price_stars"],
            is_active=bool(row["is_active"]),
            views_total=row["views_total"],
            sales=row["sales"],
            approval_status=row["approval_status"],
        )

    async def get_profile_by_owner(self, owner_id: int) -> Profile | None:
        async with self.conn.execute(
            "SELECT * FROM profiles WHERE owner_id = ?", (owner_id,)
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_profile(row) if row else None

    async def get_profile(self, profile_id: int) -> Profile | None:
        async with self.conn.execute(
            "SELECT * FROM profiles WHERE id = ?", (profile_id,)
        ) as cur:
            row = await cur.fetchone()
        return self._row_to_profile(row) if row else None

    async def list_profiles(self, limit: int = 20) -> list[Profile]:
        async with self.conn.execute(
            "SELECT * FROM profiles WHERE is_active = 1 AND approval_status = 'approved' "
            "ORDER BY sales DESC, id DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [self._row_to_profile(row) for row in rows]

    async def set_profile_active(self, owner_id: int, active: bool) -> bool:
        cur = await self.conn.execute(
            "UPDATE profiles SET is_active = ?, updated_at = ? WHERE owner_id = ?",
            (1 if active else 0, iso(), owner_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def set_profile_approval(self, profile_id: int, status: str) -> bool:
        cur = await self.conn.execute(
            "UPDATE profiles SET approval_status = ?, updated_at = ? WHERE id = ?",
            (status, iso(), profile_id),
        )
        await self.conn.commit()
        return cur.rowcount > 0

    async def pending_profiles(self, limit: int = 20) -> list[Profile]:
        async with self.conn.execute(
            "SELECT * FROM profiles WHERE approval_status = 'pending' ORDER BY updated_at LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [self._row_to_profile(row) for row in rows]

    async def has_profile_purchase(self, buyer_id: int, profile_id: int) -> bool:
        async with self.conn.execute(
            "SELECT 1 FROM profile_purchases WHERE buyer_id = ? AND profile_id = ?",
            (buyer_id, profile_id),
        ) as cur:
            return await cur.fetchone() is not None

    async def buy_profile(
        self,
        buyer_id: int,
        profile_id: int,
        author_cut_percent: int,
        allow_inactive: bool = False,
    ) -> tuple[Profile, int] | None:
        """Фиксирует покупку и начисляет автору монеты. None — если уже куплено."""
        profile = await self.get_profile(profile_id)
        if profile is None:
            return None
        if (not profile.is_active or profile.approval_status != "approved") and not allow_inactive:
            return None
        if buyer_id == profile.owner_id:
            return None

        cut = max(0, min(100, author_cut_percent))
        author_cut = profile.price_stars * cut // 100

        try:
            await self.conn.execute(
                "INSERT INTO profile_purchases "
                "(buyer_id, profile_id, paid_stars, author_cut, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (buyer_id, profile_id, profile.price_stars, author_cut, iso()),
            )
        except aiosqlite.IntegrityError:
            await self.conn.rollback()
            return None

        await self.conn.execute(
            "UPDATE profiles SET sales = sales + 1 WHERE id = ?", (profile_id,)
        )
        await self._add_coins(profile.owner_id, author_cut)
        await self.conn.commit()
        return profile, author_cut

    async def attach_video_to_profile(self, profile_id: int, video_id: int) -> None:
        await self.conn.execute(
            "INSERT OR IGNORE INTO profile_videos (profile_id, video_id, added_at) "
            "VALUES (?, ?, ?)",
            (profile_id, video_id, iso()),
        )
        await self.conn.execute(
            "UPDATE profiles SET views_total = views_total + 1 WHERE id = ?",
            (profile_id,),
        )
        await self.conn.commit()

    async def profile_videos(self, profile_id: int, limit: int = 50) -> list[Video]:
        async with self.conn.execute(
            "SELECT v.id, v.public_id, v.author_id, v.file_id, v.duration, v.status "
            "FROM profile_videos pv JOIN videos v ON v.id = pv.video_id "
            "WHERE pv.profile_id = ? AND v.status = 'published' "
            "ORDER BY pv.added_at DESC LIMIT ?",
            (profile_id, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [
            Video(
                id=row["id"],
                public_id=row["public_id"],
                author_id=row["author_id"],
                file_id=row["file_id"],
                duration=row["duration"],
                status=row["status"],
            )
            for row in rows
        ]

    # ----------------------------------------------------------------- coins

    async def _add_coins(self, user_id: int, amount: int) -> None:
        await self.conn.execute(
            "INSERT INTO coins (user_id, balance, earned, updated_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET "
            "balance = coins.balance + excluded.balance, "
            "earned = coins.earned + excluded.earned, "
            "updated_at = excluded.updated_at",
            (user_id, amount, amount, iso()),
        )

    async def add_coins(self, user_id: int, amount: int) -> None:
        await self._add_coins(user_id, amount)
        await self.conn.commit()

    async def coin_balance(self, user_id: int) -> tuple[int, int]:
        """(баланс монет, всего заработано)"""
        async with self.conn.execute(
            "SELECT balance, earned FROM coins WHERE user_id = ?", (user_id,)
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return 0, 0
        return int(row["balance"]), int(row["earned"])

    async def count_users(self) -> int:
        async with self.conn.execute("SELECT COUNT(*) AS c FROM users") as cur:
            row = await cur.fetchone()
        return int(row["c"]) if row else 0

    # -------------------------------------------------------------- cleanup

    async def schedule_deletion(
        self, chat_id: int, message_id: int, minutes: int
    ) -> None:
        """Ставит сообщение в очередь на удаление через N минут."""
        moment = iso(utcnow() + timedelta(minutes=max(1, minutes)))
        await self.conn.execute(
            "INSERT OR REPLACE INTO pending_deletions "
            "(chat_id, message_id, delete_at) VALUES (?, ?, ?)",
            (chat_id, message_id, moment),
        )
        await self.conn.commit()

    async def due_deletions(self, limit: int = 100) -> list[tuple[int, int]]:
        """Сообщения, которые пора удалить."""
        async with self.conn.execute(
            "SELECT chat_id, message_id FROM pending_deletions "
            "WHERE delete_at <= ? ORDER BY delete_at LIMIT ?",
            (iso(), limit),
        ) as cur:
            rows = await cur.fetchall()
        return [(int(row["chat_id"]), int(row["message_id"])) for row in rows]

    async def remove_deletion(self, chat_id: int, message_id: int) -> None:
        await self.conn.execute(
            "DELETE FROM pending_deletions WHERE chat_id = ? AND message_id = ?",
            (chat_id, message_id),
        )
        await self.conn.commit()

    async def checkpoint(self) -> None:
        """Сбрасывает WAL в основной файл — нужно перед копированием базы."""
        await self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        await self.conn.commit()

    # ------------------------------------------------------------------ stats

    async def stats(self) -> Stats:
        day_ago = iso(utcnow() - timedelta(days=1))
        async with self.conn.execute(
            "SELECT "
            "(SELECT COUNT(*) FROM users) AS users, "
            "(SELECT COUNT(*) FROM users WHERE last_seen_at >= ?) AS active, "
            "(SELECT COUNT(*) FROM videos WHERE status = 'published') AS published, "
            "(SELECT COUNT(*) FROM videos WHERE status = 'pending') AS pending, "
            "(SELECT COALESCE(SUM(total_views), 0) FROM users) AS views, "
            "(SELECT COUNT(*) FROM payments) AS payments, "
            "(SELECT COALESCE(SUM(amount), 0) FROM payments) AS amount, "
            "(SELECT COUNT(DISTINCT user_id) FROM sponsor_checks) AS sponsor_subs",
            (day_ago,),
        ) as cur:
            row = await cur.fetchone()
        assert row is not None
        return Stats(
            users=int(row["users"]),
            active_24h=int(row["active"]),
            published=int(row["published"]),
            pending=int(row["pending"]),
            views=int(row["views"]),
            payments=int(row["payments"]),
            amount=int(row["amount"]),
            sponsor_subs=int(row["sponsor_subs"]),
        )
