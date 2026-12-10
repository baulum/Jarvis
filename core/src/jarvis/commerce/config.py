"""Configuration of Jarvis Commerce (``config/commerce.yaml``).

A file of its own on purpose: ``Settings`` in ``jarvis.config`` forbids unknown keys, so a ``commerce:`` section in
``jarvis.yaml`` would stop the core from starting. Overrides per environment use the prefix ``JARVIS_COMMERCE__``
(one underscore after JARVIS) – ``JARVIS__COMMERCE__…`` would be applied to ``jarvis.yaml`` and break it as well.

Safety defaults: mode ``dry_run``, no tax status, no spending/order limits. ``live`` is refused until the tax status
and every limit are set explicitly (``live_blockers``). Money is ``Decimal`` in euros (never float).
Secrets are not part of this file – only the names of the Keychain entries (see ``jarvis.commerce.credentials``).
"""

from __future__ import annotations

import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from jarvis.config import CONFIG_DIR

CONFIG_FILE = "commerce.yaml"
ENV_PREFIX = "JARVIS_COMMERCE__"

Mode = Literal["dry_run", "sandbox", "live"]
TaxStatus = Literal["unset", "kleinunternehmer", "regelbesteuert"]

# Categories that are never listed (product safety, approvals, liability). Matched case-insensitively against the
# category path / title by the compliance step (Teil 5); kept as plain words so Sir can extend the list in the YAML.
DEFAULT_EXCLUDED_CATEGORIES: tuple[str, ...] = (
    "Akkus",
    "Batterien",
    "Netzteile",
    "Kosmetik",
    "Lebensmittel",
    "Medizinprodukte",
    "Spielzeug",
    "sicherheitsrelevante Fahrzeugteile",
)

# Same rule as jarvis.secrets (Keychain account names).
_SECRET_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TaxCfg(_Strict):
    """Tax status of PJE Systems as Sir sets it. Nothing is assumed: ``unset`` blocks live operation.

    ``regelbesteuert`` needs the VAT rate that applies to the sales (``vat_rate_pct``); ``kleinunternehmer`` must not
    carry one. Which rate is right is a question for the tax adviser, not for this code."""

    status: TaxStatus = "unset"
    vat_rate_pct: Decimal | None = Field(default=None, ge=0, le=100)
    note: str = ""  # free text, e.g. who confirmed it and when

    @model_validator(mode="after")
    def _consistent(self) -> TaxCfg:
        if self.status == "regelbesteuert" and self.vat_rate_pct is None:
            raise ValueError("tax.status 'regelbesteuert' braucht tax.vat_rate_pct")
        if self.status != "regelbesteuert" and self.vat_rate_pct is not None:
            raise ValueError("tax.vat_rate_pct ist nur bei tax.status 'regelbesteuert' erlaubt")
        return self


class LimitsCfg(_Strict):
    """Spending and order limits. ``None`` = not set (live operation stays blocked until all are set)."""

    max_order_value_eur: Decimal | None = Field(default=None, gt=0)  # one supplier order (goods + shipping)
    max_daily_spend_eur: Decimal | None = Field(default=None, gt=0)  # all supplier orders of one day
    max_orders_per_day: int | None = Field(default=None, gt=0)  # supplier orders per day
    max_open_supplier_orders: int | None = Field(default=None, gt=0)  # placed but not yet shipped

    @model_validator(mode="after")
    def _order_within_day(self) -> LimitsCfg:
        if (
            self.max_order_value_eur is not None
            and self.max_daily_spend_eur is not None
            and self.max_order_value_eur > self.max_daily_spend_eur
        ):
            raise ValueError("limits.max_order_value_eur darf nicht über limits.max_daily_spend_eur liegen")
        return self

    def missing(self) -> list[str]:
        return [name for name in type(self).model_fields if getattr(self, name) is None]


