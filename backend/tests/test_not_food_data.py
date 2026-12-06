"""0.10.0 data (things that aren't food, cabledrawer 4 and 5 Dec): the migration both ways, the
five new aisles, `not_food` on ingredients, `area` on places, the export, the old 0.9.5
database, and a not-food tick (L-16) from the shopping-list sync."""

import io
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select
from sync_kit import API, PHONE_A, S0, action, changes, db, food, new_id, ok, s0, send
from upgrade_kit import copy_of, upgrade_copy

from mealwright import export, migrate
from mealwright.aisles import AISLE_KEYS, AISLE_LABELS
from mealwright.db import make_engine
from mealwright.models import Food, Place

BEFORE = "e5b9c3a7d1f2"
THIS = "a8c2e6f0b413"
NEW = ["cleaning", "toiletries", "baby", "health", "pets"]


def _columns(engine: Any, table: str) -> set[str]:
    return {c["name"] for c in inspect(engine).get_columns(table)}


# --- The migration -----------------------------------------------------------------------------


def _orders(engine: Any) -> dict[str, Any]:
    with engine.connect() as connection:
        rows = connection.exec_driver_sql("SELECT name, aisle_order FROM shop").all()
    return {name: (json.loads(order) if order else None) for name, order in rows}


def test_the_columns_and_the_shop_orders_come_and_go(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'old.db'}")
    migrate.upgrade(engine, BEFORE)
    assert "not_food" not in _columns(engine, "food") and "area" not in _columns(engine, "place")
    orders = {
        "Plain": None,
        "Usual": ["dairy", "household", "other"],
        "Moved": ["household", "veg_fruit", "other", "dairy"],
        "Half": ["household", "pets", "dairy", "cleaning"],
        "NoHousehold": ["other", "dairy"],
        "NoOther": ["dairy"],
        "Empty": [],
    }
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO household (id, name, created_at) VALUES (1, 'Home', '2026-10-01')"
        )
        connection.exec_driver_sql(
            "INSERT INTO place (id, household_id, name, kind, position, created_at)"
            " VALUES (1, 1, 'Fridge', 'fridge', 0, '2026-10-01')"
        )
        connection.exec_driver_sql(
            "INSERT INTO food (id, household_id, name, counted_as, staple, version, created_at)"
            " VALUES (1, 1, 'Milk', 'volume', 0, 0, '2026-10-01')"
        )
        for number, (name, order) in enumerate(orders.items(), start=1):
            connection.exec_driver_sql(
                "INSERT INTO shop (id, household_id, name, position, aisle_order, created_at)"
                " VALUES (?, 1, ?, ?, ?, '2026-10-01')",
                (number, name, number, json.dumps(order) if order is not None else None),
            )
    migrate.upgrade(engine, THIS)
    with engine.connect() as connection:
        assert connection.exec_driver_sql("SELECT not_food FROM food").scalars().all() == [0]
        assert connection.exec_driver_sql("SELECT area FROM place").scalars().all() == ["kitchen"]
        with pytest.raises(Exception, match=r"CHECK|area_known"):
            connection.exec_driver_sql("UPDATE place SET area = 'garage'")
    after = _orders(engine)
    assert after["Plain"] is None  # a shop on the default order has nothing to change
    assert after["Usual"] == ["dairy", "household", *NEW, "other"]
    assert after["Moved"] == ["household", *NEW, "veg_fruit", "other", "dairy"]
    # Keys already there are not doubled; the missing ones follow Household.
    assert after["Half"] == [
        "household",
        "toiletries",
        "baby",
        "health",
        "pets",
        "dairy",
        "cleaning",
    ]
    assert after["NoHousehold"] == [*["other"][:0], *NEW, "other", "dairy"]  # just before Other
    assert after["NoOther"] == ["dairy", *NEW]
    assert after["Empty"] == NEW
    for order in after.values():
        assert order is None or len(order) == len(set(order))

    with engine.begin() as connection:  # a food in a new aisle, one in an old aisle, one in none
        for number, aisle in ((2, "pets"), (3, "dairy"), (4, None), (5, "cleaning")):
            connection.exec_driver_sql(
                "INSERT INTO food (id, household_id, name, counted_as, staple, version, created_at,"
                " aisle) VALUES (?, 1, ?, 'volume', 0, 0, '2026-10-01', ?)",
                (number, f"F{number}", aisle),
            )
    migrate.downgrade(engine, BEFORE)
    with engine.connect() as connection:
        aisles = connection.exec_driver_sql("SELECT aisle FROM food ORDER BY id").scalars().all()
    assert aisles == [None, "household", "dairy", None, "household"]
    assert "not_food" not in _columns(engine, "food") and "area" not in _columns(engine, "place")
    back = _orders(engine)
    # Exactly the five keys come out. (A key that was there already goes too: that is the
    # downgrade's rule, and "Half" shows it.)
    assert back["Usual"] == orders["Usual"] and back["Moved"] == orders["Moved"]
    assert back["Half"] == ["household", "dairy"]
    assert back["NoHousehold"] == orders["NoHousehold"] and back["NoOther"] == orders["NoOther"]
    assert back["Plain"] is None and back["Empty"] == []
    with engine.connect() as connection:  # the rows themselves stay
        assert connection.exec_driver_sql("SELECT name FROM food").scalars().all() == [
            "Milk",
            "F2",
            "F3",
            "F4",
            "F5",
        ]
    migrate.upgrade(engine, THIS)
    assert "area" in _columns(engine, "place")


