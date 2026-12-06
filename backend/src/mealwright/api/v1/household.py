"""Places, shops, units and the household's settings (docs/dev/api-endpoints.md 4.1, 4.5, 6.3).

Named after the household (D3, CL13; was `kitchen.py`): on screen "your kitchen" is only the
equipment (hob rings, pressure cookers, oven), which lives here too as one household setting."""

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, Field, StrictBool, field_validator, model_validator
from sqlalchemy import func, select

from mealwright import amounts, kitchen_changes, removals
from mealwright.api.v1.context import Here, Kitchen
from mealwright.api.v1.schemas import ChangeOut, Ref
from mealwright.auth import SameOrigin
from mealwright.errors import Problem, StoredInt, name_taken, not_found
from mealwright.foods import change_out, find
from mealwright.history import FoodEdit, commit, replayed
from mealwright.household import UNDO_DAYS, amounts_shown, cup_ml, places, today, valid_time_zone
from mealwright.models import Food, FoodConversion, Place, Shop
from mealwright.moment import Moment
from mealwright.names import clean_name, fold
from mealwright.pints import household_pints
from mealwright.roles import Action
from mealwright.shopping import lock_db

NAME_THE_SHOP = "Type the shop’s name."
NAME_THE_PLACE = "Type the place’s name."

router = APIRouter(tags=["household"], dependencies=[SameOrigin])


# --- Places and shops -----------------------------------------------------------------------


class PlaceOut(BaseModel):
    id: int
    name: str
    kind: Literal["fridge", "freezer", "cupboard"]
    # Kitchen places show on Pantry, Home places on Household (0.10.0, cabledrawer 5 Dec).
    area: Literal["kitchen", "home"] = "kitchen"


class PlaceListed(PlaceOut):
    # (0.10.0, cabledrawer 5 Dec; a comment, not a docstring: openapi.json is public.)
    """A place in `GET /places`: with how many packets and tubs have something left in them
    here, the number the place-removal check counts."""

    things: int


class PlacesOut(BaseModel):
    """D3 (BE17): every list comes in an object, named after what it holds."""

    places: list[PlaceListed]


@router.get("/places")
def list_places(kitchen: Here) -> PlacesOut:
    """Where food lives at home, in order."""
    counts = removals.things_by_place(kitchen.db, kitchen.household_id)
    return PlacesOut(
        places=[
            PlaceListed(
                id=p.id,
                name=p.name,
                kind=p.kind,  # type: ignore[arg-type]
                area=p.area,  # type: ignore[arg-type]
                things=counts.get(p.id, 0),
            )
            for p in places(kitchen.db, kitchen.household_id)
        ]
    )


class NewPlace(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=40)]
    kind: Literal["fridge", "freezer", "cupboard"]
    area: Literal["kitchen", "home"] = "kitchen"

    @field_validator("name")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = clean_name(value)
        if not value:
            raise ValueError(NAME_THE_PLACE)
        return value


# A household keeps at most this many places (proposed, for cabledrawer): a typo-and-retry loop or
# a runaway client can't fill the list the pickers show. Asked in words.md.
MAX_PLACES = 50


def _added_before(earlier: Any, response: Response) -> PlaceOut:
    """The place an earlier request with this key made, as that change stored it."""
    added = (earlier.undo_data or {}).get("place") or {}
    response.headers["Idempotent-Replayed"] = "true"
    response.status_code = status.HTTP_200_OK
    return PlaceOut(
        id=added.get("id", 0),
        name=added.get("new", ""),
        kind=added.get("kind", "cupboard"),
        area=added.get("area", "kitchen"),
    )


