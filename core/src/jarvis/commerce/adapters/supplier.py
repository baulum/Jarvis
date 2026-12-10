"""Port of a supplier (first implementation: CJdropshipping, Teil 2).

Each method corresponds to a documented provider endpoint (``docs/commerce/API_ENDPOINTS.md``); no method exists
"just in case". Reading methods are abstract. ``create_order`` is a template method: the base class enforces the
idempotency key and the guard (emergency stop, kill switch, dry run) **before** the implementation runs, so no
adapter can forget either. The implementation must send the key to the provider as its unique order reference
(CJ: rejects a second order with the same reference) – that is what makes a retry after a crash safe.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from jarvis.commerce.guards import CommerceGuard
from jarvis.commerce.types import (
    ProductPage,
    ProductQuery,
    ShippingQuote,
    ShippingQuoteRequest,
    StockLevel,
    SupplierOrderRequest,
    SupplierOrderResult,
    SupplierOrderStatus,
    SupplierProduct,
    TrackingInfo,
    validate_key,
)


class SupplierAdapter(ABC):
    supplier: ClassVar[str] = ""  # stable id, stored in commerce_products.source / commerce_supplier_orders.supplier
    # Longest order reference the provider accepts (None = no known limit). Set from the provider's documentation.
    max_idempotency_key_length: ClassVar[int | None] = None

    def __init__(self, guard: CommerceGuard) -> None:
        if not self.supplier:
            raise TypeError(f"{type(self).__name__} muss 'supplier' setzen")
        self.guard = guard

    # ------------------------------------------------------------------ reading
    @abstractmethod
    async def search_products(self, query: ProductQuery) -> ProductPage:
        """Product search (keyword/category, paged)."""

    @abstractmethod
    async def get_product(self, product_id: str) -> SupplierProduct:
        """Product detail with all variants."""

    @abstractmethod
    async def get_stock(self, variant_id: str) -> list[StockLevel]:
        """Stock of one variant per warehouse."""

    @abstractmethod
    async def quote_shipping(self, request: ShippingQuoteRequest) -> list[ShippingQuote]:
        """Price and delivery time of every shipping method to the destination country."""

    @abstractmethod
    async def get_order_status(self, supplier_order_id: str) -> SupplierOrderStatus:
        """Current state of an order placed with this supplier."""

    @abstractmethod
    async def get_tracking(self, supplier_order_id: str) -> list[TrackingInfo]:
        """Tracking numbers of an order (empty while nothing has shipped)."""

    # ------------------------------------------------------------------ writing
    async def create_order(self, order: SupplierOrderRequest, *, idempotency_key: str) -> SupplierOrderResult:
        """Place an order. ``idempotency_key`` is mandatory (keyword-only) and goes to the provider unchanged."""
        validate_key(idempotency_key, self.max_idempotency_key_length)
        self.guard.require_write(f"{self.supplier}.create_order")
        result = await self._create_order(order, idempotency_key)
        if result.idempotency_key != idempotency_key:
            raise RuntimeError(f"{self.supplier}: Antwort gehört zu einem anderen Idempotenz-Schlüssel")
        return result

    @abstractmethod
    async def _create_order(self, order: SupplierOrderRequest, idempotency_key: str) -> SupplierOrderResult:
        """Provider call; only reached after key validation and guard."""
