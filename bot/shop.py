"""Магазин просмотров: пакеты, скидки и цены в долларах / звёздах / крипте.

Цены заданы в рублях (как в прайсе), а показываются в долларах по курсу
SHOP_USD_RATE. Звёзды считаются из долларов по SHOP_STARS_PER_USD.
Скидка считается сама от базовой цены за просмотр (пакет 10 за 15 ₽).
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import Config
from .services.crypto import format_amount

BASE_RUB_PER_VIEW = 1.5  # 15 ₽ за 10 просмотров — цена без скидки


@dataclass(frozen=True)
class ShopPack:
    views: int
    price_rub: int

    @property
    def discount(self) -> int:
        """Скидка в процентах от базовой цены за просмотр."""
        full = self.views * BASE_RUB_PER_VIEW
        if full <= 0:
            return 0
        return int(round((1 - self.price_rub / full) * 100))

    def usd(self, cfg: Config) -> float:
        return self.price_rub / cfg.shop_usd_rate

    def usd_label(self, cfg: Config) -> str:
        return f"${self.usd(cfg):.2f}"

    def stars(self, cfg: Config) -> int:
        value = self.usd(cfg) * cfg.shop_stars_per_usd
        return max(1, int(value + 0.5))

    def crypto_label(self, cfg: Config) -> str:
        return f"{format_amount(self.usd(cfg))} {cfg.crypto_asset}"

    def discount_label(self) -> str:
        return f"(-{self.discount}%)"

    def line(self, cfg: Config) -> str:
        return (
            f"• {self.views} просмотров — {self.pay_label(cfg)} ({self.usd_label(cfg)}) "
            f"{self.discount_label()}"
        )

    def button(self, cfg: Config) -> str:
        return f"{self.views} просм. — {self.pay_label(cfg)} {self.discount_label()}"

    def pay_label(self, cfg: Config) -> str:
        if cfg.payment_mode == "provider":
            return f"{self.price_rub} ₽"
        return f"{self.stars(cfg)} ⭐"


PACKS: tuple[ShopPack, ...] = (
    ShopPack(10, 15),
    ShopPack(50, 75),
    ShopPack(200, 225),
    ShopPack(500, 490),
    ShopPack(1000, 825),
)


def find_pack(views: int) -> ShopPack | None:
    for pack in PACKS:
        if pack.views == views:
            return pack
    return None
