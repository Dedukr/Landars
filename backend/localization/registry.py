"""Which catalogue fields are translated, what they are, and what context helps.

Every entry names an English source field; the model carries ``<field>_ru`` and
``<field>_uk`` next to it. ``kind`` tells the translator what the text is (a dish title
reads differently from marketing copy); ``context`` gives it what a human translator would
look at: the card a filling belongs to, the shelf a product sits on.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from django.apps import apps


@dataclass(frozen=True)
class TranslatableField:
    name: str
    kind: str
    max_length: int | None = None


@dataclass(frozen=True)
class TranslatableModel:
    label: str  # "app_label.ModelName"
    fields: tuple[TranslatableField, ...]
    describe: Callable[[object], str] = field(default=lambda obj: "")
    # Only rows the storefront can show are worth translating automatically.
    live_filter: dict = field(default_factory=dict)

    @property
    def model(self):
        return apps.get_model(self.label)

    def field(self, name: str) -> TranslatableField:
        for f in self.fields:
            if f.name == name:
                return f
        raise KeyError(name)


def _categories(obj) -> str:
    try:
        names = sorted(c.name for c in obj.categories.all())
    except Exception:  # unsaved / not a related manager
        return ""
    return ", ".join(names)


def _describe_product(product) -> str:
    parts = []
    if product.family_id and product.family:
        family = product.family
        parts.append(f'One version of the product card "{family.name}"')
        if product.filling:
            parts.append(f'its "{family.filling_label}" choice is "{product.filling}"')
        if product.size:
            parts.append(f'its "{family.size_label}" choice is "{product.size}"')
    parts.append("sold frozen" if product.storage == "frozen" else "sold fresh / chilled")
    shelves = _categories(product)
    if shelves:
        parts.append(f"shelf: {shelves}")
    return "; ".join(parts)


def _describe_family(family) -> str:
    try:
        names = list(
            family.products.filter(active=True).order_by("id").values_list("name", flat=True)[:12]
        )
    except Exception:
        names = []
    shelves = _categories(family)
    bits = ["A product card grouping several versions of the same dish"]
    if shelves:
        bits.append(f"shelf: {shelves}")
    if names:
        bits.append("versions: " + "; ".join(names))
    return ". ".join(bits)


def _describe_category(category) -> str:
    try:
        names = list(
            category.products.filter(active=True).order_by("-sold_quantity").values_list(
                "name", flat=True
            )[:10]
        )
    except Exception:
        names = []
    text = "A shop shelf (category)"
    if names:
        text += ". Products on it include: " + "; ".join(names)
    return text


def _describe_group(group) -> str:
    try:
        names = sorted(c.name for c in group.categories.all())
    except Exception:
        names = []
    text = "A top-level shop section grouping shelves"
    if names:
        text += ". Shelves in it: " + "; ".join(names)
    if getattr(group, "storage_filter", "") == "frozen":
        text += ". It lists every frozen product"
    if getattr(group, "ships_by_post", False):
        text += ". It lists every product that can be sent by post"
    return text


def _describe_holiday(event) -> str:
    return f"A holiday customers can order food for ({event.get_theme_display()})"


REGISTRY: tuple[TranslatableModel, ...] = (
    TranslatableModel(
        label="api.CategoryGroup",
        fields=(
            TranslatableField("name", "shop_section_name", 255),
            TranslatableField("description", "shop_section_description"),
        ),
        describe=_describe_group,
    ),
    TranslatableModel(
        label="api.ProductCategory",
        fields=(
            TranslatableField("name", "category_name", 255),
            TranslatableField("description", "category_description"),
        ),
        describe=_describe_category,
    ),
    TranslatableModel(
        label="api.ProductFamily",
        fields=(
            TranslatableField("name", "product_name", 255),
            TranslatableField("description", "product_description"),
            TranslatableField("filling_label", "option_heading", 80),
            TranslatableField("size_label", "option_heading", 80),
        ),
        describe=_describe_family,
    ),
    TranslatableModel(
        label="api.Product",
        fields=(
            TranslatableField("name", "product_name", 255),
            TranslatableField("filling", "option_value", 150),
            TranslatableField("size", "option_value", 100),
            TranslatableField("description", "product_description"),
        ),
        describe=_describe_product,
        live_filter={"active": True},
    ),
    TranslatableModel(
        label="api.HolidayEvent",
        fields=(
            TranslatableField("name", "holiday_name", 150),
            TranslatableField("delivery_window_label", "short_ui_text", 200),
        ),
        describe=_describe_holiday,
    ),
)

_BY_LABEL = {entry.label.lower(): entry for entry in REGISTRY}


def registered(model_or_label) -> TranslatableModel | None:
    """The registry entry for a model class, instance or ``"app.Model"`` label."""
    if isinstance(model_or_label, str):
        label = model_or_label
    else:
        meta = model_or_label._meta
        label = f"{meta.app_label}.{meta.object_name}"
    return _BY_LABEL.get(label.lower())


# What each ``kind`` means, for the translator.
KIND_GUIDE = {
    "product_name": "A dish / product title on the shop card and product page: short, no full stop, sentence case.",
    "product_description": "Customer-facing product description: appetising, accurate, keep every ingredient, allergen, weight, storage and heating instruction.",
    "option_heading": 'Heading of a choice on a product card, followed by the options, e.g. "Filling" in "Filling: Beef". One or two words.',
    "option_value": 'One option of a choice on a product card ("Beef", "Potato & Fried Onion", "Mini", "500 g"). Short label, completes "<heading>: <value>".',
    "category_name": "Name of a shop shelf (category) in navigation and filters. Short, plural where natural.",
    "category_description": "Short description of a shop shelf.",
    "shop_section_name": "Name of a top-level shop section in the main navigation. Short.",
    "shop_section_description": "Short description of a shop section.",
    "holiday_name": 'Name of a holiday customers order for ("Christmas", "New Year").',
    "short_ui_text": "A short line of interface text shown to customers.",
    "ui": "Website interface text (buttons, labels, messages, page copy).",
    "email": "Text of a transactional email to a customer.",
    "server_message": "A message the server shows to a customer (errors, confirmations).",
}
