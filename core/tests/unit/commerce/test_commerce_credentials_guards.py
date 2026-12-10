"""Credentials only through the secret store, never exposed; emergency stop / dry run guard."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from jarvis.commerce import credentials as cred_mod
from jarvis.commerce.config import CommerceConfig, CredentialsCfg
from jarvis.commerce.credentials import CommerceCredentials, Secret
from jarvis.commerce.guards import STOP_FILE, CommerceBlocked, DryRunBlocked
from jarvis.secrets import MissingSecretError, secret_store

from .conftest import CORE, Flag, MemorySecrets, make_guard

COMMERCE_SRC = CORE / "src" / "jarvis" / "commerce"


def creds(values: dict[str, str] | None = None) -> tuple[CommerceCredentials, MemorySecrets]:
    backend = MemorySecrets(values)
    return CommerceCredentials(CredentialsCfg(), backend), backend


def test_default_backend_is_jarvis_secret_store() -> None:
    assert CommerceCredentials(CredentialsCfg()).backend is secret_store


def test_status_and_missing_never_contain_values() -> None:
    c, _ = creds({"commerce-cj-api-key": "CJ123@api@topsecret", "commerce-ebay-client-id": "app-id-secret"})
    status = c.status()
    assert status == {
        "cjdropshipping": {"commerce-cj-api-key": True},
        "ebay": {"commerce-ebay-client-id": True, "commerce-ebay-client-secret": False,
                 "commerce-ebay-refresh-token": False},
    }  # fmt: skip
    assert "topsecret" not in repr(status) and "app-id-secret" not in repr(status)
    assert c.missing("cjdropshipping") == []
    assert c.missing("ebay") == ["commerce-ebay-client-secret", "commerce-ebay-refresh-token"]


def test_secret_value_hidden_in_repr_and_logs(caplog: pytest.LogCaptureFixture) -> None:
    c, _ = creds({"commerce-cj-api-key": "CJ123@api@topsecret"})
    secret = c.require("cj_api_key")
    assert secret.reveal() == "CJ123@api@topsecret"
    for shown in (repr(secret), str(secret), f"{secret}", repr([secret])):
        assert "topsecret" not in shown
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("test").info("key: %s", secret)
    assert "topsecret" not in caplog.text


def test_require_and_unknown_key() -> None:
    c, _ = creds()
    assert c.get("cj_api_key") is None
    with pytest.raises(MissingSecretError, match="commerce-cj-api-key"):
        c.require("cj_api_key")
    with pytest.raises(KeyError):
        c.get("password")


def test_custom_names_are_used() -> None:
    names = CredentialsCfg(cj_api_key="shop2-cj-key")
    backend = MemorySecrets({"shop2-cj-key": "v"})
    assert CommerceCredentials(names, backend).require("cj_api_key") == Secret("shop2-cj-key", "v")


def test_store_token_only_for_tokens() -> None:
    c, backend = creds()
    c.store_token("cj_access_token", "tok")
    assert backend.values == {"commerce-cj-access-token": "tok"}
    for key in ("cj_api_key", "ebay_client_secret", "ebay_client_id"):
        with pytest.raises(ValueError):
            c.store_token(key, "x")


def test_no_secret_values_in_config_or_code() -> None:
    # the YAML holds Keychain names only; the module never writes secrets to disk itself
    yaml_text = (CORE.parent / "config" / "commerce.yaml").read_text(encoding="utf-8")
    assert "commerce-cj-api-key" in yaml_text
    for path in COMMERCE_SRC.rglob("*.py"):
        src = path.read_text(encoding="utf-8")
        assert "keyring." not in src, f"{path.name}: Schlüsselbund nur über jarvis.secrets"
    assert "write_text" not in (COMMERCE_SRC / "credentials.py").read_text(encoding="utf-8")
    assert cred_mod.secret_store is secret_store


# --------------------------------------------------------------------------- guard
def test_dry_run_is_default_and_blocks_writes(tmp_path: Path) -> None:
    guard = make_guard(tmp_path)
    assert guard.dry_run and guard.mode == "dry_run" and not guard.stopped
    with pytest.raises(DryRunBlocked) as err:
        guard.require_write("x.create_order")
    assert err.value.reason == "dry_run" and err.value.action == "x.create_order"


def test_sandbox_allows_writes(tmp_path: Path) -> None:
    make_guard(tmp_path, mode="sandbox").require_write("x.create_order")


def test_live_allows_writes_when_configured(tmp_path: Path) -> None:
    cfg = CommerceConfig.model_validate({
        "mode": "live", "tax": {"status": "kleinunternehmer"},
        "limits": {"max_order_value_eur": "40", "max_daily_spend_eur": "200", "max_orders_per_day": 10,
                   "max_open_supplier_orders": 20},
    })  # fmt: skip
    from jarvis.commerce.guards import CommerceGuard

    CommerceGuard(cfg, tmp_path).require_write("x.create_order")


def test_stop_from_config(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, mode="sandbox", emergency_stop=True)
    assert guard.stopped and "commerce.yaml" in guard.stop_reason()
    with pytest.raises(CommerceBlocked) as err:
        guard.require_write("x.create_listing")
    assert err.value.reason == "emergency_stop"
    guard.require_write("x.pause_listing", safety_action=True)


def test_stop_file_engage_and_release(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, mode="sandbox")
    guard.engage_stop("Preisfehler beim Lieferanten", actor="owner")
    assert (tmp_path / STOP_FILE).exists()
    assert guard.stopped and "Preisfehler" in guard.stop_reason()
    with pytest.raises(CommerceBlocked, match="emergency_stop"):
        guard.require_write("x.create_order")
    # a second guard (e.g. after a restart) sees the same stop
    assert make_guard(tmp_path, mode="sandbox").stopped
    guard.release_stop()
    assert not guard.stopped
    guard.require_write("x.create_order")


def test_stop_file_set_from_outside(tmp_path: Path) -> None:
    (tmp_path / STOP_FILE).touch()
    guard = make_guard(tmp_path, mode="sandbox")
    assert guard.stopped and guard.stop_reason() == "Stopp-Datei vorhanden"


def test_real_kill_switch_is_accepted(tmp_path: Path) -> None:
    from jarvis.commerce.guards import CommerceGuard
    from jarvis.security.guards import KillSwitch

    ks = KillSwitch(tmp_path / "core")
    guard = CommerceGuard(CommerceConfig(mode="sandbox"), tmp_path, ks)
    guard.require_write("x.create_order")
    ks.flag_file.parent.mkdir(parents=True)
    ks.flag_file.touch()  # what `touch …/KILL` or KillSwitch.engage leaves behind
    with pytest.raises(CommerceBlocked, match="kill_switch"):
        guard.require_write("x.create_order")


def test_global_kill_switch_wins(tmp_path: Path) -> None:
    guard = make_guard(tmp_path, Flag(True), mode="sandbox")
    with pytest.raises(CommerceBlocked) as err:
        guard.require_write("x.pause_listing", safety_action=True)
    assert err.value.reason == "kill_switch"
