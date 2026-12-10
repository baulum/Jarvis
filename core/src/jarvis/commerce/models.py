"""Database schema of Jarvis Commerce (tables ``commerce_*``, migration ``20261210_e9f0a1b2c3d4_commerce``).

Same declarative ``Base`` and portable column types as the rest of Jarvis (``jarvis.db.models``), so the code runs on
PostgreSQL in production and on SQLite in the unit tests. Money is stored as integer cents plus ISO currency – no
floats. Unique constraints are the last line against duplicates, even with two Core processes racing:

* product: one row per ``(source, external_id, external_variant_id)``
* listing: internal ``sku`` unique; one listing per ``(marketplace, product)``; ``(marketplace, external_listing_id)``
* order: ``order_key`` unique (= ``<marketplace>:<external order id>``) and ``(marketplace, external_order_id)``
* supplier order: ``idempotency_key`` unique; one per ``(order, supplier)``; ``(supplier, external_order_id)``
* price history: one value per ``(product, kind, recorded_at)``
* event log: ``idempotency_key`` unique (an action is logged once, however often it is retried)
* inquiry: ``(marketplace, external_message_id)``

Status columns carry CHECK constraints with the allowed values; quantities and amounts must not be negative.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from jarvis.db.models import Base, PortableBigInt, PortableJSON, UTCDateTime, new_id, utcnow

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


class CommerceProduct(Base):
    """A sellable unit at a supplier (one variant); ``status`` follows it through check, listing, retirement."""

    __tablename__ = "commerce_products"
    __table_args__ = (
        UniqueConstraint("source", "external_id", "external_variant_id", name="uq_commerce_products_source_ext"),
        CheckConstraint(_in("status", PRODUCT_STATUSES), name="ck_commerce_products_status"),
        CheckConstraint("cost_cents IS NULL OR cost_cents >= 0", name="ck_commerce_products_cost"),
        CheckConstraint("shipping_cents IS NULL OR shipping_cents >= 0", name="ck_commerce_products_shipping"),
        CheckConstraint(
            "delivery_days_max IS NULL OR delivery_days_max >= 0", name="ck_commerce_products_delivery_days"
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    source: Mapped[str] = mapped_column(String(40))  # SupplierAdapter.supplier, e.g. "cjdropshipping"
    external_id: Mapped[str] = mapped_column(String(100))  # supplier's product id
    # "" = product without variants
    external_variant_id: Mapped[str] = mapped_column(String(100), default="", server_default="")
    title: Mapped[str] = mapped_column(String(300), default="", server_default="")
    category: Mapped[str] = mapped_column(String(300), default="", server_default="")
    status: Mapped[str] = mapped_column(String(20), default="candidate", server_default="candidate", index=True)
    status_reason: Mapped[str] = mapped_column(Text, default="", server_default="")  # why rejected/paused/retired
    cost_cents: Mapped[int | None] = mapped_column(Integer)  # supplier price of one unit
    shipping_cents: Mapped[int | None] = mapped_column(Integer)  # cheapest admissible shipping to the target country
    currency: Mapped[str] = mapped_column(String(3), default="EUR", server_default="EUR")
    delivery_days_max: Mapped[int | None] = mapped_column(Integer)
    # snapshot of the supplier's detail
    data: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict, server_default=text("'{}'"))
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class CommerceListing(Base):
    """An offer on a marketplace. ``sku`` is PJE's internal SKU and the idempotency key towards the marketplace."""

    __tablename__ = "commerce_listings"
    __table_args__ = (
        UniqueConstraint("sku", name="uq_commerce_listings_sku"),
        UniqueConstraint("marketplace", "product_id", name="uq_commerce_listings_marketplace_product"),
        UniqueConstraint("marketplace", "external_listing_id", name="uq_commerce_listings_marketplace_ext"),
        CheckConstraint(_in("status", LISTING_STATUSES), name="ck_commerce_listings_status"),
        CheckConstraint("price_cents >= 0", name="ck_commerce_listings_price"),
        CheckConstraint("quantity >= 0", name="ck_commerce_listings_quantity"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commerce_products.id", ondelete="RESTRICT"), index=True)
    marketplace: Mapped[str] = mapped_column(String(40))  # MarketplaceAdapter.marketplace, e.g. "ebay"
    sku: Mapped[str] = mapped_column(String(50))
    external_listing_id: Mapped[str | None] = mapped_column(String(100))  # set once published
    external_offer_id: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="draft", server_default="draft", index=True)
    status_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    title: Mapped[str] = mapped_column(String(300), default="", server_default="")
    price_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="EUR", server_default="EUR")
    quantity: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # mode the listing was created in
    mode: Mapped[str] = mapped_column(String(10), default="dry_run", server_default="dry_run")
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class CommerceOrder(Base):
    """A customer order from a marketplace. ``order_key`` is unique: fetching the same order again never creates a
    second row, and therefore never a second supplier order."""

    __tablename__ = "commerce_orders"
    __table_args__ = (
        UniqueConstraint("order_key", name="uq_commerce_orders_order_key"),
        UniqueConstraint("marketplace", "external_order_id", name="uq_commerce_orders_marketplace_ext"),
        CheckConstraint(_in("status", ORDER_STATUSES), name="ck_commerce_orders_status"),
        CheckConstraint("quantity > 0", name="ck_commerce_orders_quantity"),
        CheckConstraint("total_cents >= 0", name="ck_commerce_orders_total"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    order_key: Mapped[str] = mapped_column(String(160))  # "<marketplace>:<external_order_id>"
    marketplace: Mapped[str] = mapped_column(String(40))
    external_order_id: Mapped[str] = mapped_column(String(100))
    listing_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("commerce_listings.id", ondelete="SET NULL"), index=True
    )
    sku: Mapped[str] = mapped_column(String(50))
    quantity: Mapped[int] = mapped_column(Integer)
    total_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="EUR", server_default="EUR")
    status: Mapped[str] = mapped_column(String(20), default="received", server_default="received", index=True)
    status_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    buyer_ref: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # Personal data (name, address, phone): only for fulfilment; deletion period is an open point (ARCHITEKTUR_IST).
    shipping_address: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict, server_default=text("'{}'"))
    ordered_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class CommerceSupplierOrder(Base):
    """The order PJE places with the supplier for a customer order. ``idempotency_key`` is sent to the supplier as
    its order reference; together with the unique constraints this is the protection against ordering twice."""

    __tablename__ = "commerce_supplier_orders"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_commerce_supplier_orders_key"),
        UniqueConstraint("order_id", "supplier", name="uq_commerce_supplier_orders_order_supplier"),
        UniqueConstraint("supplier", "external_order_id", name="uq_commerce_supplier_orders_supplier_ext"),
        CheckConstraint(_in("status", SUPPLIER_ORDER_STATUSES), name="ck_commerce_supplier_orders_status"),
        CheckConstraint("cost_cents IS NULL OR cost_cents >= 0", name="ck_commerce_supplier_orders_cost"),
        CheckConstraint("shipping_cents IS NULL OR shipping_cents >= 0", name="ck_commerce_supplier_orders_shipping"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commerce_orders.id", ondelete="RESTRICT"), index=True)
    supplier: Mapped[str] = mapped_column(String(40))
    idempotency_key: Mapped[str] = mapped_column(String(100))
    external_order_id: Mapped[str | None] = mapped_column(String(100))  # set once the supplier accepted it
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending", index=True)
    status_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    cost_cents: Mapped[int | None] = mapped_column(Integer)
    shipping_cents: Mapped[int | None] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="EUR", server_default="EUR")
    tracking_number: Mapped[str | None] = mapped_column(String(100))
    carrier: Mapped[str | None] = mapped_column(String(100))
    mode: Mapped[str] = mapped_column(String(10), default="dry_run", server_default="dry_run")
    placed_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=func.now(), onupdate=utcnow
    )


