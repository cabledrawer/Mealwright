# ruff: noqa: F811  (the fixtures come from test_recipe_import.py and are used by name)
"""Drafts: an import left unfinished, kept for 15 days (spec section 6, "Drafts (cabledrawer 21
Oct)",
"Drafts: how long they last (cabledrawer 22 Oct, question 8)" and "Size limits (cabledrawer 22 Oct,
question 9)"). The web is faked as in test_recipe_import.py: no test goes online.

Every test here fails without the behaviour it names; the revert proofs are in the pull
request."""

import logging
from datetime import timedelta
from typing import Any

import photo_kit as kit
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sync_kit import food as make_food
from sync_kit import ok, person
from test_recipe_import import (  # noqa: F401
    LINK,
    PASTED,
    Web,
    counts,
    cupboard,
    links_on,
    pantry,
    review,
    save,
    switch,
    to_save,
    web,
)

from mealwright import jobs, photos
from mealwright.auth import hash_password
from mealwright.db import Base
from mealwright.drafts import PHOTO_GONE, TOO_MANY, purge
from mealwright.household import add_default_places
from mealwright.models import (
    Change,
    Food,
    Household,
    ImportDraft,
    Login,
    Recipe,
    RecipePhoto,
    utcnow,
)
from mealwright.outbound import Connection
from mealwright.recipes import delete_photo

API = "/api/v1"
ANY_PHOTO = {
    "id": 1,
    "width": 10,
    "height": 10,
    "url": "/x",
    "list_width": 5,
    "list_height": 5,
    "list_url": "/y",
}
NEIGHBOUR = {"username": "neighbour", "password": "next door's own password"}


def db(client: TestClient) -> Any:
    return client.app.state.sessionmaker()  # type: ignore[attr-defined]


def keep(
    client: TestClient,
    shown: dict[str, Any],
    text_: str = PASTED,
    choices: dict[str, Any] | None = None,
    key: str | None = None,
) -> Any:
    body = {"text": text_, "review": shown, "choices": choices or {}}
    headers = {"Idempotency-Key": key} if key else {}
    return client.post(f"{API}/recipes/drafts", json=body, headers=headers)


def kept(client: TestClient, shown: dict[str, Any], **more: Any) -> dict[str, Any]:
    found: dict[str, Any] = ok(keep(client, shown, **more), 201)
    return found


def put(client: TestClient, draft_id: int, shown: dict[str, Any], **more: Any) -> Any:
    body = {
        "text": more.get("text_", PASTED),
        "review": shown,
        "choices": more.get("choices") or {},
    }
    return client.put(f"{API}/recipes/drafts/{draft_id}", json=body)


def listed(client: TestClient) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = ok(client.get(f"{API}/recipes/drafts"))["drafts"]
    return found


def age(client: TestClient, draft_id: int, **by: float) -> None:
    """Make the draft's last change that long ago."""
    with db(client) as session:
        session.execute(
            update(ImportDraft)
            .where(ImportDraft.id == draft_id)
            .values(updated_at=utcnow() - timedelta(**by))
        )
        session.commit()


_KEYS: dict[int, tuple[int, str]] = {}


@pytest.fixture(autouse=True)
def _forget_keys() -> None:
    _KEYS.clear()


def photo_files(client: TestClient, photo_id: int) -> tuple[bool, bool]:
    """Whether the photo's large and list files are on the disk. Asked while its record is
    there, it remembers which files they are, so that after the record is gone it still checks
    the files themselves, not just the record."""
    with db(client) as session:
        photo = session.get(RecipePhoto, photo_id)
        if photo is not None:
            _KEYS[photo_id] = (photo.household_id, photo.file_key)
        if photo_id not in _KEYS:
            raise AssertionError("ask about the photo while it is still there, first")
        household_id, key = _KEYS[photo_id]
        large, small = photos.paths(photos.store_of(session), household_id, key)
        return (large.is_file(), small.is_file())


