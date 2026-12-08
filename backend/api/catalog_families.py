"""
Product families (one storefront card per dish) for ``manage.py reorganize_catalog``.

Each family lists its SKUs as ``(product id, filling, size)``; the fresh / frozen
choice comes from ``Product.storage``. ``shelf`` is a key of ``catalog_reorg_plan.SHELVES``
(the card sits on exactly that shelf, plus ``EXTRA_SHELVES`` where it truly belongs on two). Ids are production ids (snapshot 2026-11-22).
Every row is checked against the live database when the command runs (the product
must exist and the (filling, size, storage) combination must be unique inside the
family), so a stale id produces a warning instead of a wrong card.

Edit this file to regroup the catalogue, then re-run the command (idempotent).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FamilySpec:
    key: str
    name: str
    filling_label: str
    skus: tuple[tuple[int, str, str], ...]
    shelf: str
    size_label: str = "Size"
    promo: str = ""
    note: str = ""


def _f(key, name, label, rows, shelf, size_label="Size", promo="", note=""):
    """``shelf`` = key of the shelf (category) the whole card sits on."""
    return FamilySpec(
        key=key,
        name=name,
        filling_label=label,
        skus=tuple((pid, filling, size) for pid, filling, size in rows),
        shelf=shelf,
        size_label=size_label,
        promo=promo,
        note=note,
    )


FAMILIES: list[FamilySpec] = [
    # --- one dish, different fillings (frozen and/or ready) --------------------------
    _f("PEL", "Pelmeni (Dumplings)", "Filling", [
        (259, "Beef", ""), (7, "Chicken", ""), (51, "Lamb", ""),
        (4, "Meat", ""), (5, "Pork", ""), (6, "Turkey", ""),
    ], shelf="pelmeni"),
    _f("VAR", "Varenyky", "Filling", [
        (10, "Potato", ""), (2, "Potato & Fried Onion", ""), (16, "Potato & Mushrooms", ""),
        (42, "Potato & Cottage Cheese", ""), (11, "Meat", ""),
        (14, "Salted Cottage Cheese", ""), (15, "Sweet Cottage Cheese", ""),
        (55, "Blueberry", ""), (183, "Sour Cherry", ""),
    ], shelf="varenyky"),
    _f("CHE", "Chebureky", "Filling", [
        (49, "Chicken", "Regular"), (48, "Chicken & Cheese", "Regular"),
        (50, "Meat", "Regular"), (276, "Mushrooms & Leeks", "Regular"),
        (287, "Cheese & Dill", "Regular"), (296, "Pork & Beef", "Mini"),
    ], shelf="chebureky"),
    _f("CAB", "Cabbage Rolls", "Filling", [
        (17, "Beef", ""), (295, "Beef", ""), (21, "Meat", ""), (143, "Meat", ""),
        (20, "Chicken", ""), (18, "Mushrooms", ""), (19, "Turkey", ""),
    ], shelf="cabbage_rolls"),
    _f("PEP", "Stuffed Peppers", "Filling", [
        (25, "Beef", ""), (26, "Chicken", ""), (22, "Mushrooms", ""),
        (24, "Turkey", ""), (23, "Meat", ""), (262, "Meat", ""),
    ], shelf="stuffed_peppers"),
    _f("CRS", "Savoury Stuffed Crepes", "Filling", [
        (36, "Beef & Fried Onion", ""), (283, "Beef & Fried Onion", ""),
        (30, "Chicken Liver & Fried Onion", ""), (279, "Chicken Liver & Fried Onion", ""),
        (34, "Chicken & Cheese", ""), (281, "Chicken & Cheese", ""),
        (33, "Chicken & Mushrooms", ""), (280, "Chicken & Mushrooms", ""),
        (37, "Meat & Fried Onion", ""), (284, "Meat & Fried Onion", ""),
        (41, "Mushrooms & Fried Onion", ""), (285, "Mushrooms & Fried Onion", ""),
        (100, "Eggs & Spring Onions", ""), (181, "Salmon & Cream Cheese", ""),
    ], shelf="pancakes"),
    _f("CRW", "Sweet Stuffed Crepes", "Filling", [
        (29, "Apple & Cinnamon", ""), (278, "Apple & Cinnamon", ""),
        (54, "Blueberries & Cottage Cheese", ""), (286, "Blueberries & Cottage Cheese", ""),
        (35, "Sweet Cottage Cheese", ""), (282, "Sweet Cottage Cheese", ""),
        (234, "Chocolate, Mascarpone & Cherry", ""), (89, "Butter", ""),
    ], shelf="desserts"),
    _f("CUT", "Cutlets", "Meat", [
        (53, "Beef", ""), (160, "Beef", ""), (52, "Fish", ""), (142, "Fish", ""),
        (40, "Meat", ""), (138, "Meat", ""), (39, "Turkey", ""), (159, "Turkey", ""),
        (38, "Chicken", ""), (137, "Chicken & Cheese", ""),
    ], shelf="main"),
    _f("MEA", "Meatballs", "Type", [
        (43, "Meat in Tomato Sauce", ""), (139, "Meat in Tomato Sauce", ""),
        (44, "Chicken in Tomato Sauce", ""), (45, "Turkey in Tomato Sauce", ""),
        (140, "Chicken in Cream Sauce", ""),
    ], shelf="main"),
    _f("CHZ", "Cheesecakes (Syrniki)", "Type", [
        (28, "Vanilla", ""), (88, "Vanilla", ""),
        (27, "Vanilla with Raisins", ""), (202, "Vanilla with Raisins", ""),
    ], shelf="desserts"),
    _f("CAS", "Cottage Cheese Casserole", "Flavour", [
        (90, "Blueberry", ""), (93, "Cherry", ""), (86, "Orange", ""),
        (87, "Raspberry", ""), (248, "Gluten-free Raspberry", ""),
    ], shelf="desserts"),
    _f("JER", "Homemade Jerky", "Flavour", [
        (70, "Beef", ""), (203, "Chicken", ""), (71, "Chicken & Cheese", ""),
        (272, "Turkey", ""), (69, "Pork Original", ""),
    ], shelf="sausages", promo="jerky_5_1"),
    _f("SAU", "Homemade Sausages", "Filling", [
        (186, "Chicken", ""), (171, "Chicken & Cheese", ""), (189, "Meat", ""),
    ], shelf="sausages"),
    _f("PIE", "Fried Pies", "Filling", [
        (299, "Meat (Belyashi)", ""), (302, "Potatoes", ""),
        (300, "Stewed Cabbage", ""), (301, "Mashed Peas", ""),
    ], shelf="bakery"),
    _f("DON", "Donuts", "Filling", [(238, "Cherry", ""), (225, "Poppy Seeds", "")], shelf="bakery"),
    _f("MSH", "Fruit Marshmallows", "Flavour", [
        (266, "Lemon & Raspberry", ""), (267, "Strawberry & Mixed Berries", ""),
    ], shelf="desserts"),
    _f("TIR", "Tiramisu Dessert", "Flavour", [(83, "Coffee", ""), (82, "Strawberry", "")], shelf="desserts"),
    # --- same "kind", different recipes (approved) ---------------------------------------
    _f("SAL", "Pork Fat (Salo)", "Cure", [
        (264, "Dry-cured", ""), (211, "Salted", ""),
        (184, "Salted with Black Pepper & Garlic", ""), (291, "Smoked with Spices", ""),
    ], shelf="sausages"),
    _f("STC", "Stewed Cabbage", "With", [(251, "Beef", ""), (250, "Mushrooms", "")], shelf="main"),
    # --- fillings × sizes ---------------------------------------------------------------------
    _f("BUN", "Buns", "Filling", [
        (96, "Meat", "Regular"), (94, "Stewed Cabbage", "Regular"),
        (97, "Poppy Seeds", "Regular"), (95, "Apples", "Regular"),
        (297, "Meat", "Mini"), (298, "Poppy Seeds", "Mini"),
        (270, "Caramelised Apple", "Mini"), (271, "Eggs & Spring Onion", "Mini"),
        (269, "Stewed Cabbage", "Mini"),
    ], shelf="bakery"),
    _f("QUI", "Quiche", "Filling", [
        (108, "Chicken, Mushrooms & Cheese", "Regular"),
        (106, "Salmon, Tomatoes & Broccoli", "Regular"),
        (123, "Chicken, Mushrooms & Cheese", "Mini"),
        (122, "Salmon, Tomatoes & Broccoli", "Mini"),
    ], shelf="bakery"),
    _f("BIS", "Nut-shaped Biscuits", "Flavour", [
        (214, "Raffaello", "500 g"), (187, "Raffaello", "1 kg"),
        (208, "Condensed Milk", "500 g"), (192, "Condensed Milk", "1 kg"),
        (98, "Hazelnut", "1 kg"), (224, "Condensed Cream & Hazelnut", "500 g"),
    ], shelf="desserts"),
    _f("KCS", "Korean Carrot Salad", "Filling", [(206, "", "500 g"), (115, "", "1 kg")], shelf="salads"),
    _f("GIN", "Easter Gingerbread Biscuits", "Filling", [(252, "", "S"), (261, "", "L")], shelf="bakery"),
    # --- found in the second audit (same dish, different filling / size / cut) -----------
    _f("CRM", "Cream Soups", "Soup", [
        (153, "Broccoli", ""), (154, "Mushroom", ""),
        (304, "Lentil with Crispy Brisket", ""), (158, "Salmon & Cherry Tomatoes", ""),
    ], shelf="soups"),
    _f("ASP", "Aspic (Holodez)", "Type", [
        (102, "Beef", ""), (101, "Chicken", ""), (226, "Beef Tongue", ""),
    ], shelf="cold"),
    _f("VIN", "Beetroot Salad Vinaigrette", "Filling", [
        (292, "", "500 g"), (124, "", "1 kg"),
    ], shelf="salads"),
    _f("MCF", "Marinated Chicken Fillet", "Marinade", [
        (61, "Mustard", ""), (268, "Sour Cream & Garlic", ""),
    ], shelf="marinated"),
    _f("MFL", "Marinated Fillet with Vinegar & Onions", "Meat", [
        (3, "Pork", ""), (210, "Beef", ""),
    ], shelf="marinated"),
]

# Wrong weights found in the data: grams typed as kilograms. product id -> kg.
WEIGHT_FIXES: dict[int, str] = {95: "0.50", 249: "1.10"}
