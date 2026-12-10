"""Adapter ports: contract (method set, mandatory idempotency keys), guard in front of every write, value types.

The fake adapters below exist only in the tests; they record whether the provider call was reached.
"""

from __future__ import annotations

import inspect
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from jarvis.commerce.adapters import MarketplaceAdapter, SupplierAdapter
from jarvis.commerce.guards import CommerceBlocked, DryRunBlocked
from jarvis.commerce.types import (
    Address,
    ListingDraft,
    ListingResult,
    MarketplaceOrder,
    MarketplaceOrderLine,
    Money,
    ProductPage,
    ProductQuery,
    ShippingQuote,
    ShippingQuoteRequest,
    StockLevel,
    SupplierOrderLine,
    SupplierOrderRequest,
    SupplierOrderResult,
    SupplierOrderStatus,
    SupplierProduct,
    SupplierVariant,
    TrackingInfo,
    TrackingUpload,
    TrackingUploadResult,
    idempotency_key,
)

from .conftest import CORE, Flag, make_guard

DOCS = CORE.parent / "docs" / "commerce"
EUR = "EUR"


def money(v: str) -> Money:
    return Money(Decimal(v), EUR)


ADDRESS = Address(
    name="Erika Muster", street1="Musterweg 1", postal_code="12345", city="Musterstadt", country_code="DE"
)
ORDER = SupplierOrderRequest(lines=(SupplierOrderLine("V1", 1),), shipping_address=ADDRESS, shipping_method="Standard")


class FakeSupplier(SupplierAdapter):
    supplier = "fake-supplier"
    max_idempotency_key_length = 50

    def __init__(self, *a: object, wrong_key: bool = False, **kw: object) -> None:
        super().__init__(*a, **kw)  # type: ignore[arg-type]
        self.calls: list[tuple[str, object]] = []
        self.wrong_key = wrong_key

    async def search_products(self, query: ProductQuery) -> ProductPage:
        return ProductPage(items=(), page=query.page, page_size=query.page_size, total=0)

    async def get_product(self, product_id: str) -> SupplierProduct:
        variant = SupplierVariant("V1", "SUP-1", "Rot", money("4.50"))
        return SupplierProduct(product_id, "Titel", "Küche", "", (variant,))

    async def get_stock(self, variant_id: str) -> list[StockLevel]:
        return [StockLevel(variant_id, 7, "DE")]

    async def quote_shipping(self, request: ShippingQuoteRequest) -> list[ShippingQuote]:
        return [ShippingQuote("Standard", money("1.99"), 2, 4)]

    async def get_order_status(self, supplier_order_id: str) -> SupplierOrderStatus:
        return SupplierOrderStatus(supplier_order_id, "processing", "IN_PROGRESS")

    async def get_tracking(self, supplier_order_id: str) -> list[TrackingInfo]:
        return []

    async def _create_order(self, order: SupplierOrderRequest, idempotency_key: str) -> SupplierOrderResult:
        self.calls.append(("create_order", idempotency_key))
        return SupplierOrderResult("SO-1", "other-key" if self.wrong_key else idempotency_key, "created")


class FakeMarketplace(MarketplaceAdapter):
    marketplace = "fake-market"

    def __init__(self, *a: object, echo_sku: str | None = None, **kw: object) -> None:
        super().__init__(*a, **kw)  # type: ignore[arg-type]
        self.calls: list[tuple[str, str]] = []
        self.echo_sku = echo_sku

    async def fetch_orders(self, since: datetime, until: datetime | None = None) -> list[MarketplaceOrder]:
        return []

    def _result(self, sku: str, state: str) -> ListingResult:
        return ListingResult(self.echo_sku or sku, state, "L-1", "O-1")  # type: ignore[arg-type]

    async def _create_listing(self, draft: ListingDraft) -> ListingResult:
        self.calls.append(("create", draft.sku))
        return self._result(draft.sku, "active")

    async def _update_listing(self, draft: ListingDraft) -> ListingResult:
        self.calls.append(("update", draft.sku))
        return self._result(draft.sku, "active")

    async def _pause_listing(self, sku: str) -> ListingResult:
        self.calls.append(("pause", sku))
        return self._result(sku, "paused")

    async def _upload_tracking(self, upload: TrackingUpload, idempotency_key: str) -> TrackingUploadResult:
        self.calls.append(("tracking", idempotency_key))
        return TrackingUploadResult(upload.external_order_id, idempotency_key, "F-1")


def draft(sku: str = "PJE-0001") -> ListingDraft:
    return ListingDraft(sku=sku, title="Bambus-Schneidebrett", description="", category_id="20625", price=money("19.99"),
                        quantity=3)  # fmt: skip


