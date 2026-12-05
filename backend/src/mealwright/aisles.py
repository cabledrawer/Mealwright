"""The default aisles (spec section 6, "Offline shopping-list sync", Aisles).

Each food may have an aisle; shop headings on Shopping use these names, in this order until
a shop has its own order (0.8). A food with no aisle shows under Other.
"""

AISLES: tuple[tuple[str, str], ...] = (
    ("veg_fruit", "Veg & fruit"),
    ("meat_fish", "Meat & fish"),
    ("dairy", "Dairy"),
    ("bakery", "Bakery"),
    ("dry_goods", "Dry goods"),
    ("tins_jars", "Tins & jars"),
    ("spices", "Spices"),
    ("frozen", "Frozen"),
    ("drinks", "Drinks"),
    ("household", "Household"),
    ("cleaning", "Cleaning"),
    ("toiletries", "Toiletries"),
    ("baby", "Baby"),
    ("health", "Health"),
    ("pets", "Pets"),
    ("other", "Other"),
)
AISLE_KEYS: tuple[str, ...] = tuple(key for key, _ in AISLES)
AISLE_LABELS: dict[str, str] = dict(AISLES)
DEFAULT_AISLE = "other"

NEW_AISLE_KEYS: tuple[str, ...] = ("cleaning", "toiletries", "baby", "health", "pets")


def with_new_aisles(order: list[str]) -> list[str]:
    """A shop's own aisle order with the five 0.10.0 aisles added straight after Household
    (or just before Other, or at the end). A key already there is not added twice. The
    migration `a8c2e6f0b413` keeps its own frozen copy of this."""
    missing = [key for key in NEW_AISLE_KEYS if key not in order]
    if not missing:
        return order
    if "household" in order:
        at = order.index("household") + 1
    elif "other" in order:
        at = order.index("other")
    else:
        at = len(order)
    return [*order[:at], *missing, *order[at:]]
