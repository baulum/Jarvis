"""Schema of Jarvis Commerce: duplicates and invalid values are rejected by the database itself.

Every constraint test runs twice (fixture ``schema``): on tables built from the models and on tables built by the
real Alembic migration. A separate test compares both structures column by column.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

from jarvis.commerce.models import (
    COMMERCE_TABLES,
    LISTING_STATUSES,
    ORDER_STATUSES,
    PRODUCT_STATUSES,
    SUPPLIER_ORDER_STATUSES,
)

from .conftest import CORE, build_from_migration, build_from_models, load_migration

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC).isoformat()


def uid() -> str:
    return uuid.uuid4().hex  # sa.Uuid on SQLite = CHAR(32) hex


def insert(engine: Engine, table: str, **values: Any) -> None:
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    with engine.begin() as conn:
        conn.execute(text(f"INSERT INTO {table} ({cols}) VALUES ({params})"), values)


def product(engine: Engine, **over: Any) -> str:
    pid = over.pop("id", uid())
    row = {"id": pid, "source": "cjdropshipping", "external_id": "P1", "external_variant_id": "V1",
           "created_at": NOW, "updated_at": NOW, **over}  # fmt: skip
    insert(engine, "commerce_products", **row)
    return str(pid)


def listing(engine: Engine, product_id: str, **over: Any) -> str:
    lid = over.pop("id", uid())
    row = {"id": lid, "product_id": product_id, "marketplace": "ebay", "sku": "PJE-0001", "price_cents": 1999,
           "created_at": NOW, "updated_at": NOW, **over}  # fmt: skip
    insert(engine, "commerce_listings", **row)
    return str(lid)


def order(engine: Engine, **over: Any) -> str:
    oid = over.pop("id", uid())
    ext = over.pop("external_order_id", "12-34567-89012")
    row = {"id": oid, "order_key": f"ebay:{ext}", "marketplace": "ebay", "external_order_id": ext, "sku": "PJE-0001",
           "quantity": 1, "total_cents": 1999, "ordered_at": NOW, "created_at": NOW, "updated_at": NOW, **over}  # fmt: skip
    insert(engine, "commerce_orders", **row)
    return str(oid)


def supplier_order(engine: Engine, order_id: str, **over: Any) -> str:
    sid = over.pop("id", uid())
    row = {"id": sid, "order_id": order_id, "supplier": "cjdropshipping", "idempotency_key": "so-abc",
           "created_at": NOW, "updated_at": NOW, **over}  # fmt: skip
    insert(engine, "commerce_supplier_orders", **row)
    return str(sid)


def event(engine: Engine, **over: Any) -> None:
    row = {"ts": NOW, "kind": "listing.create", "mode": "dry_run", "outcome": "dry_run", **over}
    insert(engine, "commerce_events", **row)


# --------------------------------------------------------------------------- happy path
def test_valid_rows_are_accepted(schema: Engine) -> None:
    pid = product(schema, status="approved", cost_cents=450, shipping_cents=199, delivery_days_max=4)
    lid = listing(schema, pid, status="active", external_listing_id="1234567890", quantity=3)
    oid = order(schema, listing_id=lid, status="received")
    supplier_order(schema, oid, status="pending")
    insert(schema, "commerce_price_history", product_id=pid, kind="supplier_cost", amount_cents=450, recorded_at=NOW)
    event(schema, idempotency_key="ev-1", entity_type="listing", entity_id=lid)
    event(schema)  # plain observations without key
    event(schema)
    insert(schema, "commerce_inquiries", id=uid(), marketplace="ebay", external_message_id="M1", order_id=oid,
           received_at=NOW, created_at=NOW, updated_at=NOW)  # fmt: skip
    with schema.connect() as conn:
        counts = {t.name: conn.execute(text(f"SELECT COUNT(*) FROM {t.name}")).scalar() for t in COMMERCE_TABLES}
    assert counts == {
        "commerce_products": 1, "commerce_listings": 1, "commerce_orders": 1, "commerce_supplier_orders": 1,
        "commerce_price_history": 1, "commerce_events": 3, "commerce_inquiries": 1,
    }  # fmt: skip


def test_defaults_from_schema(schema: Engine) -> None:
    pid = product(schema)
    listing(schema, pid)
    with schema.connect() as conn:
        p = conn.execute(text("SELECT status, currency, external_variant_id FROM commerce_products")).one()
        li = conn.execute(text("SELECT status, quantity, mode FROM commerce_listings")).one()
    assert tuple(p) == ("candidate", "EUR", "V1")
    assert tuple(li) == ("draft", 0, "dry_run")


# --------------------------------------------------------------------------- duplicates
def test_duplicate_product_rejected(schema: Engine) -> None:
    product(schema)
    with pytest.raises(IntegrityError):
        product(schema)
    product(schema, external_variant_id="V2")  # another variant of the same product is fine
    product(schema, source="other-supplier")  # same id at another supplier is fine


def test_duplicate_sku_rejected_across_marketplaces(schema: Engine) -> None:
    p1, p2 = product(schema), product(schema, external_variant_id="V2")
    listing(schema, p1)
    with pytest.raises(IntegrityError):
        listing(schema, p2, marketplace="other-marketplace")  # internal SKU is globally unique


def test_same_product_listed_twice_on_one_marketplace_rejected(schema: Engine) -> None:
    pid = product(schema)
    listing(schema, pid)
    with pytest.raises(IntegrityError):
        listing(schema, pid, sku="PJE-0002")


def test_duplicate_external_listing_id_rejected(schema: Engine) -> None:
    p1, p2 = product(schema), product(schema, external_variant_id="V2")
    listing(schema, p1, external_listing_id="111")
    with pytest.raises(IntegrityError):
        listing(schema, p2, sku="PJE-0002", external_listing_id="111")


def test_unpublished_listings_may_share_empty_external_id(schema: Engine) -> None:
    p1, p2 = product(schema), product(schema, external_variant_id="V2")
    listing(schema, p1)
    listing(schema, p2, sku="PJE-0002")  # both external_listing_id NULL


def test_duplicate_order_rejected(schema: Engine) -> None:
    order(schema)
    with pytest.raises(IntegrityError):
        order(schema)  # same order_key
    with pytest.raises(IntegrityError):
        order(schema, order_key="ebay:other-key")  # same (marketplace, external_order_id)


def test_double_supplier_order_rejected(schema: Engine) -> None:
    o1, o2 = order(schema), order(schema, external_order_id="99-99999-99999")
    supplier_order(schema, o1)
    with pytest.raises(IntegrityError):
        supplier_order(schema, o1, idempotency_key="so-other")  # second order for the same customer order
    with pytest.raises(IntegrityError):
        supplier_order(schema, o2)  # reused idempotency key
    supplier_order(schema, o2, idempotency_key="so-def", external_order_id="CJ1")
    o3 = order(schema, external_order_id="77-77777-77777")
    with pytest.raises(IntegrityError):
        supplier_order(schema, o3, idempotency_key="so-ghi", external_order_id="CJ1")  # same supplier order id


def test_duplicate_price_point_rejected(schema: Engine) -> None:
    pid = product(schema)
    insert(schema, "commerce_price_history", product_id=pid, kind="listing_price", amount_cents=1999, recorded_at=NOW)
    with pytest.raises(IntegrityError):
        insert(schema, "commerce_price_history", product_id=pid, kind="listing_price", amount_cents=2099,
               recorded_at=NOW)  # fmt: skip


def test_duplicate_event_key_rejected(schema: Engine) -> None:
    event(schema, idempotency_key="ev-1")
    with pytest.raises(IntegrityError):
        event(schema, idempotency_key="ev-1")


def test_duplicate_inquiry_rejected(schema: Engine) -> None:
    row = {"marketplace": "ebay", "external_message_id": "M1", "received_at": NOW, "created_at": NOW, "updated_at": NOW}
    insert(schema, "commerce_inquiries", id=uid(), **row)
    with pytest.raises(IntegrityError):
        insert(schema, "commerce_inquiries", id=uid(), **row)


# --------------------------------------------------------------------------- invalid values
@pytest.mark.parametrize(
    ("table", "column", "bad"),
    [
        ("commerce_products", "status", "sold_out"),
        ("commerce_listings", "status", "live"),
        ("commerce_orders", "status", "paid"),
        ("commerce_supplier_orders", "status", "done"),
    ],
)
def test_unknown_status_rejected(schema: Engine, table: str, column: str, bad: str) -> None:
    pid = product(schema)
    makers = {
        "commerce_products": lambda: product(schema, external_variant_id="V9", status=bad),
        "commerce_listings": lambda: listing(schema, pid, status=bad),
        "commerce_orders": lambda: order(schema, status=bad),
        "commerce_supplier_orders": lambda: supplier_order(schema, order(schema), status=bad),
    }
    with pytest.raises(IntegrityError):
        makers[table]()


def test_status_lists_cover_lifecycle() -> None:
    assert "candidate" in PRODUCT_STATUSES and "retired" in PRODUCT_STATUSES
    assert "paused" in LISTING_STATUSES
    assert "tracking_uploaded" in ORDER_STATUSES
    assert "pending" in SUPPLIER_ORDER_STATUSES


@pytest.mark.parametrize(
    "make",
    [
        lambda e: product(e, cost_cents=-1),
        lambda e: product(e, shipping_cents=-1),
        lambda e: product(e, delivery_days_max=-1),
        lambda e: listing(e, product(e), price_cents=-5),
        lambda e: listing(e, product(e), quantity=-1),
        lambda e: order(e, quantity=0),
        lambda e: order(e, total_cents=-1),
        lambda e: insert(
            e, "commerce_price_history", product_id=product(e), kind="fee", amount_cents=1, recorded_at=NOW
        ),
        lambda e: insert(
            e, "commerce_price_history", product_id=product(e), kind="listing_price", amount_cents=-1, recorded_at=NOW
        ),
        lambda e: event(e, outcome="maybe"),
        lambda e: event(e, mode="production"),
    ],
)
def test_invalid_values_rejected(schema: Engine, make: Any) -> None:
    with pytest.raises(IntegrityError):
        make(schema)


def test_listing_needs_existing_product(schema: Engine) -> None:
    with pytest.raises(IntegrityError):
        listing(schema, uid())


def test_product_with_listing_cannot_be_deleted(schema: Engine) -> None:
    pid = product(schema)
    listing(schema, pid)
    with pytest.raises(IntegrityError), schema.begin() as conn:
        conn.execute(text("DELETE FROM commerce_products WHERE id = :id"), {"id": pid})


# --------------------------------------------------------------------------- models ⇔ migration
def _structure(engine: Engine) -> dict[str, Any]:
    insp = inspect(engine)
    out: dict[str, Any] = {}
    for table in sorted(insp.get_table_names()):
        out[table] = {
            "columns": {
                c["name"]: (c["nullable"], type(c["type"]).__name__, c.get("default")) for c in insp.get_columns(table)
            },
            "unique": sorted((u["name"], tuple(u["column_names"])) for u in insp.get_unique_constraints(table)),
            "checks": sorted((c["name"], c["sqltext"]) for c in insp.get_check_constraints(table)),
            "indexes": sorted((i["name"], tuple(i["column_names"])) for i in insp.get_indexes(table)),
            "fks": sorted(
                (tuple(f["constrained_columns"]), f["referred_table"], (f.get("options") or {}).get("ondelete"))
                for f in insp.get_foreign_keys(table)
            ),
        }
    return out


def test_migration_matches_models(tmp_path: Path) -> None:
    a = build_from_models(tmp_path / "a.db")
    b = build_from_migration(tmp_path / "b.db")
    try:
        assert _structure(a) == _structure(b)
        assert set(_structure(a)) == {t.name for t in COMMERCE_TABLES}
    finally:
        a.dispose()
        b.dispose()


def test_downgrade_removes_only_commerce_tables(tmp_path: Path) -> None:
    engine = build_from_migration(tmp_path / "c.db")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)"))
        with Operations.context(MigrationContext.configure(conn)):
            load_migration().downgrade()
    assert inspect(engine).get_table_names() == ["unrelated"]
    engine.dispose()


def test_migration_is_in_the_single_chain() -> None:
    cfg = Config(str(CORE / "alembic.ini"))
    cfg.set_main_option("script_location", str(CORE / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1
    chain = {rev.revision for rev in script.walk_revisions("base", heads[0])}
    assert "e9f0a1b2c3d4" in chain
    assert script.get_revision("e9f0a1b2c3d4").down_revision == "d8e9f0a1b2c3"
