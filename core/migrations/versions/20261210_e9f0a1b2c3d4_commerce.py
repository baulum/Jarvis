"""commerce: products, listings, orders, supplier orders, price history, event log, inquiries (jarvis.commerce)

Only new tables (prefix ``commerce_``); no existing table is touched. Mirrors ``jarvis.commerce.models`` – the unit
test ``test_commerce_schema`` runs this upgrade on SQLite and compares it with the models.

Revision ID: e9f0a1b2c3d4
Revises: d8e9f0a1b2c3
Create Date: 2026-12-10 12:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e9f0a1b2c3d4"
down_revision: str | None = "d8e9f0a1b2c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TS = sa.DateTime(timezone=True)
JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")  # SQLite autoincrement needs INTEGER PRIMARY KEY

PRODUCT_STATUSES = ("candidate", "approved", "rejected", "listed", "paused", "retired")
LISTING_STATUSES = ("draft", "active", "paused", "ended", "error")
ORDER_STATUSES = (
    "received", "awaiting_supplier", "ordered", "shipped", "tracking_uploaded", "delivered",
    "cancelled", "refunded", "problem",
)  # fmt: skip
SUPPLIER_ORDER_STATUSES = (
    "pending", "created", "awaiting_payment", "processing", "shipped", "delivered", "cancelled", "failed",
)  # fmt: skip
PRICE_KINDS = ("supplier_cost", "shipping_cost", "listing_price")
EVENT_OUTCOMES = ("ok", "dry_run", "blocked", "error")
MODES = ("dry_run", "sandbox", "live")
INQUIRY_STATUSES = ("open", "answered", "escalated", "closed")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ", ".join(f"'{v}'" for v in values) + ")"


def _json(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, JSON, nullable=False, server_default=sa.text("'{}'"))


def _stamps() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("created_at", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", TS, nullable=False, server_default=sa.func.now()),
    ]


def upgrade() -> None:
    op.create_table(
        "commerce_products",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("external_id", sa.String(100), nullable=False),
        sa.Column("external_variant_id", sa.String(100), nullable=False, server_default=""),
        sa.Column("title", sa.String(300), nullable=False, server_default=""),
        sa.Column("category", sa.String(300), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="candidate"),
        sa.Column("status_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("cost_cents", sa.Integer(), nullable=True),
        sa.Column("shipping_cents", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("delivery_days_max", sa.Integer(), nullable=True),
        _json("data"),
        sa.Column("checked_at", TS, nullable=True),
        *_stamps(),
        sa.UniqueConstraint("source", "external_id", "external_variant_id", name="uq_commerce_products_source_ext"),
        sa.CheckConstraint(_in("status", PRODUCT_STATUSES), name="ck_commerce_products_status"),
        sa.CheckConstraint("cost_cents IS NULL OR cost_cents >= 0", name="ck_commerce_products_cost"),
        sa.CheckConstraint("shipping_cents IS NULL OR shipping_cents >= 0", name="ck_commerce_products_shipping"),
        sa.CheckConstraint(
            "delivery_days_max IS NULL OR delivery_days_max >= 0", name="ck_commerce_products_delivery_days"
        ),
    )
    op.create_index("ix_commerce_products_status", "commerce_products", ["status"])
    op.create_index("ix_commerce_products_created_at", "commerce_products", ["created_at"])

    op.create_table(
        "commerce_listings",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("product_id", sa.Uuid(), sa.ForeignKey("commerce_products.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("marketplace", sa.String(40), nullable=False),
        sa.Column("sku", sa.String(50), nullable=False),
        sa.Column("external_listing_id", sa.String(100), nullable=True),
        sa.Column("external_offer_id", sa.String(100), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("status_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("title", sa.String(300), nullable=False, server_default=""),
        sa.Column("price_cents", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mode", sa.String(10), nullable=False, server_default="dry_run"),
        sa.Column("published_at", TS, nullable=True),
        *_stamps(),
        sa.UniqueConstraint("sku", name="uq_commerce_listings_sku"),
        sa.UniqueConstraint("marketplace", "product_id", name="uq_commerce_listings_marketplace_product"),
        sa.UniqueConstraint("marketplace", "external_listing_id", name="uq_commerce_listings_marketplace_ext"),
        sa.CheckConstraint(_in("status", LISTING_STATUSES), name="ck_commerce_listings_status"),
        sa.CheckConstraint("price_cents >= 0", name="ck_commerce_listings_price"),
        sa.CheckConstraint("quantity >= 0", name="ck_commerce_listings_quantity"),
    )
    op.create_index("ix_commerce_listings_product_id", "commerce_listings", ["product_id"])
    op.create_index("ix_commerce_listings_status", "commerce_listings", ["status"])
    op.create_index("ix_commerce_listings_created_at", "commerce_listings", ["created_at"])

    op.create_table(
        "commerce_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("order_key", sa.String(160), nullable=False),
        sa.Column("marketplace", sa.String(40), nullable=False),
        sa.Column("external_order_id", sa.String(100), nullable=False),
        sa.Column("listing_id", sa.Uuid(), sa.ForeignKey("commerce_listings.id", ondelete="SET NULL"), nullable=True),
        sa.Column("sku", sa.String(50), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("total_cents", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("status", sa.String(20), nullable=False, server_default="received"),
        sa.Column("status_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("buyer_ref", sa.String(120), nullable=False, server_default=""),
        _json("shipping_address"),
        sa.Column("ordered_at", TS, nullable=False),
        *_stamps(),
        sa.UniqueConstraint("order_key", name="uq_commerce_orders_order_key"),
        sa.UniqueConstraint("marketplace", "external_order_id", name="uq_commerce_orders_marketplace_ext"),
        sa.CheckConstraint(_in("status", ORDER_STATUSES), name="ck_commerce_orders_status"),
        sa.CheckConstraint("quantity > 0", name="ck_commerce_orders_quantity"),
        sa.CheckConstraint("total_cents >= 0", name="ck_commerce_orders_total"),
    )
    op.create_index("ix_commerce_orders_listing_id", "commerce_orders", ["listing_id"])
    op.create_index("ix_commerce_orders_status", "commerce_orders", ["status"])
    op.create_index("ix_commerce_orders_ordered_at", "commerce_orders", ["ordered_at"])
    op.create_index("ix_commerce_orders_created_at", "commerce_orders", ["created_at"])

    op.create_table(
        "commerce_supplier_orders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("commerce_orders.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("supplier", sa.String(40), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("external_order_id", sa.String(100), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("status_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("cost_cents", sa.Integer(), nullable=True),
        sa.Column("shipping_cents", sa.Integer(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("tracking_number", sa.String(100), nullable=True),
        sa.Column("carrier", sa.String(100), nullable=True),
        sa.Column("mode", sa.String(10), nullable=False, server_default="dry_run"),
        sa.Column("placed_at", TS, nullable=True),
        *_stamps(),
        sa.UniqueConstraint("idempotency_key", name="uq_commerce_supplier_orders_key"),
        sa.UniqueConstraint("order_id", "supplier", name="uq_commerce_supplier_orders_order_supplier"),
        sa.UniqueConstraint("supplier", "external_order_id", name="uq_commerce_supplier_orders_supplier_ext"),
        sa.CheckConstraint(_in("status", SUPPLIER_ORDER_STATUSES), name="ck_commerce_supplier_orders_status"),
        sa.CheckConstraint("cost_cents IS NULL OR cost_cents >= 0", name="ck_commerce_supplier_orders_cost"),
        sa.CheckConstraint(
            "shipping_cents IS NULL OR shipping_cents >= 0", name="ck_commerce_supplier_orders_shipping"
        ),
    )
    op.create_index("ix_commerce_supplier_orders_order_id", "commerce_supplier_orders", ["order_id"])
    op.create_index("ix_commerce_supplier_orders_status", "commerce_supplier_orders", ["status"])
    op.create_index("ix_commerce_supplier_orders_placed_at", "commerce_supplier_orders", ["placed_at"])
    op.create_index("ix_commerce_supplier_orders_created_at", "commerce_supplier_orders", ["created_at"])

    op.create_table(
        "commerce_price_history",
        sa.Column("id", BIGINT, primary_key=True, autoincrement=True),
        sa.Column("product_id", sa.Uuid(), sa.ForeignKey("commerce_products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("listing_id", sa.Uuid(), sa.ForeignKey("commerce_listings.id", ondelete="SET NULL"), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("source", sa.String(40), nullable=False, server_default=""),
        sa.Column("recorded_at", TS, nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("product_id", "kind", "recorded_at", name="uq_commerce_price_history_point"),
        sa.CheckConstraint(_in("kind", PRICE_KINDS), name="ck_commerce_price_history_kind"),
        sa.CheckConstraint("amount_cents >= 0", name="ck_commerce_price_history_amount"),
    )
    op.create_index("ix_commerce_price_history_product_id", "commerce_price_history", ["product_id"])
    op.create_index("ix_commerce_price_history_recorded_at", "commerce_price_history", ["recorded_at"])

    op.create_table(
        "commerce_events",
        sa.Column("id", BIGINT, primary_key=True, autoincrement=True),
        sa.Column("ts", TS, nullable=False, server_default=sa.func.now()),
        sa.Column("kind", sa.String(60), nullable=False),
        sa.Column("entity_type", sa.String(30), nullable=False, server_default=""),
        sa.Column("entity_id", sa.String(100), nullable=False, server_default=""),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("outcome", sa.String(10), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False, server_default=""),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        _json("data"),
        sa.Column("idempotency_key", sa.String(100), nullable=True),
        sa.UniqueConstraint("idempotency_key", name="uq_commerce_events_key"),
        sa.CheckConstraint(_in("outcome", EVENT_OUTCOMES), name="ck_commerce_events_outcome"),
        sa.CheckConstraint(_in("mode", MODES), name="ck_commerce_events_mode"),
    )
    op.create_index("ix_commerce_events_ts", "commerce_events", ["ts"])
    op.create_index("ix_commerce_events_kind", "commerce_events", ["kind"])
    op.create_index("ix_commerce_events_entity_id", "commerce_events", ["entity_id"])

    op.create_table(
        "commerce_inquiries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("marketplace", sa.String(40), nullable=False),
        sa.Column("external_message_id", sa.String(100), nullable=False),
        sa.Column("order_id", sa.Uuid(), sa.ForeignKey("commerce_orders.id", ondelete="SET NULL"), nullable=True),
        sa.Column("buyer_ref", sa.String(120), nullable=False, server_default=""),
        sa.Column("subject", sa.String(300), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("received_at", TS, nullable=False),
        sa.Column("answered_at", TS, nullable=True),
        *_stamps(),
        sa.UniqueConstraint("marketplace", "external_message_id", name="uq_commerce_inquiries_marketplace_msg"),
        sa.CheckConstraint(_in("status", INQUIRY_STATUSES), name="ck_commerce_inquiries_status"),
    )
    op.create_index("ix_commerce_inquiries_order_id", "commerce_inquiries", ["order_id"])
    op.create_index("ix_commerce_inquiries_status", "commerce_inquiries", ["status"])
    op.create_index("ix_commerce_inquiries_received_at", "commerce_inquiries", ["received_at"])


def downgrade() -> None:
    for table in (
        "commerce_inquiries",
        "commerce_events",
        "commerce_price_history",
        "commerce_supplier_orders",
        "commerce_orders",
        "commerce_listings",
        "commerce_products",
    ):
        op.drop_table(table)
