"""Configuration of Jarvis Commerce: defaults, the shipped YAML, validation, overrides."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from jarvis.commerce.config import (
    DEFAULT_EXCLUDED_CATEGORIES,
    CommerceConfig,
    LimitsCfg,
    TaxCfg,
    load_commerce_config,
)
from jarvis.config import CONFIG_DIR, _apply_env_overrides

FULL_LIMITS = {
    "max_order_value_eur": "40",
    "max_daily_spend_eur": "200",
    "max_orders_per_day": 10,
    "max_open_supplier_orders": 20,
}


def test_defaults_are_safe() -> None:
    cfg = CommerceConfig()
    assert cfg.mode == "dry_run"
    assert cfg.emergency_stop is False
    assert cfg.currency == "EUR"
    assert cfg.min_contribution_eur == Decimal("5.00")
    assert cfg.min_margin_pct == Decimal("25")
    assert cfg.max_delivery_business_days == 5
    assert cfg.daily_listing_limit == 100
    assert cfg.excluded_categories == (
        "Akkus", "Batterien", "Netzteile", "Kosmetik", "Lebensmittel", "Medizinprodukte", "Spielzeug",
        "sicherheitsrelevante Fahrzeugteile",
    )  # fmt: skip
    # no tax assumption, no invented limits
    assert cfg.tax.status == "unset" and cfg.tax.vat_rate_pct is None
    assert cfg.limits.missing() == list(LimitsCfg.model_fields)
    assert len(cfg.live_blockers()) == 1 + len(LimitsCfg.model_fields)


def test_shipped_yaml_equals_defaults() -> None:
    assert (CONFIG_DIR / "commerce.yaml").is_file()
    assert load_commerce_config(environ={}) == CommerceConfig()


def test_missing_file_means_defaults(tmp_path: Path) -> None:
    assert load_commerce_config(tmp_path / "nope.yaml", environ={}) == CommerceConfig()


def test_yaml_must_be_mapping(tmp_path: Path) -> None:
    f = tmp_path / "c.yaml"
    f.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Mapping"):
        load_commerce_config(f, environ={})


def test_money_stays_exact(tmp_path: Path) -> None:
    f = tmp_path / "c.yaml"
    f.write_text('min_contribution_eur: "5.10"\nmin_margin_pct: 27.5\n', encoding="utf-8")
    cfg = load_commerce_config(f, environ={})
    assert cfg.min_contribution_eur == Decimal("5.10")
    assert cfg.min_margin_pct == Decimal("27.5")


@pytest.mark.parametrize(
    "override",
    [
        {"unknown_key": 1},
        {"mode": "production"},
        {"min_contribution_eur": "-1"},
        {"min_margin_pct": "100"},
        {"min_margin_pct": "-5"},
        {"max_delivery_business_days": 0},
        {"daily_listing_limit": -1},
        {"currency": "USD"},
        {"excluded_categories": ["Akkus", "akkus"]},
        {"excluded_categories": ["Akkus", "  "]},
        {"credentials": {"cj_api_key": "Has Spaces"}},
        {"credentials": {"unknown": "x"}},
        {"limits": {"max_orders_per_day": 0}},
        {"limits": {"max_order_value_eur": "-3"}},
        {"tax": {"status": "irgendwas"}},
    ],
)
def test_invalid_values_rejected(override: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        CommerceConfig.model_validate(override)


def test_tax_status_rules() -> None:
    with pytest.raises(ValidationError, match="vat_rate_pct"):
        TaxCfg(status="regelbesteuert")
    with pytest.raises(ValidationError, match="nur bei"):
        TaxCfg(status="kleinunternehmer", vat_rate_pct=Decimal("19"))
    with pytest.raises(ValidationError, match="nur bei"):
        TaxCfg(vat_rate_pct=Decimal("19"))
    assert TaxCfg(status="regelbesteuert", vat_rate_pct=Decimal("19")).vat_rate_pct == Decimal("19")
    assert TaxCfg(status="kleinunternehmer").vat_rate_pct is None


def test_order_value_not_above_daily_spend() -> None:
    with pytest.raises(ValidationError, match="max_order_value_eur"):
        LimitsCfg(max_order_value_eur=Decimal("300"), max_daily_spend_eur=Decimal("200"))


def test_live_refused_until_tax_and_limits_set() -> None:
    with pytest.raises(ValidationError) as err:
        CommerceConfig(mode="live")
    msg = str(err.value)
    assert "Steuerstatus" in msg and "max_daily_spend_eur" in msg

    with pytest.raises(ValidationError, match="Steuerstatus"):
        CommerceConfig.model_validate({"mode": "live", "limits": FULL_LIMITS})
    with pytest.raises(ValidationError, match="max_open_supplier_orders"):
        CommerceConfig.model_validate(
            {
                "mode": "live",
                "tax": {"status": "kleinunternehmer"},
                "limits": {**FULL_LIMITS, "max_open_supplier_orders": None},
            }
        )

    cfg = CommerceConfig.model_validate({"mode": "live", "tax": {"status": "kleinunternehmer"}, "limits": FULL_LIMITS})
    assert cfg.mode == "live" and cfg.live_blockers() == []


def test_sandbox_needs_no_tax_or_limits() -> None:
    assert CommerceConfig(mode="sandbox").mode == "sandbox"


def test_config_is_immutable() -> None:
    cfg = CommerceConfig()
    with pytest.raises(ValidationError):
        cfg.mode = "live"  # type: ignore[misc]


def test_excluded_category_match() -> None:
    cfg = CommerceConfig()
    assert cfg.is_excluded_category("Spielwaren > Spielzeug > Bausteine")
    assert cfg.is_excluded_category("LITHIUM-AKKUS 18650")
    assert not cfg.is_excluded_category("Küche > Schneidebretter")
    custom = CommerceConfig(excluded_categories=("Messer",))
    assert custom.is_excluded_category("Küchenmesser") is True  # case-insensitive substring
    assert custom.is_excluded_category("Akkus") is False  # a custom list replaces the defaults
    assert set(DEFAULT_EXCLUDED_CATEGORIES) <= set(CommerceConfig().excluded_categories)


def test_env_overrides(tmp_path: Path) -> None:
    env = {
        "JARVIS_COMMERCE__MODE": "sandbox",
        "JARVIS_COMMERCE__DAILY_LISTING_LIMIT": "25",
        "JARVIS_COMMERCE__LIMITS__MAX_ORDERS_PER_DAY": "3",
        "JARVIS_COMMERCE__EMERGENCY_STOP": "true",
        "JARVIS__SERVER__PORT": "9999",  # belongs to jarvis.yaml, ignored here
    }
    cfg = load_commerce_config(tmp_path / "none.yaml", environ=env)
    assert cfg.mode == "sandbox"
    assert cfg.daily_listing_limit == 25
    assert cfg.limits.max_orders_per_day == 3
    assert cfg.emergency_stop is True


def test_env_override_is_validated(tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        load_commerce_config(tmp_path / "none.yaml", environ={"JARVIS_COMMERCE__MODE": "live"})


def test_commerce_env_does_not_touch_core_settings() -> None:
    # JARVIS_COMMERCE__ must not be picked up by the core's JARVIS__ overrides (Settings forbids unknown sections).
    data = _apply_env_overrides({}, {"JARVIS_COMMERCE__MODE": "sandbox"})
    assert data == {}