@router.post("/places", status_code=status.HTTP_201_CREATED)
def add_place(body: NewPlace, kitchen: Here, response: Response) -> PlaceOut:
    """ "+ Place": add a place, last in the order. `kind` (fridge, freezer or cupboard) drives
    the rules ("freezer last"). A name the household already has (ignoring case) is a 409
    `name_taken` that carries that place, so the screen just picks it. In Recent changes with
    an Undo, as "+ Shop" is (`place_added`; RF5, H8). Under the household's lock, so two phones
    at once can't pass the cap or add one name twice."""
    earlier = replayed(kitchen)
    if earlier is None:
        lock_db(kitchen.db, kitchen.household)
        # Two requests with one key at once: the second looks again once it has the lock.
        earlier = replayed(kitchen)
    if earlier is not None:
        return _added_before(earlier, response)
    existing = places(kitchen.db, kitchen.household_id)
    for old in existing:
        if fold(old.name) == fold(body.name):
            raise name_taken(
                f"There’s already a place called {old.name}.",
                place={"id": old.id, "name": old.name, "kind": old.kind, "area": old.area},
            )
    if len(existing) >= MAX_PLACES:
        raise Problem(
            status.HTTP_409_CONFLICT,
            "too_many_places",
            f"You have {MAX_PLACES} places, the most Mealwright keeps. "
            "Rename or delete one in Settings.",
        )
    place = Place(
        household_id=kitchen.household_id,
        name=body.name,
        kind=body.kind,
        area=body.area,
        position=max((p.position for p in existing), default=-1) + 1,
    )
    kitchen.db.add(place)
    kitchen.db.flush()
    kitchen_changes.place_added(kitchen, place)
    earlier = commit(kitchen)
    if earlier is not None:
        return _added_before(earlier, response)  # the rolled-back row is not what was made
    return _place_out(place)


def _place_out(place: Place) -> PlaceOut:
    return PlaceOut(id=place.id, name=place.name, kind=place.kind, area=place.area)  # type: ignore[arg-type]