def test_an_aisle_order_that_is_not_a_readable_list_is_left_alone(tmp_path: Path) -> None:
    """Release 0.10.0 security pass L1: a hand-made database whose shop order isn't JSON, or is
    nested past what Python reads, no longer stops the upgrade; that row is left as it is."""
    engine = make_engine(f"sqlite:///{tmp_path / 'odd.db'}")
    migrate.upgrade(engine, BEFORE)
    odd = {"Broken": "not json [", "Deep": "[" * 100_000 + "]" * 100_000, "Usual": '["household"]'}
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "INSERT INTO household (id, name, created_at) VALUES (1, 'Home', '2026-10-01')"
        )
        for number, (name, raw) in enumerate(odd.items(), start=1):
            connection.exec_driver_sql(
                "INSERT INTO shop (id, household_id, name, position, aisle_order, created_at)"
                " VALUES (?, 1, ?, ?, ?, '2026-10-01')",
                (number, name, number, raw),
            )
    migrate.upgrade(engine, THIS)
    with engine.connect() as connection:
        rows = dict(connection.exec_driver_sql("SELECT name, aisle_order FROM shop").all())
    assert rows["Broken"] == odd["Broken"] and rows["Deep"] == odd["Deep"]
    assert json.loads(rows["Usual"]) == ["household", *NEW]


