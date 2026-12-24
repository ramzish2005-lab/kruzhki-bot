"""Тесты магазина: пакеты, скидки, цены в $ / ⭐ и оплата."""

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
from bot.keyboards import MenuCB, ShopCB  # noqa: E402
from bot.services import crypto  # noqa: E402
from bot.shop import PACKS, find_pack  # noqa: E402
from tests.test_access import make_config  # noqa: E402

BUYER = 3001


class TestShopPrices(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = make_config(shop_usd_rate=90.0, shop_stars_per_usd=75.0)

    def test_pack_list_matches_price_list(self):
        self.assertEqual(
            [(pack.views, pack.price_rub) for pack in PACKS],
            [(10, 15), (50, 75), (200, 225), (500, 490), (1000, 825)],
        )

    def test_discounts_match_price_list(self):
        self.assertEqual(
            [pack.discount for pack in PACKS], [0, 0, 25, 35, 45]
        )

    def test_prices_in_dollars(self):
        labels = [pack.usd_label(self.cfg) for pack in PACKS]
        self.assertEqual(labels, ["$0.17", "$0.83", "$2.50", "$5.44", "$9.17"])

    def test_prices_in_stars(self):
        stars = [pack.stars(self.cfg) for pack in PACKS]
        self.assertEqual(stars, [13, 63, 188, 408, 688])

    def test_price_list_lines(self):
        line = PACKS[2].line(self.cfg)
        self.assertEqual(line, "• 200 просмотров — 188 ⭐ ($2.50) (-25%)")
        self.assertIn("13 ⭐", PACKS[0].button(self.cfg))

    def test_usd_rate_is_used(self):
        cfg = make_config(shop_usd_rate=180.0)
        self.assertEqual(PACKS[0].usd_label(cfg), "$0.08")

    def test_find_pack(self):
        self.assertEqual(find_pack(500).price_rub, 490)
        self.assertIsNone(find_pack(7))


class TestShopHandlers(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        from tests.harness import get_dispatcher
        from tests.test_feed_order import make_config as harness_config

        cls.dp, cls.middleware = get_dispatcher(harness_config)

    async def asyncSetUp(self) -> None:
        from tests.harness import bind
        from tests.test_flow import FakeSession

        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "shop.db")
        await self.db.connect()
        self.cfg = make_config(crypto_token="")
        bind(self.cfg, self.db)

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
            text="магазин",
        ).as_(self.bot)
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
            for _chat, method in self.session.sent
            if type(method).__name__ == "SendMessage"
        ]

    def invoices(self) -> list[object]:
        return [
            method
            for _chat, method in self.session.sent
            if type(method).__name__ == "SendInvoice"
        ]

    async def test_menu_button_shows_shop(self):
        await self.press(MenuCB(action="shop").pack())
        text = "\n".join(self.sent_texts())
        self.assertIn("Магазин", text)
        self.assertIn("$0.17", text)
        self.assertIn("$9.17", text)
        self.assertIn("(-45%)", text)

    async def test_pack_without_crypto_sends_stars_invoice(self):
        await self.press(ShopCB(views=200).pack())
        invoices = self.invoices()
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0].currency, "XTR")
        self.assertEqual(invoices[0].prices[0].amount, 188)

    async def test_pack_with_crypto_offers_choice(self):
        self.cfg.crypto_token = "12345:AAH"
        await self.press(ShopCB(views=500).pack())
        self.assertEqual(self.invoices(), [])
        text = "\n".join(self.sent_texts())
        self.assertIn("500 просмотров", text)
        self.assertIn("408 ⭐", text)
        self.assertIn("5.44 USDT", text)

    async def test_stars_method_sends_invoice_with_crypto_enabled(self):
        self.cfg.crypto_token = "12345:AAH"
        await self.press(ShopCB(views=10, method="stars").pack())
        invoices = self.invoices()
        self.assertEqual(len(invoices), 1)
        self.assertEqual(invoices[0].prices[0].amount, 13)


if __name__ == "__main__":
    unittest.main()
