"""Voice daemon: stop button / logo press and dictation.

Pressing the logo while Jarvis speaks must silence him at once (queue dropped, late chunks ignored, state back to
listening); pressing it while Sir speaks ends the recording; dictation delivers text and never reaches the agent.
"""

import json
from typing import Any

import numpy as np
import pytest

from jarvis.voice import daemon as d


class _Audio:
    aec = True
    out_level = 0.0

    def __init__(self) -> None:
        self.played: list[bytes] = []
        self.flushed = 0

    async def play(self, pcm: bytes) -> None:
        self.played.append(pcm)

    async def flush(self) -> None:
        self.flushed += 1
        self.played.clear()

    @property
    def playing(self) -> bool:
        return bool(self.played)


def _daemon(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    monkeypatch.setattr(d.WakeWordDetector, "__init__", lambda self, *a, **k: None)
    s = d.get_settings()
    (tmp_path / "voice.token").write_text("x")
    settings = s.model_copy(update={"paths": s.paths.model_copy(update={"data_dir": tmp_path})})
    vd = d.VoiceDaemon(settings)
    vd.audio = _Audio()
    vd.sent = []
    vd.states = []
    vd.dictated = []

    async def send(obj: dict[str, Any]) -> None:
        vd.sent.append(obj)

    async def set_state(state: str, detail: str | None = None) -> None:
        vd.state = state
        vd.states.append(state)

    async def publish(text: str) -> None:
        vd.dictated.append(text)

    vd._send = send
    vd.set_state = set_state
    vd._publish_dictation = publish
    return vd


async def test_interrupt_drops_late_chunks_of_the_same_reply(monkeypatch, tmp_path) -> None:
    vd = _daemon(monkeypatch, tmp_path)
    vd.reply = d.Reply(tag=7, agent_turn=True)
    vd.state = "speaking"
    await vd._on_speak(bytes([7]) + b"\x01\x00" * 10)
    assert vd.audio.played
    await vd.interrupt()
    assert vd.audio.flushed == 1 and vd.audio.played == []
    assert {"type": "cancel", "tag": 7} in vd.sent
    # the reply object is still current until its waiter returns: its late audio must not refill the queue
    await vd._on_speak(bytes([7]) + b"\x02\x00" * 10)
    await vd._on_speak(json.dumps({"type": "speech_end", "tag": 7, "error": None}))
    assert vd.audio.played == []
    assert vd.reply.error == "interrupted" and vd.reply.ended.is_set()
    assert vd.state == "listening"


async def test_interrupt_of_a_notification_leaves_the_state_to_its_speaker(monkeypatch, tmp_path) -> None:
    vd = _daemon(monkeypatch, tmp_path)
    vd.reply = d.Reply(tag=2)  # fixed text (voice.say), no conversation
    vd.state = "speaking"
    await vd.interrupt()
    assert vd.states == []  # say_text sets "idle" itself once its reply ended


async def test_interrupt_while_transcribing_cancels_the_turn(monkeypatch, tmp_path) -> None:
    vd = _daemon(monkeypatch, tmp_path)
    audio = np.ones(16000, dtype=np.int16)

    async def slow_stt(a: Any) -> str:
        await vd.interrupt()  # the logo is pressed while "Denkt nach" is shown and there is no reply yet
        return "Wie spät ist es?"

    vd._stt = slow_stt
    assert await vd.handle_turn(audio, None, {}) is True  # conversation stays open
    assert [m for m in vd.sent if m.get("type") == "turn"] == []
    assert vd.states[-1] == "listening"
    assert vd._abort_turn is False


async def test_ptt_stop_ends_a_recording_by_pause_detection(monkeypatch, tmp_path) -> None:
    vd = _daemon(monkeypatch, tmp_path)
    vd.state = "listening"
    await vd._command("ptt_stop")
    assert vd._finish_listen.is_set() and vd.ptt is False
    vd._finish_listen.clear()
    vd.state = "idle"
    await vd._command("ptt_stop")
    assert not vd._finish_listen.is_set()  # nothing is recorded: no stale flag that would cut the next recording


async def test_ptt_stop_ends_push_to_talk(monkeypatch, tmp_path) -> None:
    vd = _daemon(monkeypatch, tmp_path)
    await vd._command("ptt_start")
    assert vd.ptt is True
    await vd._command("ptt_stop")
    assert vd.ptt is False and not vd._finish_listen.is_set()


async def test_dictation_delivers_the_text_and_never_reaches_the_agent(monkeypatch, tmp_path) -> None:
    vd = _daemon(monkeypatch, tmp_path)
    await vd._command("dictate_start")
    assert vd.dictation is True and vd.ptt is True
    await vd._command("dictate_stop")
    assert vd.ptt is False

    async def stt(a: Any) -> str:
        return " Das ist ein Test. "

    vd._stt = stt
    audio = np.ones(16000, dtype=np.int16)
    assert await vd.handle_turn(audio, None, {}) is False  # no follow-up conversation
    assert vd.dictated == ["Das ist ein Test."]
    assert [m for m in vd.sent if m.get("type") == "turn"] == []
    assert vd.dictation is False and vd.ptt is False


async def test_dictation_without_speech_delivers_nothing(monkeypatch, tmp_path) -> None:
    vd = _daemon(monkeypatch, tmp_path)
    vd.dictation = True

    async def stt(a: Any) -> str:
        return ""

    vd._stt = stt
    assert await vd.handle_turn(np.ones(16000, dtype=np.int16), None, {}) is False
    assert vd.dictated == [] and vd.dictation is False


async def test_dictation_is_ignored_while_muted(monkeypatch, tmp_path) -> None:
    vd = _daemon(monkeypatch, tmp_path)
    vd.muted = True
    await vd._command("dictate_start")
    assert vd.dictation is False and vd.ptt is False