# --------------------------------------------------------------------------- contract
def test_supplier_contract() -> None:
    assert SupplierAdapter.__abstractmethods__ == {
        "search_products", "get_product", "get_stock", "quote_shipping", "get_order_status", "get_tracking",
        "_create_order",
    }  # fmt: skip
    param = inspect.signature(SupplierAdapter.create_order).parameters["idempotency_key"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY and param.default is inspect.Parameter.empty


def test_marketplace_contract() -> None:
    assert MarketplaceAdapter.__abstractmethods__ == {
        "fetch_orders", "_create_listing", "_update_listing", "_pause_listing", "_upload_tracking",
    }  # fmt: skip
    public = {"create_listing", "update_listing", "pause_listing", "fetch_orders", "upload_tracking"}
    assert public <= set(dir(MarketplaceAdapter))
    param = inspect.signature(MarketplaceAdapter.upload_tracking).parameters["idempotency_key"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY and param.default is inspect.Parameter.empty
    assert "sku" in inspect.signature(ListingDraft).parameters
    assert inspect.signature(ListingDraft).parameters["sku"].default is inspect.Parameter.empty


def test_bases_cannot_be_instantiated(tmp_path: Path) -> None:
    guard = make_guard(tmp_path)
    with pytest.raises(TypeError):
        SupplierAdapter(guard)  # type: ignore[abstract]
    with pytest.raises(TypeError):
        MarketplaceAdapter(guard)  # type: ignore[abstract]


def test_adapter_needs_provider_id(tmp_path: Path) -> None:
    class Nameless(FakeSupplier):
        supplier = ""

    with pytest.raises(TypeError, match="supplier"):
        Nameless(make_guard(tmp_path))


def test_every_interface_method_is_mapped_in_api_docs() -> None:
    doc = (DOCS / "API_ENDPOINTS.md").read_text(encoding="utf-8")
    methods = {
        "search_products", "get_product", "get_stock", "quote_shipping", "create_order", "get_order_status",
        "get_tracking", "create_listing", "update_listing", "pause_listing", "fetch_orders", "upload_tracking",
    }  # fmt: skip
    missing = {m for m in methods if f"`{m}`" not in doc}
    assert not missing, f"in API_ENDPOINTS.md nicht zugeordnet: {missing}"
    assert "noch nicht verifiziert" in doc


# --------------------------------------------------------------------------- supplier writes
async def test_create_order_forwards_key_in_sandbox(tmp_path: Path) -> None:
    adapter = FakeSupplier(make_guard(tmp_path, mode="sandbox"))
    key = idempotency_key("so", "ebay", "12-34567-89012", "fake-supplier")
    result = await adapter.create_order(ORDER, idempotency_key=key)
    assert result.idempotency_key == key
    assert adapter.calls == [("create_order", key)]


async def test_create_order_requires_key(tmp_path: Path) -> None:
    adapter = FakeSupplier(make_guard(tmp_path, mode="sandbox"))
    with pytest.raises(TypeError):
        await adapter.create_order(ORDER)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        await adapter.create_order(ORDER, "so-1")  # type: ignore[misc]
    for bad in ("", " ", "mit leerzeichen", "ä-umlaut", "-leading", "x" * 51):
        with pytest.raises(ValueError):
            await adapter.create_order(ORDER, idempotency_key=bad)
    assert adapter.calls == []


@pytest.mark.parametrize(
    ("cfg", "kill", "error"),
    [
        ({"mode": "dry_run"}, False, DryRunBlocked),
        ({"mode": "sandbox", "emergency_stop": True}, False, CommerceBlocked),
        ({"mode": "sandbox"}, True, CommerceBlocked),
    ],
)
async def test_create_order_blocked_before_provider(
    tmp_path: Path, cfg: dict[str, object], kill: bool, error: type[Exception]
) -> None:
    adapter = FakeSupplier(make_guard(tmp_path, Flag(kill), **cfg))
    with pytest.raises(error):
        await adapter.create_order(ORDER, idempotency_key="so-1")
    assert adapter.calls == []


async def test_create_order_rejects_foreign_result(tmp_path: Path) -> None:
    adapter = FakeSupplier(make_guard(tmp_path, mode="sandbox"), wrong_key=True)
    with pytest.raises(RuntimeError, match="Idempotenz"):
        await adapter.create_order(ORDER, idempotency_key="so-1")


async def test_reading_is_allowed_in_dry_run_and_stop(tmp_path: Path) -> None:
    adapter = FakeSupplier(make_guard(tmp_path, emergency_stop=True))
    assert (await adapter.get_stock("V1"))[0].quantity == 7
    assert (await adapter.get_product("P1")).variants[0].price == money("4.50")


def test_idempotency_key_is_deterministic() -> None:
    a = idempotency_key("so", "ebay", "12-34567-89012", "cjdropshipping")
    assert a == idempotency_key("so", "ebay", "12-34567-89012", "cjdropshipping")
    assert a != idempotency_key("so", "ebay", "12-34567-89013", "cjdropshipping")
    assert a != idempotency_key("so", "ebay", "12-34567-8901", "2cjdropshipping")  # parts are separated
    assert re.fullmatch(r"so-[0-9a-f]{32}", a) and len(a) <= 50
    with pytest.raises(ValueError):
        idempotency_key("so")
    with pytest.raises(ValueError):
        idempotency_key("so", "")
    with pytest.raises(ValueError):
        idempotency_key("SO!", "x")


# --------------------------------------------------------------------------- marketplace writes
async def test_listing_writes_in_sandbox(tmp_path: Path) -> None:
    adapter = FakeMarketplace(make_guard(tmp_path, mode="sandbox"))
    assert (await adapter.create_listing(draft())).state == "active"
    assert (await adapter.update_listing(draft())).state == "active"
    assert (await adapter.pause_listing("PJE-0001")).state == "paused"
    assert adapter.calls == [("create", "PJE-0001"), ("update", "PJE-0001"), ("pause", "PJE-0001")]


async def test_listing_writes_blocked_in_dry_run(tmp_path: Path) -> None:
    adapter = FakeMarketplace(make_guard(tmp_path))
    with pytest.raises(DryRunBlocked):
        await adapter.create_listing(draft())
    with pytest.raises(DryRunBlocked):
        await adapter.pause_listing("PJE-0001")
    assert adapter.calls == []


async def test_pause_allowed_during_emergency_stop_but_not_kill_switch(tmp_path: Path) -> None:
    kill = Flag(False)
    adapter = FakeMarketplace(make_guard(tmp_path, kill, mode="sandbox", emergency_stop=True))
    with pytest.raises(CommerceBlocked, match="emergency_stop"):
        await adapter.create_listing(draft())
    assert (await adapter.pause_listing("PJE-0001")).state == "paused"
    kill.engaged = True
    with pytest.raises(CommerceBlocked, match="kill_switch"):
        await adapter.pause_listing("PJE-0001")
    assert adapter.calls == [("pause", "PJE-0001")]


async def test_sku_is_mandatory_and_validated(tmp_path: Path) -> None:
    adapter = FakeMarketplace(make_guard(tmp_path, mode="sandbox"))
    for bad in ("", "mit space", "x" * 51, "-lead", "ümlaut"):
        with pytest.raises(ValueError):
            draft(bad)
        with pytest.raises(ValueError):
            await adapter.pause_listing(bad)
    assert adapter.calls == []


async def test_listing_result_must_match_sku(tmp_path: Path) -> None:
    adapter = FakeMarketplace(make_guard(tmp_path, mode="sandbox"), echo_sku="PJE-9999")
    with pytest.raises(RuntimeError, match="SKU"):
        await adapter.create_listing(draft())


async def test_upload_tracking_requires_key(tmp_path: Path) -> None:
    adapter = FakeMarketplace(make_guard(tmp_path, mode="sandbox"))
    upload = TrackingUpload("12-34567-89012", TrackingInfo("00340434161234567890", "DHL"))
    with pytest.raises(TypeError):
        await adapter.upload_tracking(upload)  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        await adapter.upload_tracking(upload, idempotency_key="")
    key = idempotency_key("tr", "ebay", "12-34567-89012", "00340434161234567890")
    result = await adapter.upload_tracking(upload, idempotency_key=key)
    assert result.external_fulfillment_id == "F-1"
    assert adapter.calls == [("tracking", key)]


# --------------------------------------------------------------------------- value types
def test_money_rules() -> None:
    assert money("19.99").cents == 1999
    assert Money(Decimal("0.005"), EUR).cents == 0  # half-even
    with pytest.raises(ValueError):
        Money(19.99, EUR)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        money("-1")
    with pytest.raises(ValueError):
        Money(Decimal("NaN"), EUR)
    with pytest.raises(ValueError):
        Money(Decimal(1), "eur")


def test_value_type_validation() -> None:
    with pytest.raises(ValueError):
        Address(name="A", street1="B", postal_code="1", city="C", country_code="DEU")
    with pytest.raises(ValueError):
        ProductQuery()
    with pytest.raises(ValueError):
        ProductQuery(keyword="x", page_size=500)
    with pytest.raises(ValueError):
        ShippingQuoteRequest("V1", 0, "DE")
    with pytest.raises(ValueError):
        ShippingQuote("Std", money("1"), 5, 2)
    with pytest.raises(ValueError):
        SupplierOrderRequest(lines=(), shipping_address=ADDRESS, shipping_method="Std")
    with pytest.raises(ValueError):
        SupplierProduct("P1", "T", "C", "", ())
    with pytest.raises(ValueError):
        ListingDraft(sku="PJE-1", title="T", description="", category_id="1", price=money("0"), quantity=1)
    with pytest.raises(ValueError):
        TrackingInfo(" ", "DHL")
    line = MarketplaceOrderLine("PJE-1", 1, money("19.99"))
    with pytest.raises(ValueError):
        MarketplaceOrder("1", datetime(2026, 12, 10), (line,), money("19.99"))
    assert MarketplaceOrder("1", datetime(2026, 12, 10, tzinfo=UTC), (line,), money("19.99")).total.cents == 1999