class CommercePricePoint(Base):
    """Price history: supplier cost, shipping cost and our listing price over time (for repricing and margins)."""

    __tablename__ = "commerce_price_history"
    __table_args__ = (
        UniqueConstraint("product_id", "kind", "recorded_at", name="uq_commerce_price_history_point"),
        CheckConstraint(_in("kind", PRICE_KINDS), name="ck_commerce_price_history_kind"),
        CheckConstraint("amount_cents >= 0", name="ck_commerce_price_history_amount"),
    )
    id: Mapped[int] = mapped_column(PortableBigInt, primary_key=True, autoincrement=True)
    product_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("commerce_products.id", ondelete="CASCADE"), index=True)
    listing_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("commerce_listings.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(20))
    amount_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3), default="EUR", server_default="EUR")
    # where the value came from (adapter, pricing)
    source: Mapped[str] = mapped_column(String(40), default="", server_default="")
    recorded_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, server_default=func.now(), index=True)


class CommerceEvent(Base):
    """Append-only event and action log of the module: what happened, in which mode, with which outcome.

    Holds no secrets and no buyer addresses – ``data`` is for ids, amounts and reasons only."""

    __tablename__ = "commerce_events"
    __table_args__ = (
        UniqueConstraint("idempotency_key", name="uq_commerce_events_key"),
        CheckConstraint(_in("outcome", EVENT_OUTCOMES), name="ck_commerce_events_outcome"),
        CheckConstraint(_in("mode", MODES), name="ck_commerce_events_mode"),
    )
    id: Mapped[int] = mapped_column(PortableBigInt, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, server_default=func.now(), index=True)
    kind: Mapped[str] = mapped_column(String(60), index=True)  # e.g. "listing.create", "supplier_order.create"
    # product|listing|order|supplier_order|inquiry
    entity_type: Mapped[str] = mapped_column(String(30), default="", server_default="")
    entity_id: Mapped[str] = mapped_column(String(100), default="", server_default="", index=True)
    mode: Mapped[str] = mapped_column(String(10))
    outcome: Mapped[str] = mapped_column(String(10))
    actor: Mapped[str] = mapped_column(String(120), default="", server_default="")
    message: Mapped[str] = mapped_column(Text, default="", server_default="")
    data: Mapped[dict[str, Any]] = mapped_column(PortableJSON, default=dict, server_default=text("'{}'"))
    idempotency_key: Mapped[str | None] = mapped_column(String(100))  # NULL for plain observations


