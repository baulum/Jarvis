"""Port of a marketplace (first implementation: eBay, Teil 3).

The internal SKU (``ListingDraft.sku``, unique in ``commerce_listings``) is the idempotency key of a listing: the
implementation must address the provider's offer by this SKU, so creating the same SKU twice can never produce a
second live offer. Template methods in the base class validate the SKU / key and ask the guard before the
implementation runs. ``pause_listing`` is a safety action and stays possible during an emergency stop.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import ClassVar

from jarvis.commerce.guards import CommerceGuard
from jarvis.commerce.types import (
    ListingDraft,
    ListingResult,
    MarketplaceOrder,
    TrackingUpload,
    TrackingUploadResult,
    validate_key,
    validate_sku,
)


class MarketplaceAdapter(ABC):
    marketplace: ClassVar[str] = ""  # stable id, stored in commerce_listings.marketplace / commerce_orders.marketplace

    def __init__(self, guard: CommerceGuard) -> None:
        if not self.marketplace:
            raise TypeError(f"{type(self).__name__} muss 'marketplace' setzen")
        self.guard = guard

    # ------------------------------------------------------------------ reading
    @abstractmethod
    async def fetch_orders(self, since: datetime, until: datetime | None = None) -> list[MarketplaceOrder]:
        """Orders created in ``[since, until)`` (``until`` None = now). Timestamps must carry a time zone."""

    # ------------------------------------------------------------------ writing
    async def create_listing(self, draft: ListingDraft) -> ListingResult:
        validate_sku(draft.sku)
        self.guard.require_write(f"{self.marketplace}.create_listing")
        return self._check(draft.sku, await self._create_listing(draft))

    async def update_listing(self, draft: ListingDraft) -> ListingResult:
        validate_sku(draft.sku)
        self.guard.require_write(f"{self.marketplace}.update_listing")
        return self._check(draft.sku, await self._update_listing(draft))

    async def pause_listing(self, sku: str) -> ListingResult:
        validate_sku(sku)
        self.guard.require_write(f"{self.marketplace}.pause_listing", safety_action=True)
        return self._check(sku, await self._pause_listing(sku))

    async def upload_tracking(self, upload: TrackingUpload, *, idempotency_key: str) -> TrackingUploadResult:
        validate_key(idempotency_key)
        self.guard.require_write(f"{self.marketplace}.upload_tracking")
        result = await self._upload_tracking(upload, idempotency_key)
        if result.idempotency_key != idempotency_key or result.external_order_id != upload.external_order_id:
            raise RuntimeError(f"{self.marketplace}: Antwort gehört zu einem anderen Tracking-Upload")
        return result

    def _check(self, sku: str, result: ListingResult) -> ListingResult:
        if result.sku != sku:
            raise RuntimeError(f"{self.marketplace}: Antwort für SKU {result.sku!r} statt {sku!r}")
        return result

    # ------------------------------------------------------------------ provider calls
    @abstractmethod
    async def _create_listing(self, draft: ListingDraft) -> ListingResult: ...

    @abstractmethod
    async def _update_listing(self, draft: ListingDraft) -> ListingResult: ...

    @abstractmethod
    async def _pause_listing(self, sku: str) -> ListingResult: ...

    @abstractmethod
    async def _upload_tracking(self, upload: TrackingUpload, idempotency_key: str) -> TrackingUploadResult: ...
