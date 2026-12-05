"""Settings changes that are listed in Recent changes with an Undo (RF5, H8; cabledrawer 11 Nov):
adding or renaming a place, putting the shops or the places in order, the kitchen's equipment,
the Batch cook switch, the pint and Cook mode's ingredients for each step.
Adding or renaming a shop is recorded here too (D3, BE20); its Undo stays in `removals.py`
(F225). Every kind is listed in `change_kinds.py`.

Each change keeps what the Undo needs in `undo_data`, and the Undo is refused, with nothing
changed, when what it would put back has been changed again since (the same rule as the
shop's rename)."""

from typing import Any

from fastapi import status
from sqlalchemy import select

from mealwright import change_kinds
from mealwright.api.v1.context import Kitchen
from mealwright.errors import Problem
from mealwright.history import record
from mealwright.models import (
    Change,
    ChangeLine,
    Food,
    ListItem,
    ListTick,
    Place,
    Shop,
    StockLot,
    StocktakeEntry,
    StocktakePlace,
    Tub,
)
from mealwright.names import fold

KINDS = change_kinds.SETTINGS


def _cannot_undo(detail: str) -> Problem:
    return Problem(status.HTTP_409_CONFLICT, "cannot_undo", detail)  # proposed, for cabledrawer


# --- Recording ----------------------------------------------------------------------------------


def place_added(kitchen: Kitchen, place: Place) -> Change:
    return record(
        kitchen,
        "place_added",
        f"Added the place {place.name}",
        None,
        {"place": {"id": place.id, "new": place.name, "kind": place.kind, "area": place.area}},
    )


def place_renamed(kitchen: Kitchen, place: Place, old: str, old_area: str = "kitchen") -> Change:
    """A place renamed and/or moved between Kitchen and Home (0.10.0; both are this kind, so no
    new kind reaches the screens' list of changes)."""
    if old != place.name:
        summary = f"Renamed the place {old} to {place.name}"
    else:
        # Proposed, for cabledrawer.
        summary = f"Marked the place {place.name} as {place.area.title()}"
    return record(
        kitchen,
        "place_renamed",
        summary,
        None,
        {
            "place": {
                "id": place.id,
                "old": old,
                "new": place.name,
                "kind": place.kind,
                "area": place.area,
                "old_area": old_area,
            }
        },
    )


def shop_added(kitchen: Kitchen, shop: Shop) -> Change:
    """A new shop (F225, cabledrawer 10 Nov). Its Undo lives in `removals.py`."""
    return record(
        kitchen,
        "shop_added",
        f"Added the shop {shop.name}",
        None,
        {"shop": {"id": shop.id, "new": shop.name}},
    )


def shop_renamed(kitchen: Kitchen, shop: Shop, old: str) -> Change:
    """A shop's new name (F225). Its Undo lives in `removals.py`."""
    return record(
        kitchen,
        "shop_renamed",
        f"Renamed the shop {old} to {shop.name}",
        None,
        {"shop": {"id": shop.id, "old": old, "new": shop.name}},
    )


def ordered(kitchen: Kitchen, kind: str, old: dict[int, int], new: dict[int, int]) -> Change | None:
    """A new order of the shops (`kind` shops_ordered) or the places (places_ordered), as each
    row's position before and after. Nothing is recorded when the order is the same."""
    if old == new:
        return None
    words = "shops" if kind == "shops_ordered" else "places"
    return record(
        kitchen,
        kind,
        f"Changed the order of the {words}",
        None,
        {
            "order": {
                "old": {str(k): v for k, v in old.items()},
                "new": {str(k): v for k, v in new.items()},
            }
        },
    )


def _count(n: int, one: str, many: str) -> str:
    return f"no {one}" if n == 0 else f"{n} {one if n == 1 else many}"


def kitchen_equipment(kitchen: Kitchen, old: dict[str, Any], new: dict[str, Any]) -> Change | None:
    """The kitchen's hob rings, pressure cookers and oven, before and after. Nothing is
    recorded when none of them changed (saving it for the first time still counts as asked)."""
    if old == new:
        return None
    parts: list[str] = []
    if old["hob_rings"] != new["hob_rings"]:
        parts.append(
            f"{_count(new['hob_rings'], 'hob ring', 'hob rings')} (was {old['hob_rings']})"
        )
    if old["pressure_cookers"] != new["pressure_cookers"]:
        parts.append(
            f"{_count(new['pressure_cookers'], 'pressure cooker', 'pressure cookers')} "
            f"(was {old['pressure_cookers']})"
        )
    if old["oven"] != new["oven"]:
        parts.append(
            f"{'an oven' if new['oven'] else 'no oven'} (was {'yes' if old['oven'] else 'no'})"
        )
    return record(
        kitchen,
        "kitchen_changed",
        f"Changed your kitchen: {', '.join(parts)}",
        None,
        {"kitchen": {"old": old, "new": new}},
    )


