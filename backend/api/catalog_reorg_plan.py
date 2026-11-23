"""
Data plan for the 2026-11 catalogue reorganisation (``manage.py reorganize_catalog``).

Ids are production ids (snapshot 2026-11-22). Every step also checks the current name,
so a row that was renamed/reused since then is skipped with a warning instead of being
changed blindly. Edit this file (not the command) to adjust the plan before ``--apply``.

Principles:
- A category says what the food is. "Frozen" / "Ready to eat" is ``Product.storage``.
- Category groups are storefront navigation only. The legacy "Frozen products" group
  becomes the "Frozen" shortcut tile (``storage_filter="frozen"``); the legacy
  "Delivery by post" group is removed (``Product.ships_by_post`` replaces it).
- The same dish sold frozen and ready to eat becomes one variant family.
"""

from __future__ import annotations

# --- Categories -------------------------------------------------------------------------

# id: (current name, new name)
CATEGORY_RENAMES: dict[int, tuple[str, str]] = {
    6: ("Frozen Dumplings", "Pelmeni (Dumplings)"),
    7: ("Frozen Varenyky(dumplings)", "Varenyky"),
    17: ("Frozen Chebureks", "Chebureky"),
    8: ("Frozen Stuffed Crepes", "Stuffed Crepes"),
    9: ("Frozen Stuffed Cabbage Rolls", "Cabbage Rolls"),
    11: ("Frozen Stuffed Peppers", "Stuffed Peppers"),
    23: ("Frozen Cutlets and Meatballs", "Cutlets & Meatballs"),
    20: ("Souses,Spreads,Pates", "Sauces, Spreads & Pâtés"),
    2: ("Marinated Meat Ready for Grill", "Marinated Meat for Grill"),
    12: ("Sausage and Pork Fat", "Sausages"),
    25: ("Main and Side Dishes", "Main & Side Dishes"),
    18: ("Pork Fat", "Pork Fat (Salo)"),
}

# merged (source) id: surviving (target) id. Products move to the target, the source row
# is deleted, and old shop links to the source id keep working (see category_groups.py).
CATEGORY_MERGES: dict[int, int] = {
    30: 8,  # Chilled Stuffed Crepes -> Stuffed Crepes
    15: 23,  # Prepared Cutlets & Meatballs -> Cutlets & Meatballs
    28: 12,  # Frozen Homemade Sausage -> Sausages
}

# Expected current names of merge sources (safety check).
CATEGORY_MERGE_SOURCE_NAMES: dict[int, str] = {
    30: "Chilled Stuffed Crepes",
    15: "Prepared Cutlets & Meatballs",
    28: "Frozen Homemade Sausage",
}

# (category to strip, only from products that are also in this category)
# Pork fat products were tagged both "Pork Fat" and "Sausage and Pork Fat"; once 12 is
# "Sausages" they keep only "Pork Fat (Salo)".
CATEGORY_STRIPS: list[tuple[int, int]] = [
    (12, 18),
]

# --- Category groups (navigation) ------------------------------------------------------

# Each entry: existing group id to reuse (or None to find/create by name), name, members.
NAVIGATION_GROUPS: list[dict] = [
    {
        "id": 3,
        "name": "Ready Meals",
        "categories": [25, 23, 8, 9, 11, 4],
    },
    {
        "id": 4,
        "name": "Meat & BBQ",
        "categories": [2, 12, 18, 19, 31],
    },
    {
        "id": None,
        "name": "Pelmeni & Varenyky",
        "categories": [6, 7, 17],
    },
    {
        "id": None,
        "name": "Salads & Sauces",
        "categories": [5, 20],
    },
    {
        "id": None,
        "name": "Bakery & Desserts",
        "categories": [10, 14, 21],
    },
]

# The legacy frozen group (settings.FROZEN_CATEGORY_GROUP_ID) becomes this shortcut tile.
FROZEN_TILE_NAME = "Frozen"

# --- Product names ---------------------------------------------------------------------

# Leading words removed from every product name (case-insensitive), longest first.
NAME_PREFIXES_TO_STRIP: list[str] = [
    "chilled prepared ",
    "frozen prepared ",
    "chilled ",
    "frozen ",
]

# --- Frozen / ready-to-eat families ------------------------------------------------------

# (frozen product id, ready-to-eat product id, shared name). The main product of each
# family (the one the shop card shows) is the version with more sales at apply time.
VARIANT_FAMILIES: list[tuple[int, int, str]] = [
    (53, 160, "Beef Cutlets"),
    (52, 142, "Fish Cutlets"),
    (40, 138, "Meat Cutlets"),
    (39, 159, "Turkey Cutlets"),
    (43, 139, "Meatballs in Tomato Sauce"),
    (28, 88, "Vanilla Cheesecakes"),
    (27, 202, "Vanilla Cheesecakes with Raisins"),
    (29, 278, "Crepes Stuffed with Apple and Cinnamon"),
    (36, 283, "Crepes Stuffed with Beef and Fried Onion"),
    (54, 286, "Crepes Stuffed with Blueberries and Cottage Cheese"),
    (34, 281, "Crepes Stuffed with Chicken and Cheese"),
    (33, 280, "Crepes Stuffed with Chicken and Mushrooms"),
    (30, 279, "Crepes Stuffed with Chicken Liver and Fried Onion"),
    (37, 284, "Crepes Stuffed with Meat and Fried Onion"),
    (41, 285, "Crepes Stuffed with Mushrooms and Fried Onion"),
    (35, 282, "Crepes Stuffed with Sweet Cottage Cheese"),
    (17, 295, "Cabbage Rolls Stuffed with Beef"),
    (21, 143, "Cabbage Rolls Stuffed with Meat"),
    (23, 262, "Stuffed Peppers with Meat"),
]