class RenamePlace(BaseModel):
    """Rename a place, change its area, or both: at least one of `name` and `area`."""

    name: Annotated[str, Field(min_length=1, max_length=40)] | None = None
    area: Literal["kitchen", "home"] | None = None

    @field_validator("name")
    @classmethod
    def _clean(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = clean_name(value)
        if not value:
            raise ValueError(NAME_THE_PLACE)
        return value

    @model_validator(mode="after")
    def _something(self) -> RenamePlace:
        if self.name is None and self.area is None:
            raise ValueError("Send a name, an area, or both.")
        return self


def _find_place(kitchen: Kitchen, place_id: int) -> Place:
    place = kitchen.db.get(Place, place_id)
    if place is None or place.household_id != kitchen.household_id:
        raise not_found("That place")
    return place


def _renamed_before(
    kitchen: Kitchen, earlier: Any, response: Response, place_id: int, name: str | None
) -> PlaceOut:
    """The place an earlier request with this key renamed, as that change stored it. A key
    that was kept by a save that changed nothing answers the place as it is now."""
    response.headers["Idempotent-Replayed"] = "true"
    if earlier.kind == "setting_kept":
        place = _find_place(kitchen, place_id)
        return _place_out(place)
    renamed = (earlier.undo_data or {}).get("place") or {}
    return PlaceOut(
        id=renamed.get("id", place_id),
        name=renamed.get("new", name or ""),
        kind=renamed.get("kind", "cupboard"),
        area=renamed.get("area", "kitchen"),
    )


@router.patch("/places/{place_id}")
def rename_place(
    place_id: StoredInt, body: RenamePlace, kitchen: Here, response: Response
) -> PlaceOut:
    """Rename a place and/or mark it Kitchen or Home (`area`). Its kind (and so its rules) stays.
    A name another place of the household has (ignoring case) is a 409 `name_taken`.
    In Recent changes with an Undo (`place_renamed`). Anyone in the household can."""
    earlier = replayed(kitchen)
    if earlier is None:
        lock_db(kitchen.db, kitchen.household)
        earlier = replayed(kitchen)  # two requests with one key at once: look again with the lock
    if earlier is not None:
        return _renamed_before(kitchen, earlier, response, place_id, body.name)
    place = _find_place(kitchen, place_id)
    if body.name is not None:
        for other in places(kitchen.db, kitchen.household_id):
            if other.id != place.id and fold(other.name) == fold(body.name):
                raise name_taken(
                    f"There’s already a place called {other.name}.",
                    place={
                        "id": other.id,
                        "name": other.name,
                        "kind": other.kind,
                        "area": other.area,
                    },
                )
    old = place.name
    old_area = place.area
    new_name = body.name if body.name is not None else old
    new_area = body.area if body.area is not None else old_area
    if old == new_name and old_area == new_area:  # nothing changed: the key is still remembered
        kitchen_changes.key_kept(kitchen)
        earlier = commit(kitchen)
        if earlier is not None:
            return _renamed_before(kitchen, earlier, response, place_id, body.name)
        return _place_out(place)
    place.name = new_name
    place.area = new_area
    kitchen_changes.place_renamed(kitchen, place, old, old_area)
    earlier = commit(kitchen)
    if earlier is not None:
        return _renamed_before(kitchen, earlier, response, place_id, body.name)
    return _place_out(place)


class Order(BaseModel):
    ids: Annotated[list[StoredInt], Field(max_length=200)]


@router.put("/places/order")
def order_places(body: Order, kitchen: Here, response: Response) -> PlacesOut:
    """Put the places in this order: every id of the household's places, once each. Answers
    with the places in their new order. In Recent changes with an Undo (`places_ordered`)
    unless the order is the same."""
    if replayed(kitchen) is not None:
        response.headers["Idempotent-Replayed"] = "true"
        return list_places(kitchen)
    lock_db(kitchen.db, kitchen.household)
    if replayed(kitchen) is not None:  # one key twice at once: look again with the lock
        response.headers["Idempotent-Replayed"] = "true"
        return list_places(kitchen)
    existing = places(kitchen.db, kitchen.household_id)
    if sorted(body.ids) != sorted(p.id for p in existing):
        raise Problem(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "not_all_places",
            "Send every place once, in the order you want.",  # proposed, for cabledrawer
        )
    by_id = {p.id: p for p in existing}
    old = {p.id: p.position for p in existing}
    for position, place_id in enumerate(body.ids):
        by_id[place_id].position = position
    if (
        kitchen_changes.ordered(
            kitchen, "places_ordered", old, {p.id: p.position for p in existing}
        )
        is None
    ):
        kitchen_changes.key_kept(kitchen)  # the same order: the key is still remembered
    if commit(kitchen) is not None:  # lost the race: the places as the first request left them
        response.headers["Idempotent-Replayed"] = "true"
    return list_places(kitchen)


class Removed(BaseModel):
    change: ChangeOut | None


@router.delete("/places/{place_id}")
def remove_place(
    place_id: StoredInt,
    kitchen: Here,
    response: Response,
    move_to: StoredInt | None = None,
) -> Removed:
    """Remove a place, once nothing is in it. With things in it: 409 `place_not_empty`
    (carries `things`, how many); send `move_to` (another place's id) and they go there first.
    The household's last Fridge and last Freezer can't go: 409 `last_of_kind`. Undo (the
    answer's `change`) makes the place again and puts back what moved. Anyone in the
    household can."""
    earlier = replayed(kitchen)
    if earlier is None:
        lock_db(kitchen.db, kitchen.household)
        place = _find_place(kitchen, place_id)
        target = None
        if move_to is not None:
            if move_to == place.id:
                raise Problem(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "same_place",
                    "Pick a different place to move them to.",  # proposed, for cabledrawer
                )
            target = _find_place(kitchen, move_to)
        change = removals.remove_place(kitchen, place, target)
        earlier = commit(kitchen)
        if earlier is None:
            return Removed(change=change_out(kitchen, change))
    response.headers["Idempotent-Replayed"] = "true"
    return Removed(change=change_out(kitchen, earlier))


class ShopsOut(BaseModel):
    shops: list[Ref]


@router.get("/shops")
def list_shops(kitchen: Here) -> ShopsOut:
    rows = kitchen.db.scalars(
        select(Shop)
        .where(Shop.household_id == kitchen.household_id)
        .order_by(Shop.position, Shop.id)
    )
    return ShopsOut(shops=[Ref(id=s.id, name=s.name) for s in rows])


class NewShop(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=60)]

    @field_validator("name")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = clean_name(value)
        if not value:
            raise ValueError(NAME_THE_SHOP)
        return value