class CredentialsCfg(_Strict):
    """Keychain account names (service ``jarvis``) – never the values. Set with ``jarvisctl secret set <name>``."""

    cj_api_key: str = "commerce-cj-api-key"
    cj_access_token: str = "commerce-cj-access-token"  # noqa: S105 - Keychain account name, not a value
    cj_refresh_token: str = "commerce-cj-refresh-token"  # noqa: S105 - Keychain account name, not a value
    ebay_client_id: str = "commerce-ebay-client-id"
    ebay_client_secret: str = "commerce-ebay-client-secret"  # noqa: S105 - Keychain account name, not a value
    ebay_refresh_token: str = "commerce-ebay-refresh-token"  # noqa: S105 - Keychain account name, not a value

    @field_validator("*")
    @classmethod
    def _name(cls, v: str) -> str:
        if not _SECRET_NAME.match(v):
            raise ValueError(f"ungültiger Schlüsselbund-Name: {v!r}")
        return v


class CommerceConfig(_Strict):
    mode: Mode = "dry_run"
    emergency_stop: bool = False  # True: no external write at all (see jarvis.commerce.guards)
    currency: Literal["EUR"] = "EUR"
    min_contribution_eur: Decimal = Field(default=Decimal("5.00"), ge=0)  # Deckungsbeitrag per sale
    min_margin_pct: Decimal = Field(default=Decimal("25"), ge=0, lt=100)  # Deckungsbeitrag / Verkaufspreis
    max_delivery_business_days: int = Field(default=5, ge=1, le=60)
    excluded_categories: tuple[str, ...] = DEFAULT_EXCLUDED_CATEGORIES
    daily_listing_limit: int = Field(default=100, ge=0)  # new listings per day; 0 = none
    tax: TaxCfg = Field(default_factory=TaxCfg)
    limits: LimitsCfg = Field(default_factory=LimitsCfg)
    credentials: CredentialsCfg = Field(default_factory=CredentialsCfg)

    @field_validator("excluded_categories", mode="before")
    @classmethod
    def _categories(cls, v: Any) -> Any:
        if isinstance(v, list | tuple):
            cleaned = [str(c).strip() for c in v]
            if any(not c for c in cleaned):
                raise ValueError("leere Ausschlusskategorie")
            if len({c.casefold() for c in cleaned}) != len(cleaned):
                raise ValueError("Ausschlusskategorie doppelt")
            return tuple(cleaned)
        return v

    @model_validator(mode="after")
    def _live_ready(self) -> CommerceConfig:
        if self.mode == "live":
            blockers = self.live_blockers()
            if blockers:
                raise ValueError("mode 'live' nicht möglich: " + "; ".join(blockers))
        return self

    def live_blockers(self) -> list[str]:
        """Reasons why live operation is not allowed with this configuration (empty = allowed)."""
        out: list[str] = []
        if self.tax.status == "unset":
            out.append("Steuerstatus (tax.status) nicht festgelegt")
        out += [f"Limit limits.{name} nicht festgelegt" for name in self.limits.missing()]
        return out

    def is_excluded_category(self, text: str) -> bool:
        """True if ``text`` (category path or title) names an excluded category (case-insensitive substring)."""
        folded = text.casefold()
        return any(c.casefold() in folded for c in self.excluded_categories)


def _apply_env(data: dict[str, Any], environ: dict[str, str]) -> dict[str, Any]:
    for key, raw in environ.items():
        if not key.startswith(ENV_PREFIX):
            continue
        parts = [p.lower() for p in key.removeprefix(ENV_PREFIX).split("__") if p]
        if not parts:
            continue
        node = data
        for part in parts[:-1]:
            nxt = node.setdefault(part, {})
            if not isinstance(nxt, dict):
                raise ValueError(f"{key} zielt auf einen Wert, der kein Abschnitt ist")
            node = nxt
        node[parts[-1]] = yaml.safe_load(raw)  # pydantic turns a YAML float into Decimal via str(): 5.1 → "5.1"
    return data


def load_commerce_config(path: Path | None = None, environ: dict[str, str] | None = None) -> CommerceConfig:
    """``config/commerce.yaml`` (missing file = all defaults) plus ``JARVIS_COMMERCE__`` overrides, validated."""
    file = path if path is not None else CONFIG_DIR / CONFIG_FILE
    data: dict[str, Any] = {}
    if file.exists():
        loaded = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"{file} muss ein Mapping enthalten")
        data = loaded
    return CommerceConfig.model_validate(_apply_env(data, dict(os.environ) if environ is None else environ))
