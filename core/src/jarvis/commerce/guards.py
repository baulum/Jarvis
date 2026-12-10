"""Operating mode and emergency stop of Jarvis Commerce.

Every external write (supplier order, listing, tracking upload) asks ``CommerceGuard.require_write`` first. It stops:

* the commerce emergency stop – ``emergency_stop: true`` in ``config/commerce.yaml`` **or** the flag file
  ``<data_dir>/COMMERCE_STOP`` (survives restarts, can be set from outside with ``touch`` even if the core hangs);
* the global Jarvis kill switch (``jarvis.security.guards.KillSwitch``), if one is passed in;
* mode ``dry_run`` – nothing leaves Jarvis, the caller records what it would have done.

Pausing a listing is a safety action: it stays allowed during an emergency stop (outside ``dry_run``), so live
offers can still be taken down when everything else is frozen.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

from jarvis.commerce.config import CommerceConfig, Mode

STOP_FILE = "COMMERCE_STOP"


class EngagedFlag(Protocol):
    @property
    def engaged(self) -> bool: ...


class CommerceBlocked(RuntimeError):
    """An external write was refused; ``reason`` says why (``emergency_stop`` | ``kill_switch`` | ``dry_run``)."""

    def __init__(self, action: str, reason: str, detail: str = "") -> None:
        super().__init__(f"{action} blockiert: {reason}" + (f" ({detail})" if detail else ""))
        self.action = action
        self.reason = reason
        self.detail = detail


class DryRunBlocked(CommerceBlocked):
    def __init__(self, action: str) -> None:
        super().__init__(action, "dry_run", "Betriebsmodus dry_run – keine externe Aktion")


class CommerceGuard:
    def __init__(self, config: CommerceConfig, data_dir: Path, kill_switch: EngagedFlag | None = None) -> None:
        self.config = config
        self.flag_file = data_dir / STOP_FILE
        self.kill_switch = kill_switch

    @property
    def mode(self) -> Mode:
        return self.config.mode

    @property
    def dry_run(self) -> bool:
        return self.config.mode == "dry_run"

    @property
    def stopped(self) -> bool:
        return self.config.emergency_stop or self.flag_file.exists()

    def stop_reason(self) -> str:
        if self.config.emergency_stop:
            return "emergency_stop in commerce.yaml gesetzt"
        try:
            return self.flag_file.read_text(encoding="utf-8").strip() or "Stopp-Datei vorhanden"
        except FileNotFoundError:
            return ""

    def engage_stop(self, reason: str, actor: str) -> None:
        self.flag_file.parent.mkdir(parents=True, exist_ok=True)
        self.flag_file.write_text(f"{datetime.now(UTC).isoformat()} {actor}: {reason}\n", encoding="utf-8")

    def release_stop(self) -> None:
        """Removes the flag file. ``emergency_stop: true`` in the YAML stays in force until Sir changes it there."""
        self.flag_file.unlink(missing_ok=True)

    def require_write(self, action: str, *, safety_action: bool = False) -> None:
        """Raise ``CommerceBlocked`` unless an external write named ``action`` may run now."""
        if self.kill_switch is not None and self.kill_switch.engaged:
            raise CommerceBlocked(action, "kill_switch", "globaler Jarvis-Not-Aus aktiv")
        if self.stopped and not safety_action:
            raise CommerceBlocked(action, "emergency_stop", self.stop_reason())
        if self.dry_run:
            raise DryRunBlocked(action)