@router.post("/shops", status_code=status.HTTP_201_CREATED)
def add_shop(body: NewShop, kitchen: Here, response: Response) -> Ref:
    """ "+ Shop": add a shop by name. A name the household already has (ignoring case) is a 409
    `name_taken` that carries that shop, so the screen just picks it. Under the household's lock,
    so two phones at once can't add one name twice."""
    earlier = replayed(kitchen)
    if earlier is None:
        lock_db(kitchen.db, kitchen.household)
        earlier = replayed(kitchen)  # two requests with one key at once: look again with the lock
    if earlier is not None:
        added = (earlier.undo_data or {}).get("shop") or {}
        response.headers["Idempotent-Replayed"] = "true"
        return Ref(id=added.get("id", 0), name=added.get("new", ""))
    existing = list(
        kitchen.db.scalars(select(Shop).where(Shop.household_id == kitchen.household_id))
    )
    for shop in existing:
        if fold(shop.name) == fold(body.name):
            # Refused and carrying the shop, as "+ Place" and every "+ New" is (BE1, 0.9.5-beta.3):
            # the screen picks the one there is.
            raise name_taken(
                f"There’s already a shop called {shop.name}.",
                shop={"id": shop.id, "name": shop.name},
            )
    shop = Shop(
        household_id=kitchen.household_id,
        name=body.name,
        position=max((s.position for s in existing), default=-1) + 1,
    )
    kitchen.db.add(shop)
    kitchen.db.flush()
    # In Recent changes, with an Undo (F225, cabledrawer 10 Nov).
    kitchen_changes.shop_added(kitchen, shop)
    earlier = commit(kitchen)
    if earlier is not None:
        added = (earlier.undo_data or {}).get("shop") or {}
        response.headers["Idempotent-Replayed"] = "true"
        return Ref(id=added.get("id", 0), name=added.get("new", ""))
    return Ref(id=shop.id, name=shop.name)


class RenameShop(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=60)]

    @field_validator("name")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = clean_name(value)
        if not value:
            raise ValueError(NAME_THE_SHOP)
        return value


def _find_shop(kitchen: Kitchen, shop_id: int) -> Shop:
    shop = kitchen.db.get(Shop, shop_id)
    if shop is None or shop.household_id != kitchen.household_id:
        raise not_found("That shop")
    return shop


def _shop_renamed_before(
    kitchen: Kitchen, earlier: Any, response: Response, shop_id: int, name: str
) -> Ref:
    """The shop an earlier request with this key renamed, as that change stored it; a key kept
    by a save that changed nothing answers the shop as it is now."""
    response.headers["Idempotent-Replayed"] = "true"
    if earlier.kind == "setting_kept":
        shop = _find_shop(kitchen, shop_id)
        return Ref(id=shop.id, name=shop.name)
    renamed = (earlier.undo_data or {}).get("shop") or {}
    return Ref(id=renamed.get("id", shop_id), name=renamed.get("new", name))


@router.patch("/shops/{shop_id}")
def rename_shop(shop_id: StoredInt, body: RenameShop, kitchen: Here, response: Response) -> Ref:
    """Rename a shop. A name another shop has (ignoring case) is a 409 `name_taken` that
    carries that shop. Anyone in the household can."""
    earlier = replayed(kitchen)
    if earlier is None:
        lock_db(kitchen.db, kitchen.household)
        earlier = replayed(kitchen)  # two requests with one key at once: look again with the lock
    if earlier is not None:
        return _shop_renamed_before(kitchen, earlier, response, shop_id, body.name)
    shop = _find_shop(kitchen, shop_id)
    for other in kitchen.db.scalars(select(Shop).where(Shop.household_id == kitchen.household_id)):
        if other.id != shop.id and fold(other.name) == fold(body.name):
            raise name_taken(
                f"There’s already a shop called {other.name}.",
                shop={"id": other.id, "name": other.name},
            )
    old = shop.name
    if old == body.name:  # nothing changed: nothing to list, but the key is remembered
        kitchen_changes.key_kept(kitchen)
        earlier = commit(kitchen)
        if earlier is not None:
            return _shop_renamed_before(kitchen, earlier, response, shop_id, body.name)
        return Ref(id=shop.id, name=shop.name)
    shop.name = body.name
    kitchen_changes.shop_renamed(kitchen, shop, old)
    earlier = commit(kitchen)
    if earlier is not None:
        return _shop_renamed_before(kitchen, earlier, response, shop_id, body.name)
    return Ref(id=shop.id, name=shop.name)


