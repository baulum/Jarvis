"""Errors shared by all commerce adapters.

The pipeline (Teil 6) decides by type: ``RetryableAdapterError`` → try again later with the same idempotency key,
``PermanentAdapterError`` → stop and report, ``AdapterNotFound`` → the object is gone at the provider.
``CommerceBlocked`` (guards) is not an adapter error: the call never reached the provider.
"""

from __future__ import annotations


class AdapterError(RuntimeError):
    def __init__(self, provider: str, message: str, *, code: str = "") -> None:
        super().__init__(f"{provider}: {message}" + (f" [{code}]" if code else ""))
        self.provider = provider
        self.code = code


class RetryableAdapterError(AdapterError):
    """Timeout, rate limit, 5xx – the same call may succeed later."""


class PermanentAdapterError(AdapterError):
    """Rejected request (validation, missing permission, duplicate) – repeating it will not help."""


class AdapterNotFound(PermanentAdapterError):
    """Product, order or listing does not exist (any more) at the provider."""


class AdapterNotConfigured(PermanentAdapterError):
    """Credentials missing in the Keychain (names listed in ``missing``)."""

    def __init__(self, provider: str, missing: list[str]) -> None:
        super().__init__(provider, "Zugangsdaten fehlen im Schlüsselbund: " + ", ".join(missing))
        self.missing = missing
