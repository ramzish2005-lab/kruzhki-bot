"""Тесты оплаты криптой через @CryptoBot (Crypto Pay API).

Сеть не используется: клиент CryptoBot подменяется фейком.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aiogram import Bot  # noqa: E402
from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser  # noqa: E402

from bot.db import Database  # noqa: E402
from bot.keyboards import CryptoCB, PayCB  # noqa: E402
from bot.services import crypto  # noqa: E402
from tests.test_access import make_config  # noqa: E402

AUTHOR = 2001
BUYER = 2002


class FakeBot:
    """Ловит исходящие сообщения вместо Telegram."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **kwargs) -> None:
        self.sent.append((chat_id, text))


class FakeClient:
    """Подмена CryptoPay: отдаёт заранее заданные счета."""

    def __init__(self, items: list[dict] | None = None, fail: bool = False) -> None:
        self.items = items or []
        self.fail = fail
        self.created: list[dict] = []

    async def create_invoice(self, **kwargs) -> dict:
        if self.fail:
            raise crypto.CryptoError("сеть недоступна")
        self.created.append(kwargs)
        return {
            "invoice_id": 555,
            "asset": kwargs["asset"],
            "amount": kwargs["amount"],
            "bot_invoice_url": "https://t.me/CryptoBot?start=IV123",
        }

    async def get_invoices(self, invoice_ids: list[str]) -> list[dict]:
        if self.fail:
            raise crypto.CryptoError("сеть недоступна")
        return [item for item in self.items if str(item["invoice_id"]) in invoice_ids]

    async def get_me(self) -> dict:
        if self.fail:
            raise crypto.CryptoError("createInvoice: 401 Unauthorized")
        return {"name": "TestApp", "bot_username": "test_crypto_bot"}

    async def get_balance(self) -> list[dict]:
        if self.fail:
            raise crypto.CryptoError("сеть недоступна")
        return [{"currency_code": "USDT", "available": "5.0"}]


class TestCryptoPrices(unittest.TestCase):
    def test_format_amount_strips_zeroes(self):
        self.assertEqual(crypto.format_amount("0.30"), "0.3")
        self.assertEqual(crypto.format_amount(1.0), "1")

    def test_amount_label(self):
        cfg = make_config(crypto_asset="USDT", crypto_price=0.3)
        self.assertEqual(crypto.amount_label(cfg), "0.3 USDT")

    def test_profile_price_uses_star_rate(self):
        cfg = make_config(crypto_star_rate=0.012)
        self.assertEqual(crypto.profile_price(cfg, 50), "0.6")

    def test_profile_price_never_below_minimum(self):
        cfg = make_config(crypto_star_rate=0.0001)
        self.assertEqual(crypto.profile_price(cfg, 5), "0.1")

    def test_crypto_disabled_without_token(self):
        self.assertFalse(make_config(crypto_token="").crypto_enabled)
        self.assertTrue(make_config(crypto_token="tok").crypto_enabled)

    def test_client_rebuilt_when_token_changes(self):
        crypto.set_client(None)
        cfg = make_config(crypto_token="111:old", crypto_testnet=False)
        first = crypto.get_client(cfg)
        self.assertIs(crypto.get_client(cfg), first)  # тот же токен — тот же клиент

        cfg.crypto_token = "222:new"
        second = crypto.get_client(cfg)
        self.assertIsNot(second, first)
        self.assertEqual(second.token, "222:new")

        cfg.crypto_testnet = True
        self.assertEqual(crypto.get_client(cfg).base_url, crypto.API_TESTNET)
        crypto.set_client(None)


class TestCryptoDiagnose(unittest.IsolatedAsyncioTestCase):
    """Команда /crypto: отчёт админу, что именно не так."""

    async def test_without_token(self):
        text = await crypto.diagnose(make_config(crypto_token=""))
        self.assertIn("не задан", text)
        self.assertIn("крипта выключена", text)

    async def test_bad_token_shows_reason_and_hints(self):
        cfg = make_config(crypto_token="123:bad")
        text = await crypto.diagnose(cfg, FakeClient(fail=True))
        self.assertIn("401 Unauthorized", text)
        self.assertIn("mainnet", text)
        self.assertIn("testnet", text)

    async def test_good_token_shows_app_and_balance(self):
        cfg = make_config(crypto_token="12345:AAHsecret", crypto_price=20)
        text = await crypto.diagnose(cfg, FakeClient())
        self.assertIn("TestApp", text)
        self.assertIn("USDT: 5.0", text)
        self.assertIn("20 USDT", text)
        self.assertIn("Токен рабочий", text)
        self.assertNotIn("AAH", text)  # токен замаскирован

    async def test_diagnose_shows_network(self):
        cfg = make_config(crypto_token="123:good", crypto_testnet=True)
        text = await crypto.diagnose(cfg, FakeClient())
        self.assertIn("testnet-pay.crypt.bot", text)