def batch_cook_switch(kitchen: Kitchen, shown: bool) -> Change:
    return record(
        kitchen,
        "batch_cook_switch",
        f"Switched Batch cook {'on' if shown else 'off'}",
        None,
        {"batch_cook": {"old": not shown, "new": shown}},
    )


def pints_changed(kitchen: Kitchen, old: str, new: str) -> Change:
    """The household's pint (admins only), as it was and as it is."""
    name = {"uk": "UK", "us": "US"}
    return record(
        kitchen,
        "pints_changed",
        # proposed, for cabledrawer
        f"Changed the pint to {name[new]} pints (was {name[old]} pints)",
        None,
        {"pints": {"old": old, "new": new}},
    )


AMOUNTS_WORDS = {"as_written": "as the recipe says", "metric": "grams and ml"}


def amounts_shown_changed(kitchen: Kitchen, old: str, new: str) -> Change:
    """How amounts are shown (admins only; 0.9 U2, Onboarding and Settings › Amounts)."""
    return record(
        kitchen,
        "amounts_shown_changed",
        # cabledrawer 12 Nov (accepted as built)
        f"Changed amounts to {AMOUNTS_WORDS[new]} (was {AMOUNTS_WORDS[old]})",
        None,
        {"amounts_shown": {"old": old, "new": new}},
    )


def household_renamed(kitchen: Kitchen, old: str, new: str) -> Change:
    """The household's name (admins only; 0.9 A1, Settings › People)."""
    return record(
        kitchen,
        "household_renamed",
        f"Renamed the household to {new} (was {old})",  # cabledrawer 12 Nov (accepted as built)
        None,
        {"name": {"old": old, "new": new}},
    )


def cook_step_changed(kitchen: Kitchen, shown: bool) -> Change:
    return record(
        kitchen,
        "cook_step_changed",
        # proposed, for cabledrawer
        f"Switched Ingredients for each step {'on' if shown else 'off'}",
        None,
        {"cook_per_step": {"old": not shown, "new": shown}},
    )


def key_kept(kitchen: Kitchen, answer: dict[str, Any] | None = None) -> None:
    """A save that changed nothing still remembers its Idempotency-Key (a Change that is only
    there for the key, as a kept draft's is, and never listed), so a retry of it later answers
    as stored instead of putting the old body back."""
    if kitchen.idempotency_key is not None:
        # `answer` (a new meal): what a retry answers, as the first request did.
        record(
            kitchen, "setting_kept", "Saved a setting", None, {"slot": answer} if answer else None
        )


# --- Undo -----------------------------------------------------------------------------------


def undo(kitchen: Kitchen, change: Change) -> None:
    """Put one of these changes back, or refuse (409 `cannot_undo`) and change nothing."""
    data = change.undo_data or {}
    if change.kind == "place_added":
        _undo_place_added(kitchen, data["place"])
    elif change.kind == "place_renamed":
        _undo_place_renamed(kitchen, data["place"])
    elif change.kind in ("shops_ordered", "places_ordered"):
        _undo_order(kitchen, change.kind, data["order"])
    elif change.kind == "kitchen_changed":
        _undo_kitchen(kitchen, data["kitchen"])
    elif change.kind == "batch_cook_switch":
        household = kitchen.household
        if (not household.batch_cook_hidden) != data["batch_cook"]["new"] or made_again(
            kitchen, change
        ):
            raise _cannot_undo("That can’t be undone: Batch cook has been switched again.")
        household.batch_cook_hidden = not data["batch_cook"]["old"]
        kitchen.db.flush()
    elif change.kind == "pints_changed":
        household = kitchen.household
        if household.pints != data["pints"]["new"] or made_again(kitchen, change):
            raise _cannot_undo("That can’t be undone: the pint has been changed again.")
        household.pints = data["pints"]["old"]
        kitchen.db.flush()
    elif change.kind == "cook_step_changed":
        household = kitchen.household
        if household.cook_per_step != data["cook_per_step"]["new"] or made_again(kitchen, change):
            raise _cannot_undo(
                "That can’t be undone: Ingredients for each step has been switched again."
            )
        household.cook_per_step = data["cook_per_step"]["old"]
        kitchen.db.flush()
    elif change.kind == "amounts_shown_changed":
        household = kitchen.household
        if household.amounts_shown != data["amounts_shown"]["new"] or made_again(kitchen, change):
            raise _cannot_undo("That can’t be undone: amounts have been changed again.")
        household.amounts_shown = data["amounts_shown"]["old"]
        kitchen.db.flush()
    elif change.kind == "household_renamed":
        household = kitchen.household
        if household.name != data["name"]["new"] or made_again(kitchen, change):
            raise _cannot_undo("That can’t be undone: the household has been renamed again.")
        household.name = data["name"]["old"]
        kitchen.db.flush()


