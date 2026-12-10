"""Supplier and marketplace ports. Implementations (CJdropshipping, eBay) follow in Teil 2 and Teil 3."""

from jarvis.commerce.adapters.base import (
    AdapterError,
    AdapterNotConfigured,
    AdapterNotFound,
    PermanentAdapterError,
    RetryableAdapterError,
)
from jarvis.commerce.adapters.marketplace import MarketplaceAdapter
from jarvis.commerce.adapters.supplier import SupplierAdapter

__all__ = [
    "AdapterError",
    "AdapterNotConfigured",
    "AdapterNotFound",
    "MarketplaceAdapter",
    "PermanentAdapterError",
    "RetryableAdapterError",
    "SupplierAdapter",
]
