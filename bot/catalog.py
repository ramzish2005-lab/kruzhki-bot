"""Единый фиксированный список категорий кружков."""

CATEGORIES: tuple[tuple[str, str], ...] = (
    ("fun", "😄 Смешное"),
    ("animals", "🐾 Животные"),
    ("life", "🌿 Повседневное"),
    ("other", "🎬 Без категории"),
)

CATEGORY_LABELS = dict(CATEGORIES)