def test_the_new_columns_match_the_models(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{tmp_path / 'new.db'}")
    migrate.upgrade(engine)
    food_column = next(c for c in inspect(engine).get_columns("food") if c["name"] == "not_food")
    place_column = next(c for c in inspect(engine).get_columns("place") if c["name"] == "area")
    assert food_column["nullable"] is False and place_column["nullable"] is False


# --- Aisles -------------------------------------------------------------------------------------


def test_the_five_new_aisles_come_straight_after_household_before_other() -> None:
    keys = list(AISLE_KEYS)
    assert keys[keys.index("household") + 1 : keys.index("other")] == NEW
    assert keys[-1] == "other" and len(keys) == 16
    assert [AISLE_LABELS[k] for k in NEW] == ["Cleaning", "Toiletries", "Baby", "Health", "Pets"]


def test_an_ingredient_can_be_put_in_a_new_aisle_and_shopping_orders_it(
    kitchen: TestClient,
) -> None:
    made = food(kitchen, "Bin bags", counted_as="count", aisle="cleaning")
    assert made["aisle"] == "cleaning" and made["aisle_name"] == "Cleaning"
    patched = ok(kitchen.patch(f"{API}/foods/{made['id']}", json={"aisle": "pets"}))
    assert patched["food"]["aisle_name"] == "Pets"
    refused = kitchen.post(f"{API}/foods", json={"name": "X", "aisle": "garden"})
    assert refused.status_code == 422


# --- The API ------------------------------------------------------------------------------------


def test_not_food_is_read_created_and_changed_with_an_undo(kitchen: TestClient) -> None:
    plain = food(kitchen, "Rice")
    assert plain["not_food"] is False
    roll = food(kitchen, "Kitchen roll", counted_as="count", not_food=True)
    assert roll["not_food"] is True
    listed = ok(kitchen.get(f"{API}/foods"))["foods"]
    assert {row["name"]: row["not_food"] for row in listed}["Kitchen roll"] is True
    changed = ok(kitchen.patch(f"{API}/foods/{plain['id']}", json={"not_food": True}))
    assert changed["food"]["not_food"] is True
    assert changed["change"]["summary"] == "Rice is now marked as not an ingredient"
    assert (
        ok(kitchen.patch(f"{API}/foods/{plain['id']}", json={"not_food": True})).get("change")
        is None
    )  # already so: nothing recorded
    ok(kitchen.post(f"{API}/changes/{changed['change']['id']}/undo"))
    assert ok(kitchen.get(f"{API}/foods/{plain['id']}"))["not_food"] is False


def test_a_place_has_an_area_that_can_be_chosen_changed_and_undone(kitchen: TestClient) -> None:
    listed = ok(kitchen.get(f"{API}/places"))["places"]
    assert {p["area"] for p in listed} == {"kitchen"}
    bathroom = ok(
        kitchen.post(
            f"{API}/places", json={"name": "Bathroom", "kind": "cupboard", "area": "home"}
        ),
        201,
    )
    assert bathroom["area"] == "home"
    garage = ok(kitchen.post(f"{API}/places", json={"name": "Garage", "kind": "cupboard"}), 201)
    assert garage["area"] == "kitchen"  # the default
    assert (
        kitchen.post(
            f"{API}/places", json={"name": "Shed", "kind": "cupboard", "area": "roof"}
        ).status_code
        == 422
    )
    moved = ok(kitchen.patch(f"{API}/places/{garage['id']}", json={"area": "home"}))
    assert (moved["name"], moved["area"]) == ("Garage", "home")
    assert kitchen.patch(f"{API}/places/{garage['id']}", json={}).status_code == 422
    both = ok(
        kitchen.patch(f"{API}/places/{garage['id']}", json={"name": "Shed", "area": "kitchen"})
    )
    assert (both["name"], both["area"]) == ("Shed", "kitchen")
    changes_list = ok(kitchen.get(f"{API}/changes"))["changes"]
    area_change = next(c for c in changes_list if c["summary"] == "Marked the place Garage as Home")
    assert area_change["kind"] == "place_renamed"
    # The newest change (renamed to Shed and back to Kitchen) undoes first, then the area one.
    newest = changes_list[0]
    ok(kitchen.post(f"{API}/changes/{newest['id']}/undo"))
    assert {p["name"]: p["area"] for p in ok(kitchen.get(f"{API}/places"))["places"]}[
        "Garage"
    ] == "home"
    ok(kitchen.post(f"{API}/changes/{area_change['id']}/undo"))
    assert {p["name"]: p["area"] for p in ok(kitchen.get(f"{API}/places"))["places"]}[
        "Garage"
    ] == "kitchen"


def test_a_place_that_is_marked_the_same_records_nothing(kitchen: TestClient) -> None:
    fridge = ok(kitchen.get(f"{API}/places"))["places"][0]
    before = len(ok(kitchen.get(f"{API}/changes"))["changes"])
    ok(kitchen.patch(f"{API}/places/{fridge['id']}", json={"area": "kitchen"}))
    assert len(ok(kitchen.get(f"{API}/changes"))["changes"]) == before


# --- Export -------------------------------------------------------------------------------------


def test_the_export_carries_not_food_and_area(kitchen: TestClient) -> None:
    food(kitchen, "Soap", counted_as="count", not_food=True)
    ok(
        kitchen.post(
            f"{API}/places", json={"name": "Bathroom", "kind": "cupboard", "area": "home"}
        ),
        201,
    )
    response = kitchen.get("/api/v1/your-data/export")
    doc, _ = export.read(io.BytesIO(response.content))
    foods = {row["name"]: row for row in doc["tables"]["food"]}
    assert foods["Soap"]["not_food"] is True
    places = {row["name"]: row["area"] for row in doc["tables"]["place"]}
    assert places["Bathroom"] == "home" and places["Fridge"] == "kitchen"


# --- The saved 0.9.5 database ------------------------------------------------------------------


def _rows(path: Path, sql: str) -> list[tuple[Any, ...]]:
    import sqlite3

    with sqlite3.connect(path) as connection:
        return connection.execute(sql).fetchall()


def test_the_saved_095_database_holds_what_the_upgrade_test_needs(tmp_path: Path) -> None:
    path = copy_of("v0.9.5", tmp_path)
    names = {row[0] for row in _rows(path, "SELECT name FROM food")}
    assert {"sugar", "tea"} <= names  # from the Household starter pack
    orders = [row[0] for row in _rows(path, "SELECT aisle_order FROM shop") if row[0]]
    assert len(orders) == 1 and "household" in json.loads(orders[0])


def test_upgrading_the_095_database_adds_the_aisles_and_leaves_the_rest(tmp_path: Path) -> None:
    before_path = copy_of("v0.9.5", tmp_path / "before")
    foods_before = _rows(before_path, "SELECT * FROM food ORDER BY id")
    shops_before = {
        row[0]: row[1] for row in _rows(before_path, "SELECT name, aisle_order FROM shop")
    }
    path = upgrade_copy("v0.9.5", tmp_path / "after")
    # Every place is Kitchen; no food is flagged (the Household pack stays food).
    assert {row[0] for row in _rows(path, "SELECT area FROM place")} == {"kitchen"}
    assert {row[0] for row in _rows(path, "SELECT not_food FROM food")} == {0}
    # Every old food column is as it was.
    columns_before = [c[1] for c in _rows(before_path, "PRAGMA table_info(food)")]
    picks = ", ".join(columns_before)
    assert _rows(path, f"SELECT {picks} FROM food ORDER BY id") == foods_before  # noqa: S608
    shops_after = {row[0]: row[1] for row in _rows(path, "SELECT name, aisle_order FROM shop")}
    assert shops_after["Corner shop"] is None and shops_before["Corner shop"] is None
    assert json.loads(shops_before["Big supermarket"]) == [
        "dairy",
        "veg_fruit",
        "household",
        "other",
    ]
    assert json.loads(shops_after["Big supermarket"]) == [
        "dairy",
        "veg_fruit",
        "household",
        *NEW,
        "other",
    ]
    # Every other table and column is the same (the generic comparison in test_upgrade_from_tags
    # does this for each release; here it is the one that matters for this migration).


# --- Sync: Not food on a new ingredient and a not-food tick (L-16) ------------------------------


def _home_place(client: TestClient, name: str = "Bathroom") -> int:
    return int(
        ok(
            client.post(f"{API}/places", json={"name": name, "kind": "cupboard", "area": "home"}),
            201,
        )["id"]
    )


def _food_named(client: TestClient, name: str) -> Food:
    with db(client) as session:
        row = session.scalars(select(Food).where(Food.name == name)).one()
        session.expunge(row)
        return row


def _stock(client: TestClient, food_id: int) -> list[tuple[str, int]]:
    from mealwright.models import StockLot

    with db(client) as session:
        names = {p.id: p.name for p in session.scalars(select(Place))}
        rows = session.scalars(select(StockLot).where(StockLot.food_id == food_id)).all()
        return [(names[r.place_id], r.amount_milli // 1000) for r in rows if r.amount_milli > 0]


def _add_new(s: S0, name: str, **new_food: Any) -> str:
    item_id = new_id()
    answer = send(
        s.kitchen,
        action(
            "add",
            s.c0,
            list_id=s.main,
            item_id=item_id,
            new_food={"name": name, "counted_as": "count", **new_food},
            amount=2,
        ),
    )
    assert answer["results"][0]["status"] in ("applied", "merged"), answer["results"][0]
    return item_id


def test_sy74_a_new_food_action_with_not_food_makes_a_not_food_item(kitchen: TestClient) -> None:
    s = s0(kitchen)
    _add_new(s, "Dishwasher tablets", not_food=True)
    _add_new(s, "Parsley")  # an older phone leaves the field out: food
    _add_new(s, "Salt substitute", not_food=False)
    assert _food_named(kitchen, "Dishwasher tablets").not_food is True
    assert _food_named(kitchen, "Parsley").not_food is False
    assert _food_named(kitchen, "Salt substitute").not_food is False


def test_sy75_a_new_food_action_refuses_a_not_food_that_is_not_true_or_false(
    kitchen: TestClient,
) -> None:
    s = s0(kitchen)
    body = {
        "protocol": 1,
        "device_id": PHONE_A,
        "login_id": 1,
        "since": 0,
        "sent_at": "2026-12-05T10:00:00+00:00",
        "actions": [
            action(
                "add",
                list_id=s.main,
                item_id="00000000-0000-4000-8000-000000000001",
                new_food={"name": "Foil", "counted_as": "count", "not_food": "maybe"},
            )
        ],
    }
    answer = ok(kitchen.post(f"{API}/shopping/actions", json=body))
    assert answer["results"][0]["status"] == "refused"
    with db(kitchen) as session:
        assert session.scalars(select(Food).where(Food.name == "Foil")).first() is None


def test_sy76_an_existing_name_keeps_its_own_not_food(kitchen: TestClient) -> None:
    s = s0(kitchen)
    _add_new(s, "Onions", not_food=True)  # the name is taken: the action's switch is ignored
    assert _food_named(kitchen, "Onions").not_food is False


def test_sy77_a_counted_not_food_tick_puts_stock_in_its_usual_home_place(
    kitchen: TestClient,
) -> None:
    s = s0(kitchen)
    bathroom = _home_place(kitchen)
    roll = food(kitchen, "Toilet roll", counted_as="count", not_food=True, place_id=bathroom)
    item_id = "11111111-1111-4111-8111-111111111111"
    send(
        kitchen,
        action("add", list_id=s.main, item_id=item_id, food_id=roll["id"], amount=4),
    )
    s.c0 = int(changes(kitchen)["cursor"])
    answer = send(kitchen, action("tick", s.c0, item_id=item_id))
    assert answer["results"][0]["status"] == "applied"
    assert _stock(kitchen, roll["id"]) == [("Bathroom", 4)]


def test_sy78_a_not_food_item_made_offline_then_ticked_goes_to_its_place(
    kitchen: TestClient,
) -> None:
    """The phone's queue: add (with new_food) and tick together, then the place is chosen."""
    s = s0(kitchen)
    item_id = _add_new(s, "Bin bags", not_food=True)
    bathroom = _home_place(kitchen, "Under the sink")
    bags = _food_named(kitchen, "Bin bags")
    ok(kitchen.patch(f"{API}/foods/{bags.id}", json={"place_id": bathroom}))
    s.c0 = int(changes(kitchen)["cursor"])
    assert send(kitchen, action("tick", s.c0, item_id=item_id))["results"][0]["status"] == "applied"
    assert _stock(kitchen, bags.id) == [("Under the sink", 2)]


def test_sy79_a_staple_not_food_tick_records_the_tick_with_no_stock(kitchen: TestClient) -> None:
    s = s0(kitchen)
    bathroom = _home_place(kitchen)
    soap = food(kitchen, "Hand soap", not_food=True, staple=True, place_id=bathroom)
    item_id = "22222222-2222-4222-8222-222222222222"
    send(kitchen, action("add", list_id=s.main, item_id=item_id, food_id=soap["id"]))
    s.c0 = int(changes(kitchen)["cursor"])
    result = send(kitchen, action("tick", s.c0, item_id=item_id))["results"][0]
    assert result["status"] == "applied"
    assert _stock(kitchen, soap["id"]) == []
    row = next(r for r in changes(kitchen)["items"] if r["id"] == item_id)
    assert [t["standing"] for t in row["ticks"]] == [True] and row["ticks"][0]["bought"] is None
