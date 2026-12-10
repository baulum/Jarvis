"""Value types shared by the supplier and marketplace adapters.

Plain frozen dataclasses that validate themselves: an adapter can only hand back (and a caller can only hand in)
well-formed data – money as ``Decimal`` with an ISO currency, countries as ISO 3166-1 alpha-2, quantities > 0,
SKUs in the internal format. Provider-specific details stay inside the adapter implementations.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Literal

_CURRENCY = re.compile(r"^[A-Z]{3}$")
_COUNTRY = re.compile(r"^[A-Z]{2}$")
# Internal SKU = the idempotency key of a listing on every marketplace. PJE's own format, independent of a provider.
SKU_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,49}$")
# Idempotency keys for supplier orders / tracking uploads (deterministic, see ``idempotency_key``).
KEY_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")

SupplierOrderState = Literal[
    "created", "awaiting_payment", "processing", "shipped", "delivered", "cancelled", "failed", "unknown"
]
ListingState = Literal["active", "paused", "ended", "error"]


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise ValueError(message)


def validate_sku(sku: str) -> str:
    _require(isinstance(sku, str) and bool(SKU_PATTERN.match(sku)), f"ungültige SKU: {sku!r}")
    return sku


def validate_key(key: str, max_length: int | None = None) -> str:
    _require(isinstance(key, str) and bool(KEY_PATTERN.match(key)), f"ungültiger Idempotenz-Schlüssel: {key!r}")
    if max_length is not None:
        _require(len(key) <= max_length, f"Idempotenz-Schlüssel länger als {max_length} Zeichen")
    return key


def idempotency_key(prefix: str, *parts: str) -> str:
    """Deterministic key from the identifying parts (e.g. marketplace, order id, supplier): a retry after a crash
    produces the same key, so the provider (or our unique constraint) rejects the second attempt.

    ``prefix`` + 32 hex characters – short enough for providers that cap the length of their reference field."""
    _require(bool(re.fullmatch(r"[a-z]{2,10}", prefix)), f"ungültiges Präfix: {prefix!r}")
    _require(bool(parts) and all(isinstance(p, str) and p for p in parts), "Schlüsselteile fehlen")
    digest = hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:32]
    return f"{prefix}-{digest}"


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        _require(isinstance(self.amount, Decimal), "Betrag muss Decimal sein")
        _require(self.amount.is_finite() and self.amount >= 0, f"ungültiger Betrag: {self.amount}")
        _require(bool(_CURRENCY.match(self.currency)), f"ungültige Währung: {self.currency!r}")

    @property
    def cents(self) -> int:
        """Amount in minor units (two decimals), rounded half-even as the database stores it."""
        return int((self.amount * 100).quantize(Decimal(1)))


@dataclass(frozen=True)
class Address:
    """Shipping address of a buyer (personal data: only for fulfilment, see ARCHITEKTUR_IST › Datenschutz)."""

    name: str
    street1: str
    postal_code: str
    city: str
    country_code: str
    street2: str = ""
    state: str = ""
    phone: str = ""

    def __post_init__(self) -> None:
        for name in ("name", "street1", "postal_code", "city"):
            _require(bool(getattr(self, name).strip()), f"Adresse: {name} fehlt")
        _require(bool(_COUNTRY.match(self.country_code)), f"ungültiger Ländercode: {self.country_code!r}")


# --------------------------------------------------------------------------- supplier side
@dataclass(frozen=True)
class ProductQuery:
    keyword: str = ""
    category_id: str = ""
    ship_to_country: str = ""
    page: int = 1
    page_size: int = 20

    def __post_init__(self) -> None:
        _require(bool(self.keyword.strip() or self.category_id.strip()), "Suchbegriff oder Kategorie nötig")
        _require(self.page >= 1, "page beginnt bei 1")
        _require(1 <= self.page_size <= 200, "page_size muss zwischen 1 und 200 liegen")
        _require(not self.ship_to_country or bool(_COUNTRY.match(self.ship_to_country)), "ungültiger Ländercode")


@dataclass(frozen=True)
class SupplierProductSummary:
    product_id: str
    title: str
    category: str = ""
    price: Money | None = None
    image_url: str = ""

    def __post_init__(self) -> None:
        _require(bool(self.product_id), "product_id fehlt")


@dataclass(frozen=True)
class ProductPage:
    items: tuple[SupplierProductSummary, ...]
    page: int
    page_size: int
    total: int | None = None


@dataclass(frozen=True)
class SupplierVariant:
    variant_id: str
    sku: str  # the supplier's own SKU (not our internal one)
    title: str
    price: Money
    weight_g: int | None = None

    def __post_init__(self) -> None:
        _require(bool(self.variant_id), "variant_id fehlt")
        _require(self.weight_g is None or self.weight_g >= 0, "Gewicht negativ")


@dataclass(frozen=True)
class SupplierProduct:
    product_id: str
    title: str
    category: str
    description: str
    variants: tuple[SupplierVariant, ...]
    image_urls: tuple[str, ...] = ()
    attributes: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require(bool(self.product_id), "product_id fehlt")
        _require(bool(self.variants), "Produkt ohne Variante")


@dataclass(frozen=True)
class StockLevel:
    variant_id: str
    quantity: int
    warehouse: str = ""  # warehouse or country the stock sits in, as the supplier names it

    def __post_init__(self) -> None:
        _require(self.quantity >= 0, "Bestand negativ")


@dataclass(frozen=True)
class ShippingQuoteRequest:
    variant_id: str
    quantity: int
    ship_to_country: str
    ship_from_country: str = ""

    def __post_init__(self) -> None:
        _require(bool(self.variant_id), "variant_id fehlt")
        _require(self.quantity > 0, "Menge muss > 0 sein")
        _require(bool(_COUNTRY.match(self.ship_to_country)), "ungültiges Zielland")
        _require(not self.ship_from_country or bool(_COUNTRY.match(self.ship_from_country)), "ungültiges Startland")


@dataclass(frozen=True)
class ShippingQuote:
    method: str
    cost: Money
    min_days: int | None = None
    max_days: int | None = None

    def __post_init__(self) -> None:
        _require(bool(self.method), "Versandart fehlt")
        lo, hi = self.min_days, self.max_days
        _require(lo is None or lo >= 0, "min_days negativ")
        _require(hi is None or hi >= 0, "max_days negativ")
        _require(lo is None or hi is None or lo <= hi, "min_days > max_days")


@dataclass(frozen=True)
class SupplierOrderLine:
    variant_id: str
    quantity: int

    def __post_init__(self) -> None:
        _require(bool(self.variant_id), "variant_id fehlt")
        _require(self.quantity > 0, "Menge muss > 0 sein")


@dataclass(frozen=True)
class SupplierOrderRequest:
    lines: tuple[SupplierOrderLine, ...]
    shipping_address: Address
    shipping_method: str

    def __post_init__(self) -> None:
        _require(bool(self.lines), "Bestellung ohne Position")
        _require(bool(self.shipping_method), "Versandart fehlt")


@dataclass(frozen=True)
class SupplierOrderResult:
    supplier_order_id: str
    idempotency_key: str
    state: SupplierOrderState
    total: Money | None = None

    def __post_init__(self) -> None:
        _require(bool(self.supplier_order_id), "supplier_order_id fehlt")


@dataclass(frozen=True)
class SupplierOrderStatus:
    supplier_order_id: str
    state: SupplierOrderState
    raw_status: str = ""  # the supplier's own status word, for the log


@dataclass(frozen=True)
class TrackingInfo:
    tracking_number: str
    carrier: str
    raw_status: str = ""
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        _require(bool(self.tracking_number.strip()), "Sendungsnummer fehlt")
        _require(bool(self.carrier.strip()), "Versanddienstleister fehlt")


# --------------------------------------------------------------------------- marketplace side
@dataclass(frozen=True)
class ListingDraft:
    """What a listing should look like. ``sku`` (internal, unique) is the idempotency key on the marketplace:
    creating the same SKU twice updates instead of duplicating."""

    sku: str
    title: str
    description: str
    category_id: str
    price: Money
    quantity: int
    image_urls: tuple[str, ...] = ()
    condition: str = "NEW"
    aspects: Mapping[str, tuple[str, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        validate_sku(self.sku)
        _require(bool(self.title.strip()), "Titel fehlt")
        _require(bool(self.category_id), "Kategorie fehlt")
        _require(self.quantity >= 0, "Menge negativ")
        _require(self.price.amount > 0, "Preis muss > 0 sein")


@dataclass(frozen=True)
class ListingResult:
    sku: str
    state: ListingState
    external_listing_id: str | None = None
    external_offer_id: str | None = None

    def __post_init__(self) -> None:
        validate_sku(self.sku)


@dataclass(frozen=True)
class MarketplaceOrderLine:
    sku: str
    quantity: int
    unit_price: Money
    external_line_id: str = ""

    def __post_init__(self) -> None:
        _require(bool(self.sku), "SKU fehlt")
        _require(self.quantity > 0, "Menge muss > 0 sein")


@dataclass(frozen=True)
class MarketplaceOrder:
    external_order_id: str
    created_at: datetime
    lines: tuple[MarketplaceOrderLine, ...]
    total: Money
    buyer_ref: str = ""  # marketplace user name / id, no further personal data
    shipping_address: Address | None = None
    raw_status: str = ""

    def __post_init__(self) -> None:
        _require(bool(self.external_order_id), "external_order_id fehlt")
        _require(self.created_at.tzinfo is not None, "created_at braucht eine Zeitzone")
        _require(bool(self.lines), "Bestellung ohne Position")


@dataclass(frozen=True)
class TrackingUpload:
    external_order_id: str
    tracking: TrackingInfo
    line_ids: tuple[str, ...] = ()  # empty = all lines of the order
    shipped_at: datetime | None = None

    def __post_init__(self) -> None:
        _require(bool(self.external_order_id), "external_order_id fehlt")


@dataclass(frozen=True)
class TrackingUploadResult:
    external_order_id: str
    idempotency_key: str
    external_fulfillment_id: str | None = None