@router.put("/shops/order")
def order_shops(body: Order, kitchen: Here, response: Response) -> ShopsOut:
    """Put the shops in the order you visit them: every id of the household's shops, once
    each. Answers with the shops in their new order. In Recent changes with an Undo
    (`shops_ordered`) unless the order is the same."""
    if replayed(kitchen) is not None:
        response.headers["Idempotent-Replayed"] = "true"
        return list_shops(kitchen)
    lock_db(kitchen.db, kitchen.household)
    if replayed(kitchen) is not None:  # one key twice at once: look again with the lock
        response.headers["Idempotent-Replayed"] = "true"
        return list_shops(kitchen)
    existing = list(
        kitchen.db.scalars(select(Shop).where(Shop.household_id == kitchen.household_id))
    )
    if sorted(body.ids) != sorted(s.id for s in existing):
        raise Problem(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "not_all_shops",
            "Send every shop once, in the order you want.",  # proposed, for cabledrawer
        )
    by_id = {s.id: s for s in existing}
    old = {s.id: s.position for s in existing}
    for position, shop_id in enumerate(body.ids):
        by_id[shop_id].position = position
    if (
        kitchen_changes.ordered(kitchen, "shops_ordered", old, {s.id: s.position for s in existing})
        is None
    ):
        kitchen_changes.key_kept(kitchen)  # the same order: the key is still remembered
    if commit(kitchen) is not None:  # lost the race: the shops as the first request left them
        response.headers["Idempotent-Replayed"] = "true"
    return list_shops(kitchen)


@router.delete("/shops/{shop_id}")
def remove_shop(shop_id: StoredInt, kitchen: Here, response: Response) -> Removed:
    """Remove a shop. Its ingredients, and the lines to buy in it, go to "Any shop". Undo (the
    answer's `change`) makes the shop again and puts them back. Anyone in the household can."""
    earlier = replayed(kitchen)
    if earlier is None:
        lock_db(kitchen.db, kitchen.household)
        change = removals.remove_shop(kitchen, _find_shop(kitchen, shop_id))
        earlier = commit(kitchen)
        if earlier is None:
            return Removed(change=change_out(kitchen, change))
    response.headers["Idempotent-Replayed"] = "true"
    return Removed(change=change_out(kitchen, earlier))


# --- Household --------------------------------------------------------------------------------


class HouseholdOut(BaseModel):
    name: str
    time_zone: str | None
    cup_ml: int | None
    cup_ml_used: int
    pints: Literal["uk", "us"]
    cook_per_step: bool
    # Batch cook (Experimental) is shown; an admin can hide it (0.8 wave 6, B2).
    batch_cook: bool
    undo_days: int
    history_months: int
    use_soon_days: int
    tub_fridge_days: int
    tub_freezer_months: int
    plan_ahead_days: int
    week_starts_on: int
    today: date
    # Full Onboarding (0.9 U2): false until the first admin finishes or skips it after setup.
    onboarding_done: bool
    # How amounts are shown (0.9 U2; cabledrawer 12 Nov): as written, or grams and ml. Stored
    # only for now: nothing on screen converts yet.
    amounts_shown: Literal["as_written", "metric"]


class FromBrowser(BaseModel):
    """What the admin's browser says, sent once after sign-in (never location)."""

    time_zone: Annotated[str, Field(min_length=1, max_length=64)] | None = None
    cup_ml: Literal[240, 250] | None = None

    @field_validator("time_zone")
    @classmethod
    def _zone(cls, value: str | None) -> str | None:
        if value is not None and not valid_time_zone(value):
            raise ValueError("That isn’t a time zone Mealwright knows.")
        return value