def made_again(kitchen: Kitchen, change: Change) -> bool:
    """The same setting was changed after this change and that change still stands (not itself
    undone), though the value may be the same again (on, off, on): its Undo is refused too."""
    return (
        kitchen.db.scalar(
            select(Change.id)
            .where(
                Change.household_id == kitchen.household_id,
                Change.kind == change.kind,
                Change.id > change.id,
                Change.undone_by_change_id.is_(None),
            )
            .limit(1)
        )
        is not None
    )


def _my_place(kitchen: Kitchen, data: dict[str, Any]) -> Place:
    place = kitchen.db.get(Place, data["id"])
    if place is None or place.household_id != kitchen.household_id:
        raise _cannot_undo("That can’t be undone: the place is gone.")
    return place


def _undo_place_added(kitchen: Kitchen, data: dict[str, Any]) -> None:
    db = kitchen.db
    place = _my_place(kitchen, data)
    in_use = (
        db.scalar(select(StockLot.id).where(StockLot.place_id == place.id).limit(1))
        or db.scalar(select(Tub.id).where(Tub.place_id == place.id).limit(1))
        or db.scalar(select(Food.id).where(Food.place_id == place.id).limit(1))
        or db.scalar(select(ListItem.id).where(ListItem.put_away_place_id == place.id).limit(1))
        or db.scalar(select(ListTick.id).where(ListTick.place_id == place.id).limit(1))
        or db.scalar(
            select(StocktakePlace.place_id).where(StocktakePlace.place_id == place.id).limit(1)
        )
        or db.scalar(select(StocktakeEntry.id).where(StocktakeEntry.place_id == place.id).limit(1))
        or db.scalar(
            select(ChangeLine.id)
            .where(
                (ChangeLine.place_before_id == place.id) | (ChangeLine.place_after_id == place.id)
            )
            .limit(1)
        )
    )
    if in_use is not None:
        raise _cannot_undo("That can’t be undone: the place is in use now.")
    if place.kind in ("fridge", "freezer") and not db.scalar(
        select(Place.id)
        .where(
            Place.household_id == kitchen.household_id,
            Place.kind == place.kind,
            Place.id != place.id,
        )
        .limit(1)
    ):
        # The same rule as removing a place: Mealwright keeps a Fridge and a Freezer.
        raise _cannot_undo(  # proposed, for cabledrawer
            f"That can’t be undone: {place.name} is your only {place.kind} now."
        )
    db.delete(place)
    db.flush()


def _undo_place_renamed(kitchen: Kitchen, data: dict[str, Any]) -> None:
    place = _my_place(kitchen, data)
    if fold(place.name) != fold(data["new"]):
        raise _cannot_undo("That can’t be undone: the place has been renamed again.")
    for other in kitchen.db.scalars(
        select(Place).where(Place.household_id == kitchen.household_id)
    ):
        if other.id != place.id and fold(other.name) == fold(data["old"]):
            raise _cannot_undo(
                f"That can’t be undone: there’s already a place called {other.name}."
            )
    if data.get("area", place.area) != place.area:
        raise _cannot_undo("That can’t be undone: the place has been moved again.")
    place.name = data["old"]
    place.area = data.get("old_area", place.area)
    kitchen.db.flush()


def _undo_order(kitchen: Kitchen, kind: str, data: dict[str, Any]) -> None:
    """Each row goes back to its old position, but only while every row still there is where
    the change put it (anything moved since, and the order isn't the one this change made)."""
    rows: dict[int, Shop | Place] = {}
    if kind == "shops_ordered":
        for shop in kitchen.db.scalars(
            select(Shop).where(Shop.household_id == kitchen.household_id)
        ):
            rows[shop.id] = shop
    else:
        for place in kitchen.db.scalars(
            select(Place).where(Place.household_id == kitchen.household_id)
        ):
            rows[place.id] = place
    here = {int(k): v for k, v in data["new"].items() if int(k) in rows}
    if any(rows[i].position != position for i, position in here.items()):
        raise _cannot_undo("That can’t be undone: the order has been changed again.")
    for key, position in data["old"].items():
        if int(key) in rows:
            rows[int(key)].position = position
    kitchen.db.flush()


def _undo_kitchen(kitchen: Kitchen, data: dict[str, Any]) -> None:
    household = kitchen.household
    now = {
        "hob_rings": household.kitchen_hob_rings,
        "pressure_cookers": household.kitchen_pressure_cookers,
        "oven": household.kitchen_oven,
    }
    changed = [k for k in now if data["old"][k] != data["new"][k]]
    if any(now[k] != data["new"][k] for k in changed):
        raise _cannot_undo("That can’t be undone: your kitchen has been changed again.")
    # `asked` stays as it is: the kitchen was asked, whatever the numbers.
    for key in changed:
        setattr(household, f"kitchen_{key}", data["old"][key])
    kitchen.db.flush()
