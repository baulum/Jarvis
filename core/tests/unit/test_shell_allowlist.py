"""shell_run on the Mac Core: the allowlisted programs pass, everything else is still refused.

No test runs a program that writes outside a tmp directory: allowed calls go to a fake ``create_subprocess_exec``;
the only real run is ``cp`` between two files in ``tmp_path``.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.config import load_permissions
from jarvis.connectors import generic
from jarvis.platform import MacAdapter, set_adapter

# Added on Sir's instruction (2026-11-23) after shell_run refused them.
NEW_MAC_PROGRAMS = ["xcrun", "sleep", "pgrep", "make", "cp", "qlmanage", "ditto", "sips"]


@pytest.fixture(autouse=True)
def _mac_adapter():
    set_adapter(MacAdapter(which=lambda n: None))
    yield
    set_adapter(None)


def _connector() -> generic.ShellConnector:
    state = SimpleNamespace(
        permissions=load_permissions(), settings=SimpleNamespace(coding=SimpleNamespace(extra_path=[]))
    )
    return generic.ShellConnector(state)  # type: ignore[arg-type]


def _run_handler(conn: generic.ShellConnector) -> Any:
    return next(t for t in conn.tools() if t.name == "shell_run").handler


class _FakeProc:
    returncode = 0

    async def communicate(self) -> tuple[bytes, bytes]:
        return b"ok", b""

    def kill(self) -> None:  # pragma: no cover - only on timeout
        pass


@pytest.fixture
def spawned(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    """Resolve every program to /usr/bin/<name> and record spawns instead of starting anything."""
    calls: list[tuple[str, ...]] = []

    async def fake_exec(*argv: str, **kw: Any) -> _FakeProc:
        calls.append(argv)
        return _FakeProc()

    monkeypatch.setattr(generic.shutil, "which", lambda exe, path=None: f"/usr/bin/{exe}")
    monkeypatch.setattr(generic.asyncio, "create_subprocess_exec", fake_exec)
    return calls


def test_new_programs_are_on_the_mac_allowlist() -> None:
    allow = generic.shell_allowlist(load_permissions())
    assert set(NEW_MAC_PROGRAMS) <= set(allow)
    assert all("/" not in exe and "\\" not in exe for exe in allow)


def test_other_platform_lists_stay_unchanged() -> None:
    by_platform = load_permissions().shell_allowlist_by_platform
    for platform in ("windows", "linux"):
        assert not set(NEW_MAC_PROGRAMS) & set(by_platform[platform]), platform


@pytest.mark.parametrize(
    "argv",
    [
        ["xcrun", "simctl", "list", "devices"],
        ["sleep", "2"],
        ["pgrep", "-fl", "Simulator"],
        ["make", "app-run"],
        ["cp", "a.svg", "b.svg"],
        ["qlmanage", "-t", "-s", "512", "-o", "out", "logo.svg"],
        ["ditto", "src", "dst"],
        ["sips", "-s", "format", "png", "in.heic", "--out", "out.png"],
    ],
)
async def test_new_programs_are_accepted(argv: list[str], spawned: list[tuple[str, ...]]) -> None:
    result = await _run_handler(_connector())(None, {"argv": argv})
    assert result["exit_code"] == 0
    assert spawned == [(f"/usr/bin/{argv[0]}", *argv[1:])]  # argv list, no shell in between


@pytest.mark.parametrize("exe", ["rm", "sudo", "sh", "bash", "zsh", "osascript", "curl", "killall", "chmod"])
async def test_programs_outside_the_list_are_refused(exe: str, spawned: list[tuple[str, ...]]) -> None:
    assert exe not in generic.shell_allowlist(load_permissions())
    with pytest.raises(generic.ToolUserError, match="nicht in der Shell-Allowlist"):
        await _run_handler(_connector())(None, {"argv": [exe, "x"]})
    assert spawned == []


@pytest.mark.parametrize("exe", ["/bin/cp", "/usr/bin/xcrun", "./make", "bin/sips", "..\\ditto"])
async def test_program_names_with_a_path_are_refused(exe: str, spawned: list[tuple[str, ...]]) -> None:
    with pytest.raises(generic.ToolUserError, match="nicht in der Shell-Allowlist"):
        await _run_handler(_connector())(None, {"argv": [exe, "a", "b"]})
    assert spawned == []


@pytest.mark.parametrize(
    "argv",
    [
        ["cp", "a", "b;rm -rf ~"],
        ["make", "test", "&&", "rm"],
        ["xcrun", "simctl", "boot", "$(id)"],
        ["sleep", "1|sh"],
        ["sips", "`whoami`"],
        ["ditto", "a", ">b"],
        ["pgrep", "<x"],
        ["qlmanage", "a\nb"],
    ],
)
async def test_shell_metacharacters_are_refused(argv: list[str], spawned: list[tuple[str, ...]]) -> None:
    with pytest.raises(generic.ToolUserError, match="Shell-Sonderzeichen"):
        await _run_handler(_connector())(None, {"argv": argv})
    assert spawned == []


async def test_command_string_is_split_not_shell_interpreted(spawned: list[tuple[str, ...]]) -> None:
    with pytest.raises(generic.ToolUserError, match="Shell-Sonderzeichen"):
        await _run_handler(_connector())(None, {"command": "cp a b; rm -rf ~"})
    assert spawned == []


def test_shell_run_stays_high_risk() -> None:
    spec = next(t for t in _connector().tools() if t.name == "shell_run")
    perms = load_permissions()
    assert spec.risk == "high"
    assert perms.tools["shell.*"].risk == "high"
    assert perms.rate_limits.high_risk_per_hour > 0


@pytest.mark.skipif(os.name != "posix", reason="system directories only on macOS/Linux")
def test_search_path_falls_back_to_system_dirs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", "")
    dirs = _connector()._search_path().split(os.pathsep)
    assert "/usr/bin" in dirs and "/bin" in dirs


@pytest.mark.skipif(shutil.which("cp") is None or os.name != "posix", reason="needs a POSIX cp")
async def test_cp_really_runs_inside_tmp(tmp_path: Path) -> None:
    src, dst = tmp_path / "in.txt", tmp_path / "out.txt"
    src.write_text("jarvis")
    result = await _run_handler(_connector())(None, {"argv": ["cp", str(src), str(dst)]})
    assert result["exit_code"] == 0
    assert dst.read_text() == "jarvis"