class TestCryptoInvoices(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "crypto.db")
        await self.db.connect()
        self.cfg = make_config(
            crypto_token="token", crypto_price=0.3, crypto_star_rate=0.012
        )
        self.bot = FakeBot()

    async def asyncTearDown(self) -> None:
        crypto.set_client(None)
        await self.db.close()
        self._tmp.cleanup()

    async def make_invoice(self, purpose: str = "views", **overrides):
        await self.db.touch_user(BUYER, "buyer", "Покупатель", 0)
        params = {
            "invoice_id": "777",
            "user_id": BUYER,
            "purpose": purpose,
            "target_id": 0,
            "views": 5 if purpose == "views" else 0,
            "amount": "0.3",
            "asset": "USDT",
            "pay_url": "https://t.me/CryptoBot?start=IV777",
        }
        params.update(overrides)
        await self.db.create_crypto_invoice(**params)
        invoice = await self.db.get_crypto_invoice(params["invoice_id"])
        assert invoice is not None
        return invoice

    async def test_invoice_saved_and_found_as_active(self):
        invoice = await self.make_invoice()
        active = await self.db.active_crypto_invoice(BUYER, "views", 0)
        self.assertIsNotNone(active)
        self.assertEqual(active.invoice_id, invoice.invoice_id)
        self.assertEqual(active.status, "active")

    async def test_finish_invoice_only_once(self):
        invoice = await self.make_invoice()
        self.assertTrue(await self.db.finish_crypto_invoice(invoice.invoice_id, "paid"))
        self.assertFalse(await self.db.finish_crypto_invoice(invoice.invoice_id, "paid"))

    async def test_paid_invoice_adds_views_once(self):
        invoice = await self.make_invoice()

        self.assertTrue(await crypto.settle_invoice(self.bot, self.db, self.cfg, invoice))
        self.assertFalse(await crypto.settle_invoice(self.bot, self.db, self.cfg, invoice))

        user = await self.db.get_user(BUYER)
        self.assertEqual(user.balance, 5)
        self.assertEqual(len(self.bot.sent), 1)

    async def test_paid_profile_invoice_credits_author(self):
        await self.db.touch_user(AUTHOR, "author", "Автор", 3)
        profile = await self.db.create_profile(AUTHOR, "Мой уголок", "описание", 50)
        invoice = await self.make_invoice(
            purpose="profile", target_id=profile.id, views=0, amount="0.6"
        )

        self.assertTrue(await crypto.settle_invoice(self.bot, self.db, self.cfg, invoice))

        self.assertTrue(await self.db.has_profile_purchase(BUYER, profile.id))
        balance, _earned = await self.db.coin_balance(AUTHOR)
        self.assertEqual(balance, 30)  # 60% от 50 ⭐

    async def test_paid_profile_invoice_works_when_author_hid_profile(self):
        await self.db.touch_user(AUTHOR, "author", "Автор", 3)
        profile = await self.db.create_profile(AUTHOR, "Скрытый", None, 50)
        await self.db.set_profile_active(AUTHOR, False)
        invoice = await self.make_invoice(purpose="profile", target_id=profile.id)

        self.assertTrue(await crypto.settle_invoice(self.bot, self.db, self.cfg, invoice))
        self.assertTrue(await self.db.has_profile_purchase(BUYER, profile.id))

    async def test_check_active_invoices_settles_paid(self):
        invoice = await self.make_invoice()
        crypto.set_client(
            FakeClient(
                [{"invoice_id": invoice.invoice_id, "status": "paid", "paid_amount": "0.3"}]
            )
        )

        self.assertEqual(
            await crypto.check_active_invoices(self.bot, self.db, self.cfg), 1
        )
        user = await self.db.get_user(BUYER)
        self.assertEqual(user.balance, 5)
        paid = await self.db.get_crypto_invoice(invoice.invoice_id)
        self.assertEqual(paid.status, "paid")

    async def test_check_active_invoices_expires_old(self):
        invoice = await self.make_invoice()
        crypto.set_client(
            FakeClient([{"invoice_id": invoice.invoice_id, "status": "expired"}])
        )

        self.assertEqual(
            await crypto.check_active_invoices(self.bot, self.db, self.cfg), 0
        )
        expired = await self.db.get_crypto_invoice(invoice.invoice_id)
        self.assertEqual(expired.status, "expired")

    async def test_check_active_invoices_keeps_unpaid(self):
        invoice = await self.make_invoice()
        crypto.set_client(
            FakeClient([{"invoice_id": invoice.invoice_id, "status": "active"}])
        )

        self.assertEqual(
            await crypto.check_active_invoices(self.bot, self.db, self.cfg), 0
        )
        active = await self.db.get_crypto_invoice(invoice.invoice_id)
        self.assertEqual(active.status, "active")

    async def test_check_survives_api_failure(self):
        await self.make_invoice()
        crypto.set_client(FakeClient(fail=True))
        self.assertEqual(
            await crypto.check_active_invoices(self.bot, self.db, self.cfg), 0
        )

    async def test_diagnose_without_token(self):
        text = await crypto.diagnose(make_config(crypto_token=""))
        self.assertIn("Токен не задан", text)

    async def test_diagnose_reports_app_and_balance(self):
        text = await crypto.diagnose(self.cfg, FakeClient())
        self.assertIn("TestApp", text)
        self.assertIn("USDT: 5.0", text)
        self.assertIn("mainnet", text)

    async def test_diagnose_explains_network_mismatch(self):
        text = await crypto.diagnose(self.cfg, FakeClient(fail=True))
        self.assertIn("401", text)
        self.assertIn("testnet", text)
        self.assertIn("mainnet", text)

    async def test_no_check_when_crypto_disabled(self):
        invoice = await self.make_invoice()
        crypto.set_client(
            FakeClient([{"invoice_id": invoice.invoice_id, "status": "paid"}])
        )
        cfg = make_config(crypto_token="")
        self.assertEqual(await crypto.check_active_invoices(self.bot, self.db, cfg), 0)
        self.assertEqual((await self.db.get_user(BUYER)).balance, 0)