def _household(kitchen: Here) -> HouseholdOut:
    household = kitchen.household
    return HouseholdOut(
        name=household.name,
        time_zone=household.time_zone,
        cup_ml=household.cup_ml,
        cup_ml_used=cup_ml(household),
        pints=household_pints(household.pints),
        cook_per_step=household.cook_per_step,
        batch_cook=not household.batch_cook_hidden,
        undo_days=UNDO_DAYS,  # fixed (D4, CL9)
        history_months=household.history_months,
        use_soon_days=household.use_soon_days,
        tub_fridge_days=household.tub_fridge_days,
        tub_freezer_months=household.tub_freezer_months,
        plan_ahead_days=household.plan_ahead_days,
        week_starts_on=household.week_starts_on,
        today=today(household),
        onboarding_done=household.onboarding_done,
        amounts_shown=amounts_shown(household.amounts_shown),
    )


@router.get("/household")
def get_household(kitchen: Here) -> HouseholdOut:
    return _household(kitchen)


class HouseholdChange(BaseModel):
    """A setting changed on purpose. Only what is sent changes. The pint is for admins only;
    `cook_per_step` may be changed by any signed-in person of the household."""

    # Which pint a recipe's "pint" is: "uk" (568 ml) or "us" (473 ml) (0.6; proposed, for
    # cabledrawer).
    pints: Literal["uk", "us"] | None = None
    # Cook mode's per-step ingredients (Experimental; 0.7 K4, cabledrawer 1 Nov). Proposed, for
    # cabledrawer: any signed-in person of the household may change this one (it changes only what
    # Cook mode shows), while `pints` stays admins only.
    cook_per_step: StrictBool | None = None
    # Batch cook (Experimental; 0.8 wave 6, B2): shown (true) or hidden (false). Admins only: it
    # takes the sidebar entry and the Plan tab away from everyone, and its suggestions are refused.
    batch_cook: StrictBool | None = None
    # The household's name (0.9 A1, Settings › People). Admins only.
    name: Annotated[str, Field(min_length=1, max_length=100)] | None = None
    # Onboarding finished or skipped (0.9 U2). Admins only, and only ever true: it never opens
    # again. Not in Recent changes: there is nothing to undo.
    onboarding_done: Literal[True] | None = None
    # How amounts are shown (0.9 U2; cabledrawer 12 Nov): admins only, like the pint.
    amounts_shown: Literal["as_written", "metric"] | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = clean_name(value)
        if not value:
            raise ValueError("Type the household’s name.")  # proposed, for cabledrawer
        return value


@router.patch("/household")
def change_household(body: HouseholdChange, kitchen: Here, response: Response) -> HouseholdOut:
    """Changes the signed-in person's own household's settings: the pint (`pints`, admins
    only), Cook mode's per-step ingredients (`cook_per_step`, any person of the household) and
    whether Batch cook is shown (`batch_cook`, admins only), the household's name (`name`,
    admins only), how amounts are shown (`amounts_shown`, admins only) and onboarding as
    finished (`onboarding_done`, admins only, only ever true).
    Answers with the settings as stored."""
    if (
        body.pints is not None
        or body.batch_cook is not None
        or body.name is not None
        or body.onboarding_done is not None
        or body.amounts_shown is not None
    ):
        kitchen.admin_only(Action.HOUSEHOLD_SETTINGS)
    # One key twice at once: the second waits, then sees it. A retry of a used key changes
    # nothing and answers the settings as stored (RF5, cabledrawer 11 Nov).
    lock_db(kitchen.db, kitchen.household)
    if replayed(kitchen) is not None:
        response.headers["Idempotent-Replayed"] = "true"
        return _household(kitchen)
    household = kitchen.household
    key = kitchen.idempotency_key
    kitchen.key_once = True  # the first change recorded takes the key, the others carry none
    made = False
    if body.pints is not None and household.pints != body.pints:
        old, household.pints = household.pints, body.pints
        kitchen_changes.pints_changed(kitchen, old, body.pints)
        made = True
    if body.cook_per_step is not None and household.cook_per_step != body.cook_per_step:
        household.cook_per_step = body.cook_per_step
        kitchen_changes.cook_step_changed(kitchen, body.cook_per_step)
        made = True
    if body.batch_cook is not None and household.batch_cook_hidden == body.batch_cook:
        household.batch_cook_hidden = not body.batch_cook
        kitchen_changes.batch_cook_switch(kitchen, body.batch_cook)
        made = True
    if body.name is not None and household.name != body.name:
        old_name, household.name = household.name, body.name
        kitchen_changes.household_renamed(kitchen, old_name, body.name)
        made = True
    if body.amounts_shown is not None and household.amounts_shown != body.amounts_shown:
        old_shown, household.amounts_shown = household.amounts_shown, body.amounts_shown
        kitchen_changes.amounts_shown_changed(kitchen, old_shown, body.amounts_shown)
        made = True
    if body.onboarding_done:
        household.onboarding_done = True
    kitchen.key_once = False
    kitchen.idempotency_key = key  # for commit(), if it loses a race
    if not made:  # nothing changed: the key is still remembered
        kitchen_changes.key_kept(kitchen)
    if commit(kitchen) is not None:  # lost the race: the settings as the first request left them
        response.headers["Idempotent-Replayed"] = "true"
    return _household(kitchen)


