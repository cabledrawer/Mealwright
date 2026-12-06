"""add Not food to ingredients, Kitchen or Home to places, and five new aisles to shop orders

Revision ID: a8c2e6f0b413
Revises: e5b9c3a7d1f2
Create Date: 2026-12-05 10:00:00

0.10.0 (cabledrawer 4 and 5 Dec), things that aren't food:

- `food.not_food`: true for an item that isn't food (kitchen roll, soap). Not null; every row
  that exists gets false.
- `place.area`: `kitchen` or `home`. Not null; every place that exists is `kitchen`.
- Every shop that has its own aisle order gets Cleaning, Toiletries, Baby, Health and Pets
  straight after Household (cabledrawer 5 Dec). Nothing else moves and a key that is already
  there is not added twice. An order with no Household gets them just before Other (where the
  default order puts Household's neighbours; proposed, for cabledrawer), or at the end if
  there is no Other either.

Going back drops both columns, takes exactly those five keys out of every shop order, and moves
every ingredient whose aisle is one of the five to Household (0.9.5 doesn't know them). What
is lost: the Not food marks, the Home places, and which of the five aisles an ingredient was in.
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a8c2e6f0b413"
down_revision: str | Sequence[str] | None = "e5b9c3a7d1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Frozen here on purpose: a migration never follows later changes to the app's own list.
NEW_AISLES = ("cleaning", "toiletries", "baby", "health", "pets")

shop = sa.table("shop", sa.column("id", sa.Integer), sa.column("aisle_order", sa.JSON))


def _with_new_aisles(order: list[str]) -> list[str]:
    missing = [key for key in NEW_AISLES if key not in order]
    if not missing:
        return order
    if "household" in order:
        at = order.index("household") + 1
    elif "other" in order:
        at = order.index("other")
    else:
        at = len(order)
    return [*order[:at], *missing, *order[at:]]


def _rewrite(change) -> None:  # type: ignore[no-untyped-def]
    connection = op.get_bind()
    for shop_id, raw in connection.execute(
        sa.text("SELECT id, aisle_order FROM shop WHERE aisle_order IS NOT NULL")
    ).all():
        try:
            order = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError, RecursionError:
            continue  # not readable as a list (release 0.10.0 security pass L1): left as it is
        if not isinstance(order, list):
            continue
        changed = change(order)
        if changed != order:
            connection.execute(
                sa.text("UPDATE shop SET aisle_order = :order WHERE id = :id"),
                {"order": json.dumps(changed), "id": shop_id},
            )


def upgrade() -> None:
    with op.batch_alter_table(
        "food", schema=None, table_kwargs={"sqlite_autoincrement": True}
    ) as batch_op:
        batch_op.add_column(
            sa.Column("not_food", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
    with op.batch_alter_table(
        "place", schema=None, table_kwargs={"sqlite_autoincrement": True}
    ) as batch_op:
        batch_op.add_column(
            sa.Column("area", sa.String(length=10), server_default="kitchen", nullable=False)
        )
        batch_op.create_check_constraint(op.f("ck_place_area_known"), "area IN ('kitchen', 'home')")
    _rewrite(_with_new_aisles)


def downgrade() -> None:
    marks = ", ".join(f":k{n}" for n in range(len(NEW_AISLES)))
    op.get_bind().execute(
        sa.text(f"UPDATE food SET aisle = 'household' WHERE aisle IN ({marks})"),  # noqa: S608  # nosec B608
        {f"k{n}": key for n, key in enumerate(NEW_AISLES)},
    )
    _rewrite(lambda order: [key for key in order if key not in NEW_AISLES])
    with op.batch_alter_table(
        "place", schema=None, table_kwargs={"sqlite_autoincrement": True}
    ) as batch_op:
        batch_op.drop_constraint(op.f("ck_place_area_known"), type_="check")
        batch_op.drop_column("area")
    with op.batch_alter_table(
        "food", schema=None, table_kwargs={"sqlite_autoincrement": True}
    ) as batch_op:
        batch_op.drop_column("not_food")