def draft_photo(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """A link import with a downloaded photo, kept as a draft. Returns (draft, review)."""
    shown = review(client, LINK)
    assert shown["photo"]["state"] == "downloaded"
    return kept(client, shown, text_=LINK), shown


@pytest.fixture
def photos_on(links_on: TestClient, web: Web) -> TestClient:
    switch(links_on, Connection.RECIPE_PHOTOS)
    web.photo = kit.jpeg(1200, 900)
    return links_on


def choices_for(shown: dict[str, Any], places: int) -> dict[str, Any]:
    """Every kind of choice: Same as…, New ingredient, Treat as staple."""
    onion = shown["lines"][2]
    return {
        "name": "My sambar",
        "serves": "6",
        "minutes": "45",
        "lines": {
            "2": {"kind": "ingredient", "food": onion["food"], "learn": True},
            "3": {"kind": "new", "name": "Asafoetida", "counted_as": "volume", "place_id": places},
            "4": {"kind": "staple", "name": "Curry leaves", "counted_as": "count"},
        },
    }


# --- Keeping a draft ----------------------------------------------------------------------


def test_a_draft_keeps_the_box_the_review_and_the_choices_and_lists_with_its_days(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    wanted = choices_for(shown, cupboard(kitchen))
    draft = kept(kitchen, shown, choices=wanted)
    assert draft["name"] == "My sambar"  # the Name box as it is now
    assert draft["source"] == {"kind": "text", "site": None}
    assert draft["started_by"] == "Tess"
    assert draft["days_left"] == 15 and draft["lines_total"] == 6
    assert draft["lines_checked"] == 6  # 3 matched or staple, and 3 chosen
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert got["text"] == PASTED
    assert got["review"] == shown
    assert got["choices"]["name"] == "My sambar"
    assert got["choices"]["lines"]["3"]["place_id"] == cupboard(kitchen)
    assert {k: v["kind"] for k, v in got["choices"]["lines"].items()} == {
        "2": "ingredient",
        "3": "new",
        "4": "staple",
    }
    assert [d["id"] for d in listed(kitchen)] == [draft["id"]]
    assert ok(kitchen.get(f"{API}/recipes/drafts"))["count"] == 1


def test_the_list_counts_the_lines_that_are_tied_to_an_ingredient(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    bare = kept(kitchen, shown)
    # Matched and staple lines count without a choice; the 3 others need one.
    assert (bare["lines_total"], bare["lines_checked"]) == (6, 3)
    more = ok(put(kitchen, bare["id"], shown, choices=choices_for(shown, cupboard(kitchen))))
    assert more["lines_checked"] == 6


def test_a_link_draft_says_where_it_came_from(links_on: TestClient, web: Web) -> None:
    shown = review(links_on, LINK)
    draft = kept(links_on, shown, text_=LINK)
    assert draft["source"] == {"kind": "link", "site": "bananaleaf.example"}
    assert ok(links_on.get(f"{API}/recipes/drafts/{draft['id']}"))["text"] == LINK


def test_nothing_in_a_draft_touches_ingredients_until_save(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """Keeping, changing, reading, deleting and undoing a draft with New ingredient, Treat as
    staple and Same as choices makes no ingredient, staple or other name, and writes nothing
    to Ingredients' Recent changes."""
    shown = review(kitchen, PASTED)
    before = counts(kitchen)
    recent = ok(kitchen.get(f"{API}/changes?area=ingredients"))["changes"]
    with db(kitchen) as session:
        known = set(session.scalars(select(Change.id)))
    wanted = choices_for(shown, cupboard(kitchen))
    draft = kept(kitchen, shown, choices=wanted)
    ok(put(kitchen, draft["id"], shown, choices=wanted))
    ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert counts(kitchen) == before
    gone = ok(kitchen.delete(f"{API}/recipes/drafts/{draft['id']}"))
    ok(kitchen.post(f"{API}/changes/{gone['change']['id']}/undo"))
    assert counts(kitchen) == before
    assert ok(kitchen.get(f"{API}/changes?area=ingredients"))["changes"] == recent
    with db(kitchen) as session:
        new = list(session.scalars(select(Change.kind).where(Change.id.not_in(known))))
    assert sorted(new) == ["draft_removed", "draft_saved", "undo"]
    # Saving it is what makes them.
    body = to_save(shown, {3: {"kind": "new", "name": "Asafoetida", "counted_as": "volume"}})
    ok(save(kitchen, {**body, "draft_id": draft["id"]}), 201)
    assert counts(kitchen)[1] == before[1] + 1


def test_a_second_try_with_the_same_change_id_keeps_one_draft(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    first = ok(keep(kitchen, shown, key="keep-1"), 201)
    again = keep(kitchen, shown, key="keep-1")
    assert again.status_code == 200 and again.headers["Idempotent-Replayed"] == "true"
    assert again.json()["id"] == first["id"]
    assert len(listed(kitchen)) == 1
    other = keep(kitchen, shown, key="keep-2")
    assert other.status_code == 201 and len(listed(kitchen)) == 2


def test_a_number_too_big_for_the_database_is_refused_anywhere_in_a_draft(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """A review's ids and counts, and the ids in the choices, are looked up or stored: a huge
    one is 422 `bad_number`, never a server error (test_big_numbers.py checks every review
    field from the OpenAPI; this is the choices, which it doesn't walk)."""
    shown = review(kitchen, PASTED)
    quiet = TestClient(kitchen.app, base_url="https://testserver", raise_server_exceptions=False)
    quiet.cookies = kitchen.cookies
    huge = 10**30
    food = {"id": huge, "name": "Onions"}
    for choices in (
        {"lines": {"2": {"kind": "ingredient", "food": food}}},
        {"lines": {"3": {"kind": "new", "name": "Hing", "place_id": huge}}},
        {"lines": {str(huge): {"kind": "new", "name": "Hing"}}},
    ):
        response = keep(quiet, shown, choices=choices)
        assert response.status_code == 422, (choices, response.text)
    shown["photo"] = {"state": "downloaded", "photo": {**ANY_PHOTO, "id": huge}, "message": None}
    response = keep(quiet, shown)
    assert response.status_code == 422 and response.json()["code"] == "bad_number"
    assert listed(kitchen) == []


def test_a_drafts_choices_have_a_size_limit_too(
    kitchen: TestClient, pantry: dict[str, Any], web: Web, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The choices are stored with the draft, so they are bounded: an ingredient's name in
    them is at most 200 characters (201 is refused, 200 saves), and they count towards the
    same cap as the review."""
    shown = review(kitchen, PASTED)
    food = {"id": 1, "name": "x" * 200}
    ok_choices = {"lines": {"2": {"kind": "ingredient", "food": food}}}
    assert keep(kitchen, shown, choices=ok_choices, key="fits").status_code == 201
    # The name's own limit: 201 characters is refused, with the total cap far away.
    long = {"lines": {"2": {"kind": "ingredient", "food": {"id": 1, "name": "x" * 201}}}}
    refused = keep(kitchen, shown, choices=long)
    assert refused.status_code == 422, refused.text[:200]
    # And a huge name is refused too (by the name limit, before the total is counted).
    huge = {"lines": {"2": {"kind": "ingredient", "food": {"id": 1, "name": "x" * 3_000_000}}}}
    assert keep(kitchen, shown, choices=huge).status_code == 422
    # Choices that are each allowed still count: with the cap just above the review alone,
    # the review plus these is over it.
    from mealwright.api.v1 import draft_schemas

    size = draft_schemas.stored_size(draft_schemas.ImportReview.model_validate(shown))
    nothing = draft_schemas.stored_size(draft_schemas.DraftChoices())
    monkeypatch.setattr(draft_schemas, "MAX_REVIEW_BYTES", size + nothing + 20)
    assert keep(kitchen, shown, key="alone").status_code == 201
    pushed = keep(kitchen, shown, choices=ok_choices)
    assert pushed.status_code == 422
    assert "That draft is too big to keep." in pushed.text  # not "bigger than a recipe"
    assert len(listed(kitchen)) == 2


def test_the_size_cap_counts_a_draft_as_it_is_stored_not_in_characters(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """The review and choices are stored as JSON with every non-ASCII character escaped (an
    emoji is 1 character, 4 bytes sent and 12 stored), so the 2 MB cap counts the stored form.
    A review of 100 steps of 5,000 emoji is 500,000 characters but about 6 MB stored."""
    shown = review(kitchen, PASTED)
    heavy = {**shown, "steps": [{"kind": "step", "text": "\U0001f600" * 5_000}] * 100}
    refused = keep(kitchen, heavy)
    assert refused.status_code == 422, refused.text[:200]
    assert "That draft is too big to keep." in refused.text
    assert listed(kitchen) == []
    # A real-sized draft with names that aren't ASCII still saves, and comes back as it was.
    names = {
        **shown,
        "name": "Thuvaram paruppu \U0001f600",
        "steps": [{"kind": "step", "text": "Fry the jalape\u00f1o in the ghee."}],
    }
    kept_ = kept(kitchen, names, choices={"name": "Jalape\u00f1o dal"})
    assert kept_["name"] == "Jalape\u00f1o dal"
    assert len(listed(kitchen)) == 1


def test_a_nameless_draft_is_still_listed_and_a_review_that_is_too_big_is_refused(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    blank = kept(kitchen, {**shown, "name": ""}, choices={"name": "  "})
    assert blank["name"] == "Untitled recipe"
    big = {**shown, "steps": [{"kind": "step", "text": "x" * 5_001}]}
    assert keep(kitchen, big).status_code == 422
    many = {**shown, "lines": shown["lines"] * 40}  # 240 lines: more than a recipe can have
    assert keep(kitchen, many).status_code == 422
    # A choice for a line that isn't there, or for a heading, is refused too.
    assert (
        keep(kitchen, shown, choices={"lines": {"99": {"kind": "new", "name": "X"}}}).status_code
        == 422
    )
    assert keep(kitchen, shown, choices={"lines": {"2": {"kind": "ingredient"}}}).status_code == 422


# --- Carrying on --------------------------------------------------------------------------


def test_anyone_in_the_household_can_carry_on_and_the_last_save_wins(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    draft = kept(kitchen, shown, choices={"name": "Tess's name"})
    wren = person(kitchen)
    seen = ok(wren.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert seen["started_by"] == "Tess" and seen["choices"]["name"] == "Tess's name"
    assert [d["id"] for d in listed(wren)] == [draft["id"]]
    # Both save at once, one after the other: the second one stands, no error for either.
    ok(put(wren, draft["id"], shown, choices={"name": "Wren's name"}))
    ok(put(kitchen, draft["id"], shown, choices={"name": "Tess's second name"}))
    now = ok(wren.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert now["choices"]["name"] == "Tess's second name"
    assert now["started_by"] == "Tess"  # who started it doesn't change
    # A member can delete it, and bring it back.
    gone = ok(wren.delete(f"{API}/recipes/drafts/{draft['id']}"))
    assert listed(kitchen) == []
    ok(wren.post(f"{API}/changes/{gone['change']['id']}/undo"))
    assert len(listed(kitchen)) == 1


def test_each_change_starts_the_15_days_again_and_opening_does_not(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    draft = kept(kitchen, shown)
    age(kitchen, draft["id"], days=10)
    assert listed(kitchen)[0]["days_left"] == 5
    opened = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert opened["days_left"] == 5  # looking changes nothing
    again = ok(put(kitchen, draft["id"], shown, choices={"name": "Changed"}))
    assert again["days_left"] == 15
    assert listed(kitchen)[0]["days_left"] == 15


def test_the_days_left_count_up_to_the_last_day(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    draft = kept(kitchen, review(kitchen, PASTED))
    for ago, left in [
        (timedelta(hours=1), 15),
        (timedelta(days=12, hours=1), 3),
        (timedelta(days=14, hours=23), 1),
    ]:
        age(kitchen, draft["id"], seconds=ago.total_seconds())
        assert listed(kitchen)[0]["days_left"] == left


# --- The 15 days --------------------------------------------------------------------------


def test_a_draft_past_its_15_days_is_gone_and_the_hourly_tidy_up_deletes_it_with_its_photo(
    photos_on: TestClient,
) -> None:
    draft, shown = draft_photo(photos_on)
    photo_id = shown["photo"]["photo"]["id"]
    fresh = kept(photos_on, review(photos_on, LINK, again=True), text_=LINK)
    age(photos_on, draft["id"], days=15, minutes=1)
    # Already hidden, before the tidy-up has run.
    assert [d["id"] for d in listed(photos_on)] == [fresh["id"]]
    assert photos_on.get(f"{API}/recipes/drafts/{draft['id']}").status_code == 404
    assert put(photos_on, draft["id"], shown).status_code == 404
    assert photo_files(photos_on, photo_id)[0] is True
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        assert purge(session, household) == 1
    assert photo_files(photos_on, photo_id) == (False, False)  # the record and both files
    with db(photos_on) as session:
        assert session.get(ImportDraft, draft["id"]) is None
        assert session.get(ImportDraft, fresh["id"]) is not None


def test_the_scheduler_job_does_the_tidy_up(photos_on: TestClient) -> None:
    draft, shown = draft_photo(photos_on)
    assert photo_files(photos_on, shown["photo"]["photo"]["id"]) == (True, True)
    age(photos_on, draft["id"], days=16)
    jobs.purge_removed_ingredients(photos_on.app.state.sessionmaker)  # type: ignore[attr-defined]
    with db(photos_on) as session:
        assert session.get(ImportDraft, draft["id"]) is None
    assert photo_files(photos_on, shown["photo"]["photo"]["id"]) == (False, False)


def test_a_draft_that_is_still_inside_its_days_is_not_touched_by_the_tidy_up(
    photos_on: TestClient,
) -> None:
    draft, shown = draft_photo(photos_on)
    age(photos_on, draft["id"], days=14, hours=23)
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        assert purge(session, household) == 0
    assert len(listed(photos_on)) == 1
    assert photo_files(photos_on, shown["photo"]["photo"]["id"]) == (True, True)


def test_the_photo_of_a_draft_past_its_15_days_is_gone_before_the_tidy_up_too(
    photos_on: TestClient,
) -> None:
    draft, shown = draft_photo(photos_on)
    photo = shown["photo"]["photo"]
    assert photos_on.get(photo["url"]).status_code == 200
    age(photos_on, draft["id"], days=14, hours=23)
    assert photos_on.get(photo["url"]).status_code == 200
    age(photos_on, draft["id"], days=15, hours=1)  # out of time; the hourly job hasn't run
    assert photos_on.get(photo["url"]).status_code == 404
    assert photos_on.get(photo["list_url"]).status_code == 404
    assert photo_files(photos_on, photo["id"]) == (True, True)  # still on disk, just not shown


# --- Deleting and Undo --------------------------------------------------------------------


def test_delete_hides_the_draft_and_undo_brings_it_back_with_its_photo(
    photos_on: TestClient,
) -> None:
    draft, shown = draft_photo(photos_on)
    photo = shown["photo"]["photo"]
    age(photos_on, draft["id"], days=9)
    gone = ok(photos_on.delete(f"{API}/recipes/drafts/{draft['id']}"))
    change = gone["change"]
    assert change["summary"] == f"Deleted the {draft['name']} draft"
    assert draft["name"].startswith("Vendakkai Poriyal")
    assert change["can_undo"] is True
    assert listed(photos_on) == []
    assert photos_on.get(f"{API}/recipes/drafts/{draft['id']}").status_code == 404
    assert photos_on.delete(f"{API}/recipes/drafts/{draft['id']}").status_code == 404
    assert photos_on.get(photo["url"]).status_code == 404  # hidden with the draft
    assert photo_files(photos_on, photo["id"]) == (True, True)  # but kept for the Undo
    undone = ok(photos_on.post(f"{API}/changes/{change['id']}/undo"))
    assert undone["result"] == "done"
    assert "back in Drafts" in undone["message"]
    back = listed(photos_on)[0]
    assert back["id"] == draft["id"] and back["days_left"] == 15  # counted as just changed
    assert photos_on.get(photo["url"]).status_code == 200
    # An Undo that has been done can't be done twice.
    assert photos_on.post(f"{API}/changes/{change['id']}/undo").status_code == 409


def test_a_deleted_draft_and_its_photo_go_for_good_after_7_days(photos_on: TestClient) -> None:
    draft, shown = draft_photo(photos_on)
    gone = ok(photos_on.delete(f"{API}/recipes/drafts/{draft['id']}"))
    photo_id = shown["photo"]["photo"]["id"]
    assert photo_files(photos_on, photo_id) == (True, True)
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        session.execute(
            update(ImportDraft)
            .where(ImportDraft.id == draft["id"])
            .values(removed_at=utcnow() - timedelta(days=6, hours=22))
        )
        session.commit()
        assert purge(session, household) == 0  # still inside the 7 days
        session.execute(
            update(ImportDraft)
            .where(ImportDraft.id == draft["id"])
            .values(removed_at=utcnow() - timedelta(days=7, hours=2))
        )
        session.commit()
        assert purge(session, household) == 1
    assert photo_files(photos_on, photo_id) == (False, False)
    undo = photos_on.post(f"{API}/changes/{gone['change']['id']}/undo")
    assert undo.status_code == 410  # too old, and the draft is gone


def test_ctrl_z_can_find_the_delete_in_the_servers_list_of_your_changes(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    draft = kept(kitchen, review(kitchen, PASTED))
    gone = ok(kitchen.delete(f"{API}/recipes/drafts/{draft['id']}"))
    mine = ok(kitchen.get(f"{API}/changes?mine=true&limit=5"))["changes"]
    assert [c["id"] for c in mine if c["kind"] == "draft_removed"] == [gone["change"]["id"]]
    assert all(c["kind"] != "draft_saved" for c in mine)  # the key-only record isn't listed


def test_undo_at_50_drafts_is_refused_with_the_plain_sentence(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    first = kept(kitchen, shown)
    gone = ok(kitchen.delete(f"{API}/recipes/drafts/{first['id']}"))
    for _ in range(50):
        kept(kitchen, shown)
    undo = kitchen.post(f"{API}/changes/{gone['change']['id']}/undo")
    assert undo.status_code == 409 and undo.json()["detail"] == TOO_MANY
    assert len(listed(kitchen)) == 50


# --- Limits -------------------------------------------------------------------------------


def test_at_50_drafts_the_51st_says_so_and_no_old_draft_is_deleted(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    ids = [kept(kitchen, shown)["id"] for _ in range(50)]
    refused = keep(kitchen, shown)
    assert refused.status_code == 409
    assert refused.json()["code"] == "too_many_drafts"
    assert refused.json()["detail"] == "You have 50 drafts. Finish or delete one first."
    assert sorted(d["id"] for d in listed(kitchen)) == sorted(ids)  # nothing deleted for room
    # A deleted one, or one past its days, doesn't count; Finishing one makes room too.
    ok(kitchen.delete(f"{API}/recipes/drafts/{ids[0]}"))
    age(kitchen, ids[1], days=20)
    assert keep(kitchen, shown).status_code == 201
    assert keep(kitchen, shown).status_code == 201
    assert keep(kitchen, shown).status_code == 409
    ok(save(kitchen, {**to_save(shown), "draft_id": ids[2]}), 201)
    assert keep(kitchen, shown).status_code == 201


def test_a_client_cannot_say_a_draft_came_from_mealie_to_skip_the_50(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    # Round 1, S-M4: drafts said to come from Mealie didn't count towards the 50, and any
    # client could say so.
    shown = review(kitchen, PASTED)
    mealie = {**shown, "source": {**shown["source"], "kind": "mealie"}}
    answers = [keep(kitchen, mealie) for _ in range(60)]
    assert {answer.status_code for answer in answers} == {422}
    assert answers[50].json()["code"] == "mealie_draft"
    assert listed(kitchen) == []
    # Nor can a draft kept as pasted text be changed into one.
    mine = kept(kitchen, shown)
    assert put(kitchen, mine["id"], mealie).status_code == 422
    # A draft is left out of the 50 only when the server's import made it, not by its kind.
    ids = [mine["id"]] + [kept(kitchen, shown)["id"] for _ in range(49)]
    with db(kitchen) as session:
        session.execute(
            update(ImportDraft).where(ImportDraft.id.in_(ids)).values(source_kind="mealie")
        )
        session.commit()
    refused = keep(kitchen, shown)
    assert refused.status_code == 409 and refused.json()["code"] == "too_many_drafts"


def test_a_second_household_has_its_own_50(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    for _ in range(50):
        kept(kitchen, shown)
    with db(kitchen) as session:
        session.add(Household(id=2, name="Next door"))
        session.flush()
        add_default_places(session, 2)
        session.add(
            Login(
                household_id=2,
                username="neighbour",
                name="Neighbour",
                password_hash=hash_password(NEIGHBOUR["password"]),
                role="admin",
            )
        )
        session.commit()
    with TestClient(kitchen.app, base_url="https://testserver") as other:
        ok(other.post(f"{API}/session", json=NEIGHBOUR))
        assert keep(other, shown).status_code == 201


def test_pasted_text_of_100000_characters_is_kept_and_more_is_refused(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    long = PASTED + "x" * (100_000 - len(PASTED))
    assert len(long) == 100_000
    draft = kept(kitchen, shown, text_=long)
    assert ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))["text"] == long
    assert keep(kitchen, shown, text_=long + "x").status_code == 422
    assert keep(kitchen, shown, text_="").status_code == 422


def test_a_biggest_possible_review_fits(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    steps = [{"kind": "step", "text": "Stir. " * 833}] * 100  # 100 steps of about 5,000
    huge = {**shown, "steps": steps, "lines": (shown["lines"] * 34)[:200]}
    draft = kept(kitchen, huge, text_="x" * 100_000)
    assert len(ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))["review"]["steps"]) == 100


# --- The photo ----------------------------------------------------------------------------


def test_the_photo_belongs_to_the_draft_and_does_not_count_towards_the_10_waiting(
    photos_on: TestClient,
) -> None:
    draft, shown = draft_photo(photos_on)
    photo = shown["photo"]["photo"]
    assert (
        ok(photos_on.get(f"{API}/recipes/drafts/{draft['id']}"))["review"]["photo"]["photo"]["id"]
        == photo["id"]
    )
    with db(photos_on) as session:
        row = session.get(RecipePhoto, photo["id"])
        assert row is not None and row.draft_id == draft["id"] and row.recipe_id is None
    # 10 uploads can still wait (the draft's photo is not one of them).
    for _ in range(10):
        assert photos_on.post(f"{API}/recipes/photos", content=kit.jpeg()).status_code == 201
    assert photos_on.post(f"{API}/recipes/photos", content=kit.jpeg()).status_code == 409
    assert photos_on.get(photo["url"]).status_code == 200  # the draft shows it


def test_a_download_is_still_allowed_when_drafts_hold_photos_and_9_others_wait(
    photos_on: TestClient,
) -> None:
    """The draft-photo exclusion in the download's own count (recipe_import._store_waiting):
    with drafts holding photos, 9 waiting ones leave room for one more download, then none."""
    for _ in range(3):  # three drafts, each holding a downloaded photo
        draft_photo(photos_on)
        photos_on.post(f"{API}/recipes/photos", content=kit.jpeg())  # one waiting each time...
    # ...which is 3 waiting; add 6 more to make 9.
    for _ in range(6):
        assert photos_on.post(f"{API}/recipes/photos", content=kit.jpeg()).status_code == 201
    assert len(listed(photos_on)) == 3
    one_more = review(photos_on, LINK, again=True)
    assert one_more["photo"]["state"] == "downloaded"  # the 10th waiting one
    full = review(photos_on, LINK, again=True)
    assert (
        full["photo"]["state"] == "failed" and full["photo"]["message"] == photos.TOO_MANY_WAITING
    )


def test_a_draft_photo_is_not_deleted_after_24_hours_but_a_waiting_one_is(
    photos_on: TestClient,
) -> None:
    from mealwright.recipes import drop_waiting_photos

    _draft, shown = draft_photo(photos_on)
    waiting = ok(photos_on.post(f"{API}/recipes/photos", content=kit.jpeg()), 201)
    assert photo_files(photos_on, waiting["id"]) == (True, True)
    with db(photos_on) as session:
        session.execute(update(RecipePhoto).values(added_at=utcnow() - timedelta(hours=30)))
        session.commit()
        household = session.get(Household, 1)
        assert household is not None
        assert drop_waiting_photos(session, household) == 1
    assert photo_files(photos_on, waiting["id"]) == (False, False)
    assert photo_files(photos_on, shown["photo"]["photo"]["id"]) == (True, True)


def test_nothing_else_can_take_or_delete_a_draft_photo(photos_on: TestClient) -> None:
    _draft, shown = draft_photo(photos_on)
    photo_id = shown["photo"]["photo"]["id"]
    deleted = photos_on.delete(f"{API}/recipes/photos/{photo_id}")
    assert deleted.status_code == 409 and deleted.json()["code"] == "photo_in_use"
    recipe = photos_on.post(f"{API}/recipes", json={"name": "Mine", "photo_id": photo_id})
    assert recipe.status_code == 404
    # Nor can a Save that doesn't name the draft.
    refused = save(photos_on, to_save(shown))
    assert refused.status_code == 404
    with db(photos_on) as session:
        assert session.scalar(select(func.count()).select_from(Recipe)) == 0
    assert photo_files(photos_on, photo_id) == (True, True)


def test_a_photo_that_is_no_longer_there_keeps_the_draft_without_it(photos_on: TestClient) -> None:
    shown = review(photos_on, LINK)
    with db(photos_on) as session:
        session.execute(text("DELETE FROM recipe_photo"))
        session.commit()
    draft = kept(photos_on, shown, text_=LINK)
    got = ok(photos_on.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert got["review"]["photo"] == {"state": "failed", "photo": None, "message": PHOTO_GONE}


def test_changing_the_photo_in_a_draft_lets_go_of_the_old_one(photos_on: TestClient) -> None:
    draft, shown = draft_photo(photos_on)
    old = shown["photo"]["photo"]["id"]
    second = review(photos_on, LINK, again=True)
    new = second["photo"]["photo"]["id"]
    assert photo_files(photos_on, old) == (True, True)
    ok(put(photos_on, draft["id"], second, text_=LINK))
    assert photo_files(photos_on, old) == (False, False)  # the old one's files are gone too
    assert photo_files(photos_on, new) == (True, True)
    ok(
        put(
            photos_on,
            draft["id"],
            {**second, "photo": {"state": "none", "photo": None, "message": None}},
            text_=LINK,
        )
    )
    assert photo_files(photos_on, new) == (False, False)


# --- Save from a draft --------------------------------------------------------------------


def test_save_from_a_draft_makes_the_recipe_as_save_does_and_removes_the_draft(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    draft, shown = draft_photo(photos_on)
    photo_id = shown["photo"]["photo"]["id"]
    body = {**to_save(shown), "draft_id": draft["id"]}
    saved = ok(save(photos_on, body), 201)
    assert saved["change"]["kind"] == "recipe_imported"  # the one entry, one Undo
    assert listed(photos_on) == []
    assert photos_on.get(f"{API}/recipes/drafts/{draft['id']}").status_code == 404
    recipe = ok(photos_on.get(f"{API}/recipes/{saved['recipe']['id']}"))
    assert recipe["photo"]["id"] == photo_id  # the draft's photo is the recipe's
    assert photo_files(photos_on, photo_id) == (True, True)
    with db(photos_on) as session:
        row = session.get(RecipePhoto, photo_id)
        assert row is not None and row.draft_id is None and row.recipe_id == recipe["id"]
        assert session.get(ImportDraft, draft["id"]) is None
        kinds = list(session.scalars(select(Change.kind).where(Change.kind.like("recipe_%"))))
    assert kinds.count("recipe_imported") == 1
    # The same tidy-up that deletes drafts leaves the recipe's photo alone.
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        purge(session, household)
    assert photo_files(photos_on, photo_id) == (True, True)


def test_a_save_that_fails_leaves_the_draft_and_its_photo_as_they_were(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    draft, shown = draft_photo(photos_on)
    bad = {**to_save(shown), "draft_id": draft["id"], "name": ""}
    assert save(photos_on, bad).status_code == 422
    first = next(i for i, line in enumerate(shown["lines"]) if line["kind"] == "ingredient")
    # (A new ingredient with a name that exists is matched now, F213; a missing one still fails.)
    clash = to_save(shown, {first: {"kind": "ingredient", "food_id": 999999}})
    assert save(photos_on, {**clash, "draft_id": draft["id"]}).status_code == 404
    assert len(listed(photos_on)) == 1
    with db(photos_on) as session:
        row = session.get(RecipePhoto, shown["photo"]["photo"]["id"])
        assert row is not None and row.draft_id == draft["id"]
        assert session.scalar(select(func.count()).select_from(Recipe)) == 0


def test_a_retry_of_a_save_from_a_draft_saves_once(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    draft, shown = draft_photo(photos_on)
    body = {**to_save(shown), "draft_id": draft["id"]}
    first = ok(save(photos_on, body, **{"Idempotency-Key": "go-1"}), 201)
    again = save(photos_on, body, **{"Idempotency-Key": "go-1"})
    assert again.status_code == 200 and again.json()["recipe"] == first["recipe"]
    with db(photos_on) as session:
        assert session.scalar(select(func.count()).select_from(Recipe)) == 1


def test_a_draft_that_was_deleted_or_ran_out_cannot_be_saved_from(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    gone = kept(kitchen, shown)
    ok(kitchen.delete(f"{API}/recipes/drafts/{gone['id']}"))
    old = kept(kitchen, shown)
    age(kitchen, old["id"], days=16)
    for draft in (gone, old, {"id": 9999}):
        refused = save(kitchen, {**to_save(shown), "draft_id": draft["id"]})
        assert refused.status_code == 404
    with db(kitchen) as session:
        assert session.scalar(select(func.count()).select_from(Recipe)) == 0


def saved_from_a_draft_with_choices(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """A link draft with a photo and every kind of choice, 9 days old, saved as a recipe with
    one new ingredient. Returns (the draft as it was, what Save answered)."""
    shown = review(client, LINK)
    draft = kept(client, shown, text_=LINK, choices=choices_for(shown, cupboard(client)))
    age(client, draft["id"], days=9)
    before = ok(client.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert before["days_left"] == 6
    new = {3: {"kind": "new", "name": "Asafoetida", "counted_as": "volume"}}
    body = {**to_save(shown, new), "draft_id": draft["id"]}
    return before, ok(save(client, body), 201)


def test_undo_of_a_save_from_a_draft_brings_the_draft_back_with_its_choices_and_photo(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    before, saved = saved_from_a_draft_with_choices(photos_on)
    photo_id = before["review"]["photo"]["photo"]["id"]
    recipe_id = saved["recipe"]["id"]
    assert listed(photos_on) == []
    undone = ok(photos_on.post(f"{API}/changes/{saved['change']['id']}/undo"))
    assert undone["result"] == "done"
    assert f"The {before['name']} draft is back in Drafts." in undone["message"]
    # The draft is back as it was: same place in the list, text, review and every choice.
    [back] = listed(photos_on)
    assert back["id"] == before["id"] and back["days_left"] == 15  # the 15 days start again
    assert (back["name"], back["started_by"]) == (before["name"], before["started_by"])
    assert back["started_at"] == before["started_at"]
    assert (back["lines_total"], back["lines_checked"]) == (
        before["lines_total"],
        before["lines_checked"],
    )
    got = ok(photos_on.get(f"{API}/recipes/drafts/{before['id']}"))
    assert (got["text"], got["review"], got["choices"]) == (
        before["text"],
        before["review"],
        before["choices"],
    )
    # Its photo moved back from the recipe: the same file, and the draft's again.
    assert photos_on.get(got["review"]["photo"]["photo"]["url"]).status_code == 200
    assert photo_files(photos_on, photo_id) == (True, True)
    with db(photos_on) as session:
        row = session.get(RecipePhoto, photo_id)
        assert row is not None and (row.draft_id, row.recipe_id) == (before["id"], None)
        # The recipe and its new ingredient are gone (hidden, as for any import's Undo).
        recipe = session.get(Recipe, recipe_id)
        assert recipe is not None and recipe.removed_at is not None
        asafoetida = session.scalar(select(Food).where(Food.name == "Asafoetida"))
        assert asafoetida is not None and asafoetida.removed_at is not None
    assert photos_on.get(f"{API}/recipes/{recipe_id}").status_code == 404
    # An Undo that has been done can't be done twice, and the draft can be carried on and saved.
    assert photos_on.post(f"{API}/changes/{saved['change']['id']}/undo").status_code == 409
    again = {**to_save(got["review"]), "draft_id": before["id"]}
    ok(save(photos_on, again), 201)
    assert listed(photos_on) == []


def test_undo_of_a_save_from_a_draft_at_50_drafts_is_refused_and_nothing_changes(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    before, saved = saved_from_a_draft_with_choices(photos_on)
    photo_id = before["review"]["photo"]["photo"]["id"]
    shown = review(photos_on, PASTED)
    ids = [kept(photos_on, shown)["id"] for _ in range(50)]
    with db(photos_on) as session:
        taken = (counts(photos_on), session.get(RecipePhoto, photo_id))
        assert taken[1] is not None and taken[1].recipe_id == saved["recipe"]["id"]
    refused = photos_on.post(f"{API}/changes/{saved['change']['id']}/undo")
    assert refused.status_code == 409 and refused.json()["detail"] == TOO_MANY
    assert len(listed(photos_on)) == 50
    # Nothing is half undone: the recipe, its ingredient and its photo all stand.
    assert counts(photos_on) == taken[0]
    assert photos_on.get(f"{API}/recipes/{saved['recipe']['id']}").status_code == 200
    with db(photos_on) as session:
        row = session.get(RecipePhoto, photo_id)
        assert row is not None and row.recipe_id == saved["recipe"]["id"] and row.draft_id is None
        asafoetida = session.scalar(select(Food).where(Food.name == "Asafoetida"))
        assert asafoetida is not None and asafoetida.removed_at is None
        change = session.get(Change, saved["change"]["id"])
        assert change is not None and change.undone_by_change_id is None
    # With room made, the same Undo goes through.
    ok(photos_on.delete(f"{API}/recipes/drafts/{ids[0]}"))
    ok(photos_on.post(f"{API}/changes/{saved['change']['id']}/undo"))
    assert before["id"] in [d["id"] for d in listed(photos_on)]


def test_undo_of_a_save_from_a_draft_after_the_photo_was_changed_brings_it_back_without(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    """The recipe's photo was removed (or replaced) after the Save: that file is not the draft's
    to take back, so the draft returns with "The photo wasn’t kept." and nothing else lost."""
    before, saved = saved_from_a_draft_with_choices(photos_on)
    photo_id = before["review"]["photo"]["photo"]["id"]
    assert photo_files(photos_on, photo_id) == (True, True)
    with db(photos_on) as session:
        row = session.get(RecipePhoto, photo_id)
        assert row is not None
        delete_photo(session, row)
        session.commit()
    ok(photos_on.post(f"{API}/changes/{saved['change']['id']}/undo"))
    got = ok(photos_on.get(f"{API}/recipes/drafts/{before['id']}"))
    assert got["review"]["photo"] == {"state": "failed", "photo": None, "message": PHOTO_GONE}
    assert got["choices"] == before["choices"] and got["text"] == before["text"]


def test_undo_of_a_save_from_a_draft_stays_inside_the_household(
    photos_on: TestClient, neighbour: TestClient, pantry: dict[str, Any]
) -> None:
    before, saved = saved_from_a_draft_with_choices(photos_on)
    photo_id = before["review"]["photo"]["photo"]["id"]
    snapshot = rows_of_household_1(photos_on)
    # The neighbour can't undo it, and a change of theirs that names our recipe, draft and photo
    # brings nothing back and moves nothing.
    assert neighbour.post(f"{API}/changes/{saved['change']['id']}/undo").status_code == 404
    with db(photos_on) as session:
        theirs = session.scalar(select(Login.id).where(Login.household_id == 2))
        forged = Change(
            household_id=2,
            kind="recipe_imported",
            request="POST /api/v1/recipes/import/save",
            login_id=theirs,
            login_name="Neighbour",
            at=utcnow(),
            summary="Imported Sambar",
            undo_data={
                "recipe_id": saved["recipe"]["id"],
                "draft": {
                    **before,
                    "source_kind": "link",
                    "source_text": before["text"],
                    "photo_id": photo_id,
                    "created_at": before["started_at"],
                    "started_by_login_id": 1,
                    "started_by_name": "Tess",
                },
            },
        )
        session.add(forged)
        session.commit()
        forged_id = forged.id
    ok(neighbour.post(f"{API}/changes/{forged_id}/undo"))
    assert listed(neighbour) == []
    assert rows_of_household_1(photos_on) == snapshot


def copy_of_draft(client: TestClient, change_id: int) -> tuple[bool, dict[str, Any]]:
    """Whether a change still holds the Save's copy of the draft, and the rest of what it holds."""
    with db(client) as session:
        change = session.get(Change, change_id)
        assert change is not None
        data = dict(change.undo_data or {})
    return "draft" in data, data


def date_change(client: TestClient, change_id: int, days: float) -> None:
    with db(client) as session:
        session.execute(
            update(Change).where(Change.id == change_id).values(at=utcnow() - timedelta(days=days))
        )
        session.commit()


def test_once_undone_a_save_from_a_draft_keeps_no_copy_of_the_draft(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    before, saved = saved_from_a_draft_with_choices(photos_on)
    change_id = saved["change"]["id"]
    has_copy, data = copy_of_draft(photos_on, change_id)
    assert has_copy and data["recipe_id"] == saved["recipe"]["id"]
    ok(photos_on.post(f"{API}/changes/{change_id}/undo"))
    has_copy, data = copy_of_draft(photos_on, change_id)
    assert not has_copy
    assert data["recipe_id"] == saved["recipe"]["id"] and data["foods"]  # the rest stays
    with db(photos_on) as session:
        change = session.get(Change, change_id)
        assert change is not None and change.summary == saved["change"]["summary"]
    # Recent changes still lists it, and the draft is still back.
    assert change_id in [c["id"] for c in ok(photos_on.get(f"{API}/changes"))["changes"]]
    assert [d["id"] for d in listed(photos_on)] == [before["id"]]


def test_the_tidy_up_drops_the_copy_of_a_draft_once_the_saves_undo_window_has_passed(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    _, saved = saved_from_a_draft_with_choices(photos_on)
    change_id = saved["change"]["id"]
    date_change(photos_on, change_id, days=6.5)
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        purge(session, household)
    assert copy_of_draft(photos_on, change_id)[0]  # still inside its 7 days: kept
    date_change(photos_on, change_id, days=7.1)
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        purge(session, household)
    has_copy, data = copy_of_draft(photos_on, change_id)
    assert not has_copy and data["recipe_id"] == saved["recipe"]["id"] and data["foods"]
    # Its Undo answers as it always did for a Save that old, and Recent changes still shows it.
    assert photos_on.post(f"{API}/changes/{change_id}/undo").status_code == 410
    assert change_id in [c["id"] for c in ok(photos_on.get(f"{API}/changes"))["changes"]]


def test_the_tidy_up_uses_the_one_undo_window_not_the_old_column(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    """D4, CL9: the window is fixed (cabledrawer 11 Nov); the old `undo_days` column isn't read."""
    _, saved = saved_from_a_draft_with_choices(photos_on)
    change_id = saved["change"]["id"]
    date_change(photos_on, change_id, days=2)
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        household.undo_days = 1
        session.commit()
        purge(session, household)
    assert copy_of_draft(photos_on, change_id)[0]


def test_a_save_still_inside_its_window_keeps_its_copy_and_its_undo_works(
    photos_on: TestClient, pantry: dict[str, Any]
) -> None:
    before, saved = saved_from_a_draft_with_choices(photos_on)
    change_id = saved["change"]["id"]
    date_change(photos_on, change_id, days=6.9)
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        purge(session, household)
    assert copy_of_draft(photos_on, change_id)[0]
    ok(photos_on.post(f"{API}/changes/{change_id}/undo"))
    assert [d["id"] for d in listed(photos_on)] == [before["id"]]


def test_the_tidy_up_leaves_another_households_changes_alone(
    photos_on: TestClient, neighbour: TestClient, pantry: dict[str, Any]
) -> None:
    before, saved = saved_from_a_draft_with_choices(photos_on)
    with db(photos_on) as session:
        theirs = session.scalar(select(Login.id).where(Login.household_id == 2))
        old = Change(
            household_id=2,
            kind="recipe_imported",
            request="POST /api/v1/recipes/import/save",
            login_id=theirs,
            login_name="Neighbour",
            at=utcnow() - timedelta(days=30),
            summary="Imported Sambar",
            undo_data={"recipe_id": 1, "draft": {"source_text": before["text"]}},
        )
        session.add(old)
        session.commit()
        old_id = old.id
    date_change(photos_on, saved["change"]["id"], days=8)
    with db(photos_on) as session:
        household = session.get(Household, 1)
        assert household is not None
        purge(session, household)
    assert not copy_of_draft(photos_on, saved["change"]["id"])[0]  # ours is dropped
    assert copy_of_draft(photos_on, old_id)[0]  # theirs is not touched by our tidy-up
    with db(photos_on) as session:
        theirs_household = session.get(Household, 2)
        assert theirs_household is not None
        purge(session, theirs_household)
    assert not copy_of_draft(photos_on, old_id)[0]  # their own tidy-up does it


# --- Stale ingredients --------------------------------------------------------------------


def test_an_ingredient_that_changed_since_is_shown_as_it_is_now(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    onion = pantry["Onions"]
    dal = pantry["Toor dal"]
    chosen = {"lines": {"2": {"kind": "ingredient", "food": onion, "learn": True}}}
    draft = kept(kitchen, shown, choices=chosen)
    # Toor dal is renamed; Onions is merged into Green chillies (to see a merge followed).
    ok(kitchen.patch(f"{API}/foods/{dal['id']}", json={"name": "Tur dal"}))
    ok(
        kitchen.post(
            f"{API}/foods/{onion['id']}/merge", json={"into_id": pantry["Green chillies"]["id"]}
        )
    )
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert got["review"]["lines"][0]["food"]["name"] == "Tur dal"
    assert got["choices"]["lines"]["2"]["food"] == {
        "id": pantry["Green chillies"]["id"],
        "name": "Green chillies",
    }


def test_an_ingredient_that_was_removed_since_is_no_longer_offered(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    onion = pantry["Onions"]
    dal = pantry["Toor dal"]
    chosen = {"lines": {"2": {"kind": "ingredient", "food": onion, "learn": True}}}
    draft = kept(kitchen, shown, choices=chosen)
    assert draft["lines_checked"] == 4
    ok(kitchen.delete(f"{API}/foods/{onion['id']}"))
    ok(kitchen.delete(f"{API}/foods/{dal['id']}"))
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    line = got["review"]["lines"][0]
    assert (line["label"], line["food"], line["matched_by"]) == ("needs_you", None, None)
    assert got["choices"]["lines"] == {}  # the choice that pointed at Onions is dropped
    # Toor dal's line, and the Onions line whose best guess is gone, now need you too.
    assert got["review"]["counts"] == {"matched": 1, "to_confirm": 0, "needs_you": 4, "staple": 1}
    # What is stored is not rewritten by looking.
    with db(kitchen) as session:
        stored = session.get(ImportDraft, draft["id"])
        assert stored is not None
        assert stored.review["lines"][0]["food"]["id"] == dal["id"]
        assert "2" in stored.choices["lines"]


def test_a_match_to_an_item_now_marked_not_food_needs_you_but_a_hand_pick_stays(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    onion = pantry["Onions"]
    dal = pantry["Toor dal"]
    chosen = {"lines": {"2": {"kind": "ingredient", "food": onion, "learn": True}}}
    draft = kept(kitchen, shown, choices=chosen)
    assert shown["lines"][0]["food"]["id"] == dal["id"]
    for food in (onion, dal):
        assert (
            kitchen.patch(f"{API}/foods/{food['id']}", json={"not_food": True}).status_code == 200
        )
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    line = got["review"]["lines"][0]
    assert (line["label"], line["food"]) == ("needs_you", None)  # the app's own match is gone
    assert got["choices"]["lines"]["2"]["food"]["id"] == onion["id"]  # the hand pick stays


# --- Drafts from one batch learn from each other (F213, F215; cabledrawer 10 Nov) ---------------


def test_an_ingredient_made_since_is_used_by_a_waiting_draft_when_it_is_opened(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    assert shown["lines"][3]["label"] == "needs_you"  # asafoetida: not an ingredient yet
    draft = kept(kitchen, shown)
    # Another draft from the batch made (and saved) Asafoetida meanwhile.
    asafoetida = make_food(kitchen, "Asafoetida", counted_as="weight")
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    line = got["review"]["lines"][3]
    assert (line["label"], line["food"]["id"]) == ("matched", asafoetida["id"])
    assert got["review"]["counts"]["needs_you"] == shown["counts"]["needs_you"] - 1
    # What is stored is not rewritten by looking.
    with db(kitchen) as session:
        stored = session.get(ImportDraft, draft["id"])
        assert stored is not None
        assert stored.review["lines"][3]["label"] == "needs_you"


def test_a_hand_fixed_amount_unit_and_note_survive_the_ingredient_being_made_since(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """RF4 I1: the line's amount, unit and note fixed by hand while it still needed an
    ingredient are kept when another draft makes that ingredient; only the match changes."""
    shown = review(kitchen, PASTED)
    line = shown["lines"][3]
    assert line["label"] == "needs_you"
    shown["lines"][3] = {**line, "amount": 1, "amount_text": "1", "unit": "kg", "note": "sifted"}
    draft = kept(kitchen, shown)
    asafoetida = make_food(kitchen, "Asafoetida", counted_as="weight")
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))["review"]["lines"][3]
    assert (got["label"], got["food"]["id"]) == ("matched", asafoetida["id"])
    assert (got["amount"], got["amount_text"], got["unit"], got["note"]) == (1, "1", "kg", "sifted")


def test_a_new_ingredient_choice_whose_name_now_exists_becomes_that_ingredient(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    chosen = {"lines": {"3": {"kind": "new", "name": "Asafoetida", "counted_as": "weight"}}}
    draft = kept(kitchen, shown, choices=chosen)
    asafoetida = make_food(kitchen, "Asafoetida", counted_as="weight")
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert got["choices"]["lines"]["3"]["kind"] == "ingredient"
    assert got["choices"]["lines"]["3"]["food"]["id"] == asafoetida["id"]


def test_a_same_as_answer_given_in_one_draft_is_used_by_the_other_waiting_draft(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    onion = shown["lines"][2]
    assert onion["label"] == "to_confirm"
    answered = {"lines": {"2": {"kind": "ingredient", "food": onion["food"], "learn": True}}}
    kept(kitchen, shown, choices=answered)
    waiting = kept(kitchen, shown)  # the same line, not answered in this one yet
    got = ok(kitchen.get(f"{API}/recipes/drafts/{waiting['id']}"))
    assert got["choices"]["lines"]["2"] == {
        "kind": "ingredient",
        "food": onion["food"],
        "recipe": None,
        "learn": True,
        "name": None,
        "counted_as": "weight",
        "place_id": None,
    }
    # A line with its own choice keeps it.
    mine = {"lines": {"2": {"kind": "new", "name": "Spring onion", "counted_as": "count"}}}
    own = kept(kitchen, shown, choices=mine)
    got = ok(kitchen.get(f"{API}/recipes/drafts/{own['id']}"))
    assert got["choices"]["lines"]["2"]["kind"] == "new"


def test_another_households_ingredient_or_same_as_answer_is_never_used_by_my_draft(
    kitchen: TestClient, neighbour: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """FX4 review r1 L3: the batch rematch (F213, F215) looks only in the draft's household."""
    shown = review(kitchen, PASTED)
    assert shown["lines"][3]["label"] == "needs_you"  # asafoetida
    mine = kept(kitchen, shown)
    # The other household makes Asafoetida and answers "Same as" on the same line in a draft.
    make_food(neighbour, "Asafoetida", counted_as="weight")
    ghee = ok(neighbour.post(f"{API}/foods", json={"name": "Ghee"}), 201)["food"]
    answered = {
        "lines": {
            "2": {"kind": "ingredient", "food": {"id": ghee["id"], "name": "Ghee"}, "learn": True}
        }
    }
    kept(neighbour, shown, choices=answered)
    got = ok(kitchen.get(f"{API}/recipes/drafts/{mine['id']}"))
    assert got["review"]["lines"][3]["label"] == "needs_you"
    assert got["review"]["lines"][3]["food"] is None
    assert "2" not in got["choices"]["lines"]
    assert "Ghee" not in str(got)


def test_h2_reopening_a_draft_keeps_the_choice_made_with_use_this_instead(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """IM1 H2: the draft says tofu (Use this instead); another draft made Chicken; opening it
    must not put the chicken back."""
    shown = review(kitchen, "Curry\nIngredients\n200g chicken or tofu\nMethod\n1. Cook.\n")
    first = shown["lines"][0]
    assert (first["words"], first["alternative"]["words"]) == ("chicken", "tofu")
    shown["lines"][0] = {**first["alternative"], "alternative": {**first, "alternative": None}}
    draft = kept(kitchen, shown)
    make_food(kitchen, "Chicken", counted_as="weight")
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    line = got["review"]["lines"][0]
    assert (line["words"], line["label"], line["food"]) == ("tofu", "needs_you", None)
    assert line["alternative"]["words"] == "chicken"
    # Tofu made since: the swapped line picks it up, and can still be swapped back.
    tofu = make_food(kitchen, "Tofu", counted_as="weight")
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    line = got["review"]["lines"][0]
    assert (line["words"], line["label"], line["food"]["id"]) == ("tofu", "matched", tofu["id"])
    assert line["alternative"]["words"] == "chicken"


def test_m4_a_row_made_by_each_picks_up_an_ingredient_made_since(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, "Rub\nIngredients\n1 tsp each cumin and sumac\nMethod\n1. Mix.\n")
    assert [x["words"] for x in shown["lines"]] == ["cumin", "sumac"]
    assert [x["label"] for x in shown["lines"]] == ["needs_you", "needs_you"]
    draft = kept(kitchen, shown)
    sumac = make_food(kitchen, "Sumac", counted_as="weight")
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    lines = got["review"]["lines"]
    assert [(x["words"], x["label"]) for x in lines] == [
        ("cumin", "needs_you"),
        ("sumac", "matched"),
    ]
    assert lines[1]["food"]["id"] == sumac["id"]


# --- Other households ---------------------------------------------------------------------


def rows_of_household_1(client: TestClient) -> dict[str, list[tuple[Any, ...]]]:
    found: dict[str, list[tuple[Any, ...]]] = {}
    with db(client) as session:
        for table in Base.metadata.sorted_tables:
            column = "id" if table.name == "household" else "household_id"
            query = f'SELECT * FROM "{table.name}" WHERE {column} = 1 ORDER BY 1, 2'  # noqa: S608
            found[table.name] = [tuple(row) for row in session.execute(text(query)).all()]
    return found


def test_another_household_can_not_read_change_carry_on_delete_undo_or_save_from_a_draft(
    photos_on: TestClient, neighbour: TestClient, pantry: dict[str, Any]
) -> None:
    mine, shown = draft_photo(photos_on)
    photo = shown["photo"]["photo"]
    second = kept(photos_on, review(photos_on, LINK, again=True), text_=LINK)
    gone = ok(photos_on.delete(f"{API}/recipes/drafts/{second['id']}"))
    waiting = review(photos_on, LINK, again=True)["photo"]["photo"]  # no draft has it
    before = rows_of_household_1(photos_on)
    mine_id = mine["id"]

    assert listed(neighbour) == []
    assert ok(neighbour.get(f"{API}/recipes/drafts"))["count"] == 0
    assert neighbour.get(f"{API}/recipes/drafts/{mine_id}").status_code == 404
    assert put(neighbour, mine_id, shown, text_=LINK).status_code == 404
    assert neighbour.delete(f"{API}/recipes/drafts/{mine_id}").status_code == 404
    assert neighbour.post(f"{API}/changes/{gone['change']['id']}/undo").status_code == 404
    refused = save(neighbour, {**to_save(shown), "draft_id": mine_id})
    assert refused.status_code == 404
    assert neighbour.get(photo["url"]).status_code == 404
    assert neighbour.delete(f"{API}/recipes/photos/{photo['id']}").status_code == 404
    # Their own Save can't take my draft's photo, with or without my draft's id.
    for extra in ({}, {"draft_id": mine_id}):
        assert save(neighbour, {**to_save(shown), **extra}).status_code == 404
    # And a draft of theirs can't pick up my photo either: neither the one my draft keeps, nor a
    # waiting one that no draft has yet.
    theirs = kept(neighbour, shown, text_=LINK)
    assert theirs["review"]["photo"] == {"state": "failed", "photo": None, "message": PHOTO_GONE}
    grabbed = kept(
        neighbour, {**shown, "photo": {"state": "downloaded", "photo": waiting}}, text_=LINK
    )
    assert grabbed["review"]["photo"]["state"] == "failed"
    with db(photos_on) as session:
        row = session.get(RecipePhoto, waiting["id"])
        assert row is not None and row.draft_id is None and row.household_id == 1
    ok(neighbour.delete(f"{API}/recipes/drafts/{grabbed['id']}"))
    assert [d["id"] for d in listed(neighbour)] == [theirs["id"]]
    assert [d["id"] for d in listed(photos_on)] == [mine_id]  # theirs isn't mine
    assert photos_on.get(f"{API}/recipes/drafts/{theirs['id']}").status_code == 404

    after = rows_of_household_1(photos_on)
    assert after == before  # not one row of household 1 changed
    assert photo_files(photos_on, photo["id"]) == (True, True)


def test_ids_inside_a_drafts_review_and_choices_give_nothing_of_another_household(
    kitchen: TestClient, neighbour: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """A review or a choice that names the other household's ingredient (or place) is never
    followed: its name isn't shown back, the line goes back to "needs you", and Save refuses
    the place and the ingredient as not found."""
    ghee = ok(neighbour.post(f"{API}/foods", json={"name": "Ghee"}), 201)["food"]
    their_place = next(p["id"] for p in ok(neighbour.get(f"{API}/places"))["places"])
    their_batter = ok(neighbour.post(f"{API}/recipes", json={"name": "Dosa batter"}), 201)
    shown = review(kitchen, PASTED)
    lines = list(shown["lines"])
    lines[0] = {**lines[0], "food": {"id": ghee["id"], "name": "Ghee"}}
    chosen = {
        "lines": {
            "2": {"kind": "ingredient", "food": {"id": ghee["id"], "name": "Ghee"}},
            # A recipe of the other household (W4d, F188) is not followed either.
            "4": {"kind": "recipe", "recipe": {"id": their_batter["id"], "name": "Dosa batter"}},
            "3": {
                "kind": "new",
                "name": "Asafoetida",
                "counted_as": "volume",
                "place_id": their_place,
            },
        }
    }
    draft = kept(kitchen, {**shown, "lines": lines}, choices=chosen)
    got = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))
    assert "Ghee" not in str(got) and "Dosa batter" not in str(got)
    assert got["review"]["lines"][0]["food"] is None
    assert got["review"]["lines"][0]["label"] == "needs_you"
    assert list(got["choices"]["lines"]) == ["3"]
    # Saving with the other household's place, or ingredient, is refused and makes nothing.
    before = counts(kitchen)
    new = {"kind": "new", "name": "Asafoetida", "counted_as": "volume", "place_id": their_place}
    for link in (new, {"kind": "ingredient", "food_id": ghee["id"]}):
        refused = save(kitchen, {**to_save(shown, {3: link}), "draft_id": draft["id"]})
        assert refused.status_code == 404, refused.text
    assert counts(kitchen) == before
    assert len(listed(kitchen)) == 1


def test_an_undo_record_pointing_at_another_households_draft_brings_nothing_back(
    kitchen: TestClient, neighbour: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """Only household 2's own Undo can bring back household 2's deleted draft, even if a change
    of household 1 were made to name it."""
    theirs = kept(neighbour, review(kitchen, PASTED))
    ok(neighbour.delete(f"{API}/recipes/drafts/{theirs['id']}"))
    with db(kitchen) as session:
        forged = Change(
            household_id=1,
            kind="draft_removed",
            request="DELETE /api/v1/recipes/drafts/1",
            login_id=1,
            login_name="Tess",
            at=utcnow(),
            summary="Deleted the draft",
            undo_data={"draft_id": theirs["id"]},
        )
        session.add(forged)
        session.commit()
        forged_id = forged.id
    refused = kitchen.post(f"{API}/changes/{forged_id}/undo")
    assert refused.status_code == 410
    assert listed(neighbour) == []  # still deleted: nothing came back
    with db(kitchen) as session:
        stays = session.get(ImportDraft, theirs["id"])
        assert stays is not None and stays.removed_at is not None


def test_the_tidy_up_of_one_household_leaves_the_other_alone(
    kitchen: TestClient, neighbour: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    mine = kept(kitchen, shown)
    theirs = kept(neighbour, shown)
    age(kitchen, mine["id"], days=20)
    age(kitchen, theirs["id"], days=20)
    with db(kitchen) as session:
        household = session.get(Household, 1)
        assert household is not None
        assert purge(session, household) == 1
        assert session.get(ImportDraft, mine["id"]) is None
        stays = session.get(ImportDraft, theirs["id"])
        assert stays is not None and stays.household_id == 2


# --- Logs ---------------------------------------------------------------------------------


def test_logs_never_hold_a_drafts_link_or_text(
    photos_on: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    shown = review(photos_on, LINK)
    text_ = LINK + "\nSecret pasted words about grandma's cake"
    draft = kept(photos_on, shown, text_=text_)
    ok(photos_on.get(f"{API}/recipes/drafts/{draft['id']}"))
    ok(put(photos_on, draft["id"], shown, text_=text_))
    listed(photos_on)
    gone = ok(photos_on.delete(f"{API}/recipes/drafts/{draft['id']}"))
    ok(photos_on.post(f"{API}/changes/{gone['change']['id']}/undo"))
    age(photos_on, draft["id"], days=20)
    jobs.purge_removed_ingredients(photos_on.app.state.sessionmaker)  # type: ignore[attr-defined]
    everything = "\n".join(record.getMessage() for record in caplog.records)
    for secret in ("bananaleaf", "grandma", "vendakkai", "Vendakkai"):
        assert secret not in everything


def test_a_signed_out_visitor_gets_nothing(kitchen: TestClient) -> None:
    with TestClient(kitchen.app, base_url="https://testserver") as stranger:
        assert stranger.get(f"{API}/recipes/drafts").status_code == 401
        assert stranger.get(f"{API}/recipes/drafts/1").status_code == 401
        assert stranger.delete(f"{API}/recipes/drafts/1").status_code == 401


# --- "Made in this recipe" (F108) ----------------------------------------------------------


def test_f108_a_made_in_this_recipe_choice_is_kept_and_counts_as_settled(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """F108 (cabledrawer 31 Oct): a line made in the recipe itself is kept in a draft as the choice
    "here": no ingredient, no name; it counts as checked and comes back as it was kept."""
    shown = review(kitchen, PASTED)
    bare = kept(kitchen, shown)
    assert (bare["lines_total"], bare["lines_checked"]) == (6, 3)
    more = ok(put(kitchen, bare["id"], shown, choices={"lines": {"3": {"kind": "here"}}}))
    assert more["lines_checked"] == 4
    got = ok(kitchen.get(f"{API}/recipes/drafts/{bare['id']}"))
    assert got["choices"]["lines"]["3"]["kind"] == "here"
    assert got["choices"]["lines"]["3"]["food"] is None


def test_f108_an_old_draft_without_it_and_an_unknown_kind(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    old = kept(kitchen, shown, choices=choices_for(shown, cupboard(kitchen)), key="old")
    got = ok(kitchen.get(f"{API}/recipes/drafts/{old['id']}"))
    assert [c["kind"] for c in got["choices"]["lines"].values()] == ["ingredient", "new", "staple"]
    refused = keep(kitchen, shown, choices={"lines": {"3": {"kind": "elsewhere"}}})
    assert refused.status_code == 422


def test_f108_made_here_refuses_an_ingredient_a_name_or_a_learned_name(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    shown = review(kitchen, PASTED)
    onion = shown["lines"][2]["food"]
    for extra in ({"food": onion}, {"name": "Spice mix"}, {"learn": True}):
        refused = keep(kitchen, shown, choices={"lines": {"3": {"kind": "here", **extra}}})
        assert refused.status_code == 422, extra
    assert (
        keep(kitchen, shown, choices={"lines": {"3": {"kind": "here"}}}, key="ok").status_code
        == 201
    )


# --- Undo of an import's save keeps a new ingredient another recipe now uses (RF4 I2) ---------

_KADHI = "Kadhi\nIngredients\n2 cups besan\n1 tsp ajwain\nMethod\n1. Whisk.\n"
_PAKORA = "Pakora\nIngredients\n2 cups besan\n1 onion\nMethod\n1. Fry.\n"
_NEW_BESAN = {"kind": "new", "name": "Besan", "counted_as": "weight", "place_id": None}


def _two_saved_recipes(kitchen: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    a, b = review(kitchen, _KADHI), review(kitchen, _PAKORA)
    first = ok(save(kitchen, to_save(a, {0: _NEW_BESAN})), 201)
    # The second is saved with what its screen still said (New ingredient: Besan): it uses the
    # first one's Besan and is never refused (F213).
    second = ok(save(kitchen, to_save(b, {0: _NEW_BESAN})), 201)
    assert second["new_foods"] == []
    return first, second


def test_undo_of_an_import_keeps_a_new_ingredient_another_saved_recipe_now_uses(
    kitchen: TestClient, web: Web
) -> None:
    first, second = _two_saved_recipes(kitchen)
    besan = first["new_foods"][0]
    undone = ok(kitchen.post(f"{API}/changes/{first['change']['id']}/undo"))
    assert "Besan is kept: another recipe uses it." in undone["message"]
    assert undone["result"] == "done"
    line = ok(kitchen.get(f"{API}/recipes/{second['recipe']['id']}"))["lines"][0]
    assert line["food"]["id"] == besan["id"]
    names = [f["name"] for f in ok(kitchen.get(f"{API}/foods", params={"q": "besan"}))["foods"]]
    assert names == ["Besan"]
    # The first recipe itself is gone, as an Undo of a save always was.
    assert kitchen.get(f"{API}/recipes/{first['recipe']['id']}").status_code == 404


def test_undo_of_an_import_still_takes_out_a_new_ingredient_nothing_else_uses(
    kitchen: TestClient, web: Web
) -> None:
    a = review(kitchen, _KADHI)
    saved = ok(save(kitchen, to_save(a, {0: _NEW_BESAN})), 201)
    undone = ok(kitchen.post(f"{API}/changes/{saved['change']['id']}/undo"))
    assert "is kept" not in undone["message"]
    assert ok(kitchen.get(f"{API}/foods", params={"q": "besan"}))["foods"] == []


def test_undo_of_an_import_names_every_ingredient_it_keeps(kitchen: TestClient, web: Web) -> None:
    text_a = "Kadhi\nIngredients\n2 cups besan\n1 tsp ajwain\nMethod\n1. Whisk.\n"
    text_b = "Pakora\nIngredients\n2 cups besan\n1 tsp ajwain\nMethod\n1. Fry.\n"
    new = {"kind": "new", "counted_as": "weight", "place_id": None}
    a, b = review(kitchen, text_a), review(kitchen, text_b)
    pick = {0: {**new, "name": "Besan"}, 1: {**new, "name": "Ajwain"}}
    first = ok(save(kitchen, to_save(a, pick)), 201)
    ok(save(kitchen, to_save(b, pick)), 201)
    undone = ok(kitchen.post(f"{API}/changes/{first['change']['id']}/undo"))
    assert "Besan and Ajwain are kept: another recipe uses them." in undone["message"]


def test_the_list_counts_a_draft_as_opening_it_would_find_it(
    kitchen: TestClient, pantry: dict[str, Any], web: Web
) -> None:
    """RF4 I7: another draft made the ingredient since: the list's count and its Save recipe
    button (which shows when every ingredient is checked) agree with the draft."""
    shown = review(kitchen, PASTED)
    draft = kept(kitchen, shown)
    before = listed(kitchen)[0]
    assert before["lines_checked"] < before["lines_total"]
    for line in shown["lines"]:
        if line["kind"] == "ingredient" and line["label"] == "needs_you":
            make_food(kitchen, line["words"].title(), counted_as="weight")
    opened = ok(kitchen.get(f"{API}/recipes/drafts/{draft['id']}"))["review"]
    assert all(
        line["label"] in ("matched", "staple") or line["kind"] == "heading"
        for line in opened["lines"]
        if line["label"] != "to_confirm"
    )
    after = listed(kitchen)[0]
    assert after["lines_checked"] > before["lines_checked"]
    total, checked = (
        sum(1 for line in opened["lines"] if line["kind"] == "ingredient"),
        sum(1 for line in opened["lines"] if line["label"] in ("matched", "staple")),
    )
    assert (after["lines_total"], after["lines_checked"]) == (total, checked)


def test_the_list_reads_a_limited_number_of_short_waiting_lines_again(
    kitchen: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Release security pass part 3, M: the Drafts list read every waiting line of every draft
    again (50 drafts of 200 long lines took seconds). It now reads at most LIST_READS short
    lines per request; opening a draft still reads every line."""
    from mealwright import recipe_import

    shown = review(kitchen, PASTED)
    template = next(line for line in shown["lines"] if line["kind"] == "ingredient")
    lines = []
    for index in range(120):
        line = dict(template)
        written = f"1 cup nomatch{index} thing"
        if index == 0:
            written = "1 cup " + "very long words " * 20
        line.update(
            written=written,
            words=f"nomatch{index}",
            label="needs_you",
            readable=True,
            food=None,
            alternative=None,
        )
        lines.append(line)
    shown["lines"] = lines
    for _ in range(3):
        kept(kitchen, shown)
    read: list[str] = []
    real = recipe_import._lines

    def counted(*args: Any, **more: Any) -> Any:
        read.append(args[2])
        return real(*args, **more)

    monkeypatch.setattr(recipe_import, "_lines", counted)
    assert len(listed(kitchen)) == 3
    assert 0 < len(read) <= 200
    assert all(len(written) <= 200 for written in read)


def test_the_list_reads_the_households_ingredients_once_for_all_its_drafts(
    kitchen: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """L1d (M-fix L1): each draft in the list read the household's ingredients again; the list
    reads them once per request, however many drafts are waiting."""
    from mealwright import drafts as drafts_module
    from mealwright import ingredient_match

    shown = review(kitchen, PASTED)
    template = next(line for line in shown["lines"] if line["kind"] == "ingredient")
    line = dict(template)
    line.update(
        written="1 cup nomatch thing",
        words="nomatch",
        label="needs_you",
        readable=True,
        food=None,
        alternative=None,
    )
    shown["lines"] = [line]
    for _ in range(4):
        kept(kitchen, shown)
    calls: list[int] = []
    real = ingredient_match.kitchen_of

    def counted(*args: Any, **more: Any) -> Any:
        calls.append(1)
        return real(*args, **more)

    monkeypatch.setattr(ingredient_match, "kitchen_of", counted)
    monkeypatch.setattr(drafts_module, "kitchen_of", counted, raising=False)
    assert len(listed(kitchen)) == 4
    assert len(calls) == 1, len(calls)


def test_a_deleted_and_purged_drafts_name_is_not_in_a_report(
    kitchen: TestClient, neighbour: TestClient, pantry: dict[str, Any], web: Web, settings: Any
) -> None:
    """Fix4 (review r3): a draft's name stays in its "kept" and "deleted" changes; once the
    draft is purged it is a name nobody can find in the tables, and must still not be in a
    report (for the household or a neighbour)."""
    from test_problem_report import error, log_folder, report, write_log

    shown = review(kitchen, PASTED)
    draft = kept(kitchen, shown, choices={"name": "Lornabelle secret sambar", "lines": {}})
    assert draft["name"] == "Lornabelle secret sambar"
    ok(kitchen.delete(f"{API}/recipes/drafts/{draft['id']}"))
    age(kitchen, draft["id"], days=30)
    with db(kitchen) as session:
        household = session.scalars(select(Household)).first()
        assert household is not None
        purge(session, household)
        session.commit()
    write_log(
        log_folder(settings),
        [error("Couldn't keep Lornabelle secret sambar", ago=timedelta(seconds=-2))],
    )
    for client in (kitchen, neighbour):
        text_ = "\n".join(report(client)["errors"]).lower()
        assert "lornabelle" not in text_, text_