# --- The household's kitchen, for Batch cook (Experimental; 0.8 wave 6, B1) -----------------------

MOST_HOB_RINGS = 12
MOST_PRESSURE_COOKERS = 6


class KitchenOut(BaseModel):
    """The equipment Batch cook plans around. `asked` is false until the household has saved it
    once (Batch cook asks on first use); the first values are the usual ones, not an answer."""

    hob_rings: int
    pressure_cookers: int
    oven: bool
    asked: bool


class KitchenChange(BaseModel):
    """Only what is sent changes. Any save counts as asking: `asked` becomes true."""

    hob_rings: Annotated[int, Field(ge=1, le=MOST_HOB_RINGS)] | None = None
    pressure_cookers: Annotated[int, Field(ge=0, le=MOST_PRESSURE_COOKERS)] | None = None
    oven: StrictBool | None = None


def _kitchen_out(kitchen: Here) -> KitchenOut:
    household = kitchen.household
    return KitchenOut(
        hob_rings=household.kitchen_hob_rings,
        pressure_cookers=household.kitchen_pressure_cookers,
        oven=household.kitchen_oven,
        asked=household.kitchen_asked,
    )


def _equipment(kitchen: Here) -> dict[str, int | bool]:
    household = kitchen.household
    return {
        "hob_rings": household.kitchen_hob_rings,
        "pressure_cookers": household.kitchen_pressure_cookers,
        "oven": household.kitchen_oven,
    }


@router.get("/household/kitchen")
def get_kitchen(kitchen: Here) -> KitchenOut:
    """The household's hob rings, pressure cookers and oven, and whether it was asked yet."""
    return _kitchen_out(kitchen)


@router.patch("/household/kitchen")
def change_kitchen(body: KitchenChange, kitchen: Here, response: Response) -> KitchenOut:
    """Saves the kitchen's equipment (Your kitchen, or Settings, Kitchen). Any signed-in person
    of the household may: like Cook mode's per-step switch, it changes only what Batch cook
    plans. Answers with the kitchen as stored."""
    # Any person may (proposed, for cabledrawer; kept out of the docstring, which is the public
    # API).
    lock_db(kitchen.db, kitchen.household)  # one key twice at once: the second waits, then sees it
    household = kitchen.household
    if replayed(kitchen) is not None:  # a retry of a used key: change nothing, answer as stored
        response.headers["Idempotent-Replayed"] = "true"
        return _kitchen_out(kitchen)
    before = _equipment(kitchen)
    if body.hob_rings is not None:
        household.kitchen_hob_rings = body.hob_rings
    if body.pressure_cookers is not None:
        household.kitchen_pressure_cookers = body.pressure_cookers
    if body.oven is not None:
        household.kitchen_oven = body.oven
    household.kitchen_asked = True
    # In Recent changes with an Undo (`kitchen_changed`), when a number or the oven changed;
    # a save that changed nothing still remembers its key.
    if kitchen_changes.kitchen_equipment(kitchen, before, _equipment(kitchen)) is None:
        kitchen_changes.key_kept(kitchen)
    if commit(kitchen) is not None:  # lost the race: the kitchen as the first request left it
        response.headers["Idempotent-Replayed"] = "true"
    return _kitchen_out(kitchen)


