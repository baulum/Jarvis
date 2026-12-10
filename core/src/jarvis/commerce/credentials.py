"""Access to the CJdropshipping and eBay credentials – only through the existing Jarvis secret store.

``jarvis.secrets.secret_store`` (macOS Keychain / Windows Credential Manager / Secret Service, or
``JARVIS_SECRET_<NAME>`` environment variables on a server) is the single place for the values. This module never
writes them to a file, the database, a log line or an API answer: ``status()`` reports only whether an entry exists,
and ``Secret`` hides its value in ``repr``/``str`` so it cannot leak through logging or an exception message.

Setting a value: ``jarvisctl secret set commerce-cj-api-key`` (names in ``CommerceConfig.credentials``).
Tokens that the adapters obtain later (CJ access/refresh token, Teil 2) are stored with ``store_token``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

from jarvis.commerce.config import CredentialsCfg
from jarvis.secrets import MissingSecretError, secret_store

Provider = Literal["cjdropshipping", "ebay"]


class SecretBackend(Protocol):
    def get(self, name: str) -> str | None: ...

    def set(self, name: str, value: str) -> None: ...

    def exists(self, name: str) -> bool: ...


@dataclass(frozen=True)
class Secret:
    """A secret value that never shows up in ``repr``/``str`` (logs, tracebacks, f-strings)."""

    name: str
    _value: str = field(repr=False)

    def reveal(self) -> str:
        """The plain value – only to put it into the outgoing request header/body, never into anything stored."""
        return self._value

    def __str__(self) -> str:
        return f"<Secret {self.name}>"

    __repr__ = __str__


# Which entries each provider needs before an adapter can talk to it at all. The access/refresh tokens of CJ are
# obtained from the API key (Teil 2) and therefore not required up front.
REQUIRED: dict[Provider, tuple[str, ...]] = {
    "cjdropshipping": ("cj_api_key",),
    "ebay": ("ebay_client_id", "ebay_client_secret", "ebay_refresh_token"),
}
TOKEN_FIELDS = frozenset({"cj_access_token", "cj_refresh_token", "ebay_refresh_token"})


class CommerceCredentials:
    def __init__(self, names: CredentialsCfg, backend: SecretBackend | None = None) -> None:
        self.names = names
        self.backend: SecretBackend = backend if backend is not None else secret_store

    def _name(self, key: str) -> str:
        if key not in CredentialsCfg.model_fields:
            raise KeyError(f"unbekannter Zugangsdaten-Schlüssel: {key}")
        name: str = getattr(self.names, key)
        return name

    def get(self, key: str) -> Secret | None:
        name = self._name(key)
        value = self.backend.get(name)
        return Secret(name, value) if value else None

    def require(self, key: str) -> Secret:
        secret = self.get(key)
        if secret is None:
            raise MissingSecretError(self._name(key))
        return secret

    def store_token(self, key: str, value: str) -> None:
        """Persist a token the API handed out (only token fields; API keys and client secrets are set by Sir)."""
        if key not in TOKEN_FIELDS:
            raise ValueError(f"{key} ist kein Token-Feld und wird nur von Sir gesetzt")
        self.backend.set(self._name(key), value)

    def missing(self, provider: Provider) -> list[str]:
        """Keychain names that still have to be set for ``provider``."""
        return [self._name(k) for k in REQUIRED[provider] if not self.backend.exists(self._name(k))]

    def status(self) -> dict[str, dict[str, bool]]:
        """For UI/API: per provider, per Keychain name, whether it is set. Never contains a value."""
        return {
            provider: {self._name(k): self.backend.exists(self._name(k)) for k in keys}
            for provider, keys in REQUIRED.items()
        }
