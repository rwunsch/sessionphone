"""The no-server voice on Linux: espeak-ng or piper, then ffmpeg to 48 kHz.

macOS keeps `say` (tests/bridge/test_tts_apple.py). Where there is no say,
DC_TTS=apple, the auto fallback and the first call's wait line speak by a
local engine on PATH: espeak-ng, or piper when DC_PIPER_MODEL names a model.
With none, the fallback is skipped: auto tries the server, and the wait has
no line. Fakes only: PATH holds stand-in scripts that are never run, and
subprocess.run is a recorder, so no engine, ffmpeg or server is touched.
"""
import os

import numpy as np
import pytest

from sessionphone.bridge import calls


@pytest.fixture
def host(tmp_path, monkeypatch):
    """A host with no say and an empty PATH; .add(name) puts an engine on it."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setattr(calls, "SAY_BIN", str(tmp_path / "no-say"))
    monkeypatch.setattr(calls, "FFMPEG", "/fake/ffmpeg")
    for k in ("DC_PIPER_MODEL", "PIP_CHAT_PIPER_MODEL"):
        monkeypatch.delenv(k, raising=False)

    class Host:
        dir = bindir

        @staticmethod
        def add(name):
            f = bindir / name
            f.write_text("#!/bin/sh\nexit 0\n")
            f.chmod(0o755)
            return str(f)
    return Host


class FakeRun:
    """Stands in for subprocess.run: the engine writes its -w/--output_file
    WAV; ffmpeg answers 4 samples of s16le."""

    def __init__(self, engine_rc=0):
        self.calls, self.engine_rc = [], engine_rc

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        if cmd[0] == "/fake/ffmpeg":
            return calls.subprocess.CompletedProcess(cmd, 0, np.arange(4, dtype=np.int16).tobytes(), b"")
        flag = "--output_file" if "--output_file" in cmd else "-w"
        if self.engine_rc == 0:
            with open(cmd[cmd.index(flag) + 1], "wb") as f:
                f.write(b"RIFF")
        return calls.subprocess.CompletedProcess(cmd, self.engine_rc, "", "boom" if self.engine_rc else "")


def test_no_engine_is_none(host):
    assert calls.local_tts() is None and calls.fallback_tts() is None


def test_espeak_ng_is_found(host):
    path = host.add("espeak-ng")
    assert calls.local_tts() == ("espeak-ng", path)
    assert calls.fallback_tts() == "espeak-ng"


def test_piper_needs_its_model(host, monkeypatch):
    path = host.add("piper")
    assert calls.local_tts() is None
    monkeypatch.setenv("DC_PIPER_MODEL", "/models/en_US-lessac-medium.onnx")
    assert calls.local_tts() == ("piper", path)


def test_espeak_ng_wins_over_piper(host, monkeypatch):
    host.add("piper")
    path = host.add("espeak-ng")
    monkeypatch.setenv("DC_PIPER_MODEL", "/m.onnx")
    assert calls.local_tts() == ("espeak-ng", path)


def test_a_mac_never_uses_the_local_engine(host, tmp_path, monkeypatch):
    host.add("espeak-ng")
    say = tmp_path / "say"
    say.write_text("")
    monkeypatch.setattr(calls, "SAY_BIN", str(say))
    assert calls.local_tts() is None and calls.fallback_tts() == "Apple"


def test_espeak_ng_renders_through_ffmpeg_at_48k(host, monkeypatch):
    path = host.add("espeak-ng")
    run = FakeRun()
    monkeypatch.setattr(calls.subprocess, "run", run)
    pcm = calls.local_pcm48("-v is spoken, not an option.")
    assert pcm.dtype == np.int16 and list(pcm) == [0, 1, 2, 3]
    (eng, ekw), (ff, _) = run.calls
    assert eng[:3] == [path, "--stdin", "-w"] and ekw["input"] == "-v is spoken, not an option."
    wav = eng[3]
    assert ff == ["/fake/ffmpeg", "-v", "error", "-i", wav, "-f", "s16le", "-ac", "1",
                  "-ar", str(calls.OUT_RATE), "pipe:1"]
    assert not os.path.exists(wav)                 # the temp dir is gone


def test_piper_renders_with_its_model(host, monkeypatch):
    path = host.add("piper")
    monkeypatch.setenv("DC_PIPER_MODEL", "/m.onnx")
    run = FakeRun()
    monkeypatch.setattr(calls.subprocess, "run", run)
    calls.local_pcm48("hello")
    eng, ekw = run.calls[0]
    assert eng[:4] == [path, "--model", "/m.onnx", "--output_file"] and ekw["input"] == "hello"


def test_an_engine_failure_raises(host, monkeypatch):
    host.add("espeak-ng")
    monkeypatch.setattr(calls.subprocess, "run", FakeRun(engine_rc=1))
    with pytest.raises(RuntimeError, match="espeak-ng rc=1"):
        calls.local_pcm48("hello")


def test_no_engine_raises_with_the_install_hint(host):
    with pytest.raises(RuntimeError, match="sudo apt install espeak-ng"):
        calls.local_pcm48("hello")


def test_apple_mode_on_linux_speaks_by_the_local_engine(host, monkeypatch):
    host.add("espeak-ng")
    seen = []
    monkeypatch.setattr(calls, "TTS_MODE", "apple")
    monkeypatch.setattr(calls, "local_pcm48", lambda text, voice=None: seen.append(text) or "pcm")
    monkeypatch.setattr(calls, "apple_pcm48", lambda *a, **k: pytest.fail("say used on Linux"))
    assert calls.tts_pcm48("hello", "af_sky") == "pcm" and seen == ["hello"]


def test_auto_falls_back_to_the_local_engine_and_says_so(host, monkeypatch):
    host.add("espeak-ng")
    said = []
    monkeypatch.setattr(calls, "TTS_MODE", "auto")
    monkeypatch.setattr(calls, "_answers", lambda url, timeout=0.3: False)
    monkeypatch.setattr(calls, "local_pcm48", lambda text, voice=None: "pcm")
    monkeypatch.setattr(calls, "log", said.append)
    assert calls.tts_pcm48("hello", "af_sky") == "pcm"
    assert any("TTS SERVER DOWN" in m and "espeak-ng voice" in m and "af_sky" in m for m in said)


def test_auto_with_no_engine_skips_the_fallback(host, monkeypatch):
    monkeypatch.setattr(calls, "TTS_MODE", "auto")
    monkeypatch.setattr(calls, "_answers", lambda *a, **k: pytest.fail("probed with no fallback"))
    monkeypatch.setattr(calls, "local_pcm48", lambda *a, **k: pytest.fail("no engine to fall back to"))

    def stop(cmd, **kw):
        raise RuntimeError("stop at the server")
    monkeypatch.setattr(calls.subprocess, "run", stop)
    with pytest.raises(RuntimeError, match="stop at the server"):
        calls.tts_pcm48("hello", "af_sky")