class CommerceInquiry(Base):
    """A buyer message from a marketplace (question, complaint, return request)."""

    __tablename__ = "commerce_inquiries"
    __table_args__ = (
        UniqueConstraint("marketplace", "external_message_id", name="uq_commerce_inquiries_marketplace_msg"),
        CheckConstraint(_in("status", INQUIRY_STATUSES), name="ck_commerce_inquiries_status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=new_id)
    marketplace: Mapped[str] = mapped_column(String(40))
    external_message_id: Mapped[str] = mapped_column(String(100))
    order_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("commerce_orders.id", ondelete="SET NULL"), index=True
    )
    buyer_ref: Mapped[str] = mapped_column(String(120), default="", server_default="")
    subject: Mapped[str] = mapped_column(String(300), default="", server_default="")
    body: Mapped[str] = mapped_column(Text, default="", server_default="")
    status: Mapped[str] = mapped_column(String(20), default="open", server_default="open", index=True)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    answered_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), default=utcnow, server_default=func.now(), onupdate=utcnow
    )


COMMERCE_TABLES = [
    CommerceProduct.__table__,
    CommerceListing.__table__,
    CommerceOrder.__table__,
    CommerceSupplierOrder.__table__,
    CommercePricePoint.__table__,
    CommerceEvent.__table__,
    CommerceInquiry.__table__,
]
