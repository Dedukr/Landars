"""
Data plan for the 2026-11 catalogue reorganisation (``manage.py reorganize_catalog``).

Ids are production ids (snapshot 2026-11-22). Every step also checks the current name,
so a row that was renamed/reused since then is skipped with a warning instead of being
changed blindly. Edit this file (not the command) to adjust the plan before ``--apply``.

Principles:
- A category is a shelf; it says where to find the dish, nothing more. "Frozen" /
  "Fresh" is ``Product.storage``.
- Category groups (sections) are storefront navigation only. The legacy "Frozen products" group
  becomes the "Frozen" shortcut tile (``storage_filter="frozen"``); the legacy
  "Delivery by post" group is removed (``Product.ships_by_post`` replaces it).
- Dishes sold in several fillings / sizes / frozen and ready versions become one
  product family (card) — see ``api/catalog_families.py``.
"""

from __future__ import annotations

# --- Shelves (categories) -------------------------------------------------------------
#
# Hierarchy: section (CategoryGroup) -> shelf (ProductCategory) -> card -> SKU.
# A shelf is a plain navigation shelf; it never influences money (promotions read
# ``promo_group``, delivery reads ``ships_by_post``, frozen/ready is ``storage``).
# A shelf exists only when it holds at least ``MIN_CARDS_PER_SHELF`` cards.

MIN_CARDS_PER_SHELF = 4

# shelf key -> (existing category id, or None to create it; final name;
#               other names the category may carry right now)
SHELVES: dict[str, tuple[int | None, str, tuple[str, ...]]] = {
    # Split in 2026-12 (migration 0076): one shelf per kind of dumpling.
    "pelmeni": (6, "Pelmeni", ("Pelmeni & Varenyky", "Frozen Dumplings", "Pelmeni (Dumplings)")),
    "varenyky": (None, "Varenyky", ()),
    "chebureky": (None, "Chebureky", ()),
    "main": (25, "Main Dishes", ("Main and Side Dishes", "Main & Side Dishes")),
    # Split out of Main Dishes in 2026-12 (migration 0077).
    "cabbage_rolls": (None, "Cabbage Rolls", ()),
    "stuffed_peppers": (None, "Stuffed Peppers", ()),
    "sides": (None, "Sides", ()),
    "pancakes": (8, "Pancakes & Crepes", ("Frozen Stuffed Crepes", "Stuffed Crepes")),
    "soups": (4, "Soups", ()),
    "salads": (5, "Salads", ("Salads & Appetisers",)),
    "cold": (None, "Cold Starters", ()),
    "sauces": (20, "Sauces, Spreads & Pâtés", ("Souses,Spreads,Pates",)),
    "marinated": (2, "Marinated Meat for Grill", ("Marinated Meat Ready for Grill",)),
    "sausages": (12, "Sausages, Salo & Jerky", ("Sausage and Pork Fat", "Sausages")),
    "bakery": (10, "Bakery", ()),
    "desserts": (21, "Desserts", ()),
}

# Every category that exists today -> the shelf its products belong on unless a card or
# ``SOLO_SHELVES`` says otherwise. Ids that are not a shelf's own id are DELETED, and
# old shop links to them (``?categories=<id>``) are redirected to that shelf.
CATEGORY_TO_SHELF: dict[int, str] = {
    6: "pelmeni", 7: "pelmeni", 17: "pelmeni",
    25: "main", 9: "main", 11: "main", 23: "main", 15: "main",
    8: "pancakes", 30: "pancakes",
    4: "soups",
    5: "salads",
    20: "sauces",
    2: "marinated",
    12: "sausages", 18: "sausages", 19: "sausages", 28: "sausages", 31: "sausages",
    10: "bakery",
    14: "desserts", 21: "desserts",
}

# Products that are not on a card, placed explicitly (their old category is ambiguous or
# the old category was split). Everything else follows ``CATEGORY_TO_SHELF``.
SOLO_SHELVES: dict[int, str] = {
    256: "varenyky",  # Lazy Varenyky
    233: "marinated",  # Lazy Chicken Kyiv Cutlets (frozen; 2026-12, migration 0079)
    306: "main", 128: "main", 129: "main", 131: "main", 133: "main",
    135: "main", 144: "main", 290: "main", 303: "main",
    127: "sides", 134: "sides", 149: "sides", 151: "sides",
    294: "pancakes", 105: "pancakes", 107: "pancakes", 104: "pancakes",
    103: "cold", 110: "cold", 112: "cold", 113: "cold", 277: "cold", 109: "cold",
    111: "sauces", 204: "sauces", 308: "sauces", 245: "sauces",
    58: "sausages", 223: "sausages", 168: "sausages", 246: "sausages",
    # Added after the 2026-11-22 snapshot (found by the production dry run).
    312: "desserts",  # Kutia – Traditional Ukrainian Christmas Dish
    314: "sauces",    # Cod Liver & Cheese Spread
}

# A card normally sits on exactly one shelf. Only add a second shelf here when the dish
# really is looked for in both places. family key -> extra shelf keys.
EXTRA_SHELVES: dict[str, tuple[str, ...]] = {}

# deleted category id -> surviving shelf category id (derived; used for old-link redirects)
CATEGORY_MERGES: dict[int, int] = {
    old: SHELVES[shelf][0]
    for old, shelf in CATEGORY_TO_SHELF.items()
    if SHELVES[shelf][0] is not None and SHELVES[shelf][0] != old
}

# --- Sections (CategoryGroup, navigation) ---------------------------------------------

# id: existing group to reuse (None = find by name / aliases, else create);
# ``categories`` are shelf keys.
NAVIGATION_GROUPS: list[dict] = [
    {"id": 3, "name": "Ready Meals", "aliases": ("Prepared products",),
     "categories": ["main", "cabbage_rolls", "stuffed_peppers", "sides", "pancakes", "soups"]},
    {"id": 4, "name": "Meat & BBQ", "aliases": ("Sausages and Barbecue",),
     "categories": ["marinated", "sausages"]},
    {"id": None, "name": "Pelmeni, Varenyky & Chebureky", "aliases": ("Pelmeni & Varenyky",),
     "categories": ["pelmeni", "varenyky", "chebureky"]},
    {"id": None, "name": "Salads & Starters", "aliases": ("Salads & Sauces",),
     "categories": ["salads", "cold", "sauces"]},
    {"id": None, "name": "Bakery & Desserts", "aliases": (), "categories": ["bakery", "desserts"]},
]

# Legacy groups (production ids). "Frozen products" becomes the "Frozen" shortcut tile;
# "Delivery by post" is deleted (``Product.ships_by_post`` replaces it).
LEGACY_POST_GROUP_ID = 1
LEGACY_FROZEN_GROUP_ID = 2
FROZEN_TILE_NAME = "Frozen"

# --- Product names ---------------------------------------------------------------------

# Leading words removed from every product name (case-insensitive), longest first.
NAME_PREFIXES_TO_STRIP: list[str] = [
    "chilled prepared ",
    "frozen prepared ",
    "chilled ",
    "frozen ",
]