@router.post("/household/fill-from-browser")
def fill_in_from_browser(body: FromBrowser, kitchen: Here) -> HouseholdOut:
    """Admins only. The web app calls this after sign-in with the browser's time zone and
    cup size. Each is stored only while the household has none: once set, it's never
    changed silently (an admin opening the app from abroad changes nothing). Changing them
    on purpose comes with Settings (0.8). Answers with the settings as stored."""
    kitchen.admin_only(Action.HOUSEHOLD_SETTINGS)
    household = kitchen.household
    if household.time_zone is None and body.time_zone is not None:
        household.time_zone = body.time_zone
    if household.cup_ml is None and body.cup_ml is not None:
        household.cup_ml = body.cup_ml
    kitchen.db.commit()
    return _household(kitchen)


# --- Units and remembered conversions -----------------------------------------------------------


class UnitOut(BaseModel):
    unit: str
    kind: Literal["weight", "volume", "count"]
    amount: float  # in g, ml or items


class UnitsOut(BaseModel):
    units: list[UnitOut]


@router.get("/units")
def list_units(kitchen: Here) -> UnitsOut:
    """The units Mealwright understands, with the household's own cup size."""
    cup = cup_ml(kitchen.household)
    found = [
        UnitOut(unit=u, kind="weight", amount=float(v)) for u, v in amounts.WEIGHT_UNITS.items()
    ]
    found += [
        UnitOut(unit=u, kind="volume", amount=float(v)) for u, v in amounts.VOLUME_UNITS.items()
    ]
    found.append(UnitOut(unit="cup", kind="volume", amount=float(cup)))
    found.append(UnitOut(unit="count", kind="count", amount=1.0))
    return UnitsOut(units=found)


class RememberedOut(BaseModel):
    id: int
    food: Ref
    kind: Literal["weight_per_ml", "item_weight"]
    display: str  # "1 cup = 200 g"
    answered_by: str
    answered_at: Moment


class ConversionsOut(BaseModel):
    conversions: list[RememberedOut]


@router.get("/conversions")
def list_conversions(kitchen: Here) -> ConversionsOut:
    """The household's remembered "ask once" answers (Settings › Amounts, 0.8)."""
    cup = cup_ml(kitchen.household)
    rows = kitchen.db.execute(
        select(FoodConversion, Food)
        .join(Food, Food.id == FoodConversion.food_id)
        .where(
            FoodConversion.household_id == kitchen.household_id,
            Food.removed_at.is_(None),
            Food.merged_into_id.is_(None),
        )
        .order_by(func.lower(Food.name), FoodConversion.kind)
    ).all()
    result = []
    for row, food in rows:
        if row.kind == "weight_per_ml":
            grams = amounts.exact_text(row.value_milli * cup, "weight")
            display = f"1{amounts.NBSP}cup = {grams}"
        else:
            display = f"1 = {amounts.exact_text(row.value_milli, 'weight')}"
        result.append(
            RememberedOut(
                id=row.id,
                food=Ref(id=food.id, name=food.name),
                kind=row.kind,  # type: ignore[arg-type]
                display=display,
                answered_by=row.answered_by_name,
                answered_at=row.answered_at,
            )
        )
    return ConversionsOut(conversions=result)


class Forgotten(BaseModel):
    change: ChangeOut | None


@router.delete("/conversions/{conversion_id}")
def forget_conversion(conversion_id: StoredInt, kitchen: Here, response: Response) -> Forgotten:
    """Forget a remembered answer: the table is used again, or the question asked again."""
    earlier = replayed(kitchen)
    if earlier is None:
        row = kitchen.db.get(FoodConversion, conversion_id)
        if row is None or row.household_id != kitchen.household_id:
            raise not_found("That answer")
        food = find(kitchen, row.food_id)
        what = (
            f"weight of 1{amounts.NBSP}cup of" if row.kind == "weight_per_ml" else "weight of one"
        )
        with FoodEdit(kitchen, [food.id]) as edit:
            kitchen.db.delete(row)
        change = edit.record("food_edited", f"Forgot your {what} {food.name}", food.id)
        earlier = commit(kitchen)
        if earlier is None:
            return Forgotten(change=change_out(kitchen, change))
    response.headers["Idempotent-Replayed"] = "true"
    return Forgotten(change=change_out(kitchen, earlier))