class TestCryptoHandlers(unittest.IsolatedAsyncioTestCase):
    """Сквозные тесты через диспетчер: кнопки крипты реально отвечают."""

    @classmethod
    def setUpClass(cls) -> None:
        from tests.harness import get_dispatcher
        from tests.test_feed_order import make_config as harness_config

        cls.dp, cls.middleware = get_dispatcher(harness_config)

    async def asyncSetUp(self) -> None:
        from tests.harness import bind

        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "h.db")
        await self.db.connect()
        self.cfg = make_config(
            crypto_token="token", crypto_price=0.3, crypto_star_rate=0.012
        )
        bind(self.cfg, self.db)

        from tests.test_flow import FakeSession

        self.session = FakeSession()
        self.bot = Bot(token="123:token", session=self.session)
        self._uid = 0

    async def asyncTearDown(self) -> None:
        crypto.set_client(None)
        await self.bot.session.close()
        await self.db.close()
        self._tmp.cleanup()

    async def press(self, data: str) -> None:
        self._uid += 1
        message = Message(
            message_id=self._uid,
            date=datetime.now(timezone.utc),
            chat=Chat(id=BUYER, type="private"),
            from_user=TgUser(id=BUYER, is_bot=False, first_name="Покупатель"),
            text="счёт",
        )
        message = message.as_(self.bot)
        update = Update(
            update_id=self._uid,
            callback_query=CallbackQuery(
                id=str(self._uid),
                from_user=TgUser(id=BUYER, is_bot=False, first_name="Покупатель"),
                chat_instance="ci",
                data=data,
                message=message,
            ),
        )
        await self.dp.feed_update(self.bot, update)

    def sent_texts(self) -> list[str]:
        return [
            getattr(method, "text", "")
            for _chat_id, method in self.session.sent
            if type(method).__name__ == "SendMessage"
        ]

    async def test_buy_button_offers_crypto_choice(self):
        await self.press(PayCB(size=5).pack())
        self.assertTrue(
            any("способ оплаты" in text for text in self.sent_texts()),
            self.sent_texts(),
        )

    async def test_crypto_pay_creates_invoice_and_sends_link(self):
        client = FakeClient()
        crypto.set_client(client)

        await self.press(CryptoCB(action="pay", purpose="views").pack())

        self.assertEqual(len(client.created), 1)
        invoice = await self.db.active_crypto_invoice(BUYER, "views", 0)
        self.assertIsNotNone(invoice)
        self.assertTrue(any("Счёт" in text for text in self.sent_texts()))

    async def test_crypto_check_credits_paid_views(self):
        crypto.set_client(FakeClient())
        await self.press(CryptoCB(action="pay", purpose="views").pack())
        invoice = await self.db.active_crypto_invoice(BUYER, "views", 0)
        assert invoice is not None

        crypto.set_client(
            FakeClient(
                [{"invoice_id": invoice.invoice_id, "status": "paid", "paid_amount": "0.3"}]
            )
        )
        await self.press(CryptoCB(action="check", purpose="views").pack())

        user = await self.db.get_user(BUYER)
        # бесплатные просмотры при первом входе + купленный пакет
        self.assertEqual(user.balance, self.cfg.free_views + self.cfg.pay_pack_size)

    async def test_crypto_pay_denied_without_token(self):
        self.cfg.crypto_token = ""
        await self.press(CryptoCB(action="pay", purpose="views").pack())
        self.assertEqual(self.sent_texts(), [])

    async def test_admin_crypto_command_reports_diagnostics(self):
        self._uid += 1
        message = Message(
            message_id=self._uid,
            date=datetime.now(timezone.utc),
            chat=Chat(id=1, type="private"),
            from_user=TgUser(id=1, is_bot=False, first_name="Админ"),
            text="/crypto",
        ).as_(self.bot)
        crypto.set_client(FakeClient())
        await self.dp.feed_update(self.bot, Update(update_id=self._uid, message=message))
        self.assertTrue(
            any("Диагностика" in text for text in self.sent_texts()),
            self.sent_texts(),
        )


if __name__ == "__main__":
    unittest.main()
