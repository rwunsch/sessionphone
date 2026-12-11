"""`bot install | uninstall | status` on Linux, as a systemd user unit.

On a Mac the bot is this user's launchd job (tests/test_install_loaded.py and
friends; nothing there changes). On Linux with systemd running, the same
verbs drive a systemd user unit through sessionplatform's SystemdUser: the
unit ~/.config/systemd/user/<label>.service, the same label, the same
role-name interpreter (<venv>/libexec/session-phone), the same environment
rules and the same log paths. systemctl here is tests/_fakesystemctl.py's
fake; launchctl is never run (any call fails the test).
"""
from __future__ import annotations

import os
import pathlib
import stat
import subprocess
import sys

import pytest
from _fakesystemctl import PID, FakeSystemctl
from click.testing import CliRunner

from sessionphone import hearing, media, service
from sessionphone.bridge import dc_env
from sessionphone.cli import main as cli

PYTHON = "/venv/libexec/session-phone"


def no_stt(argv, **kw):
    """hearing.RUN with no STT listening: curl's rc 7."""
    return subprocess.CompletedProcess(argv, 7, "", "")


def _no_launchctl(*args):
    raise AssertionError(f"launchctl was run on Linux: {args}")


@pytest.fixture
def systemd(monkeypatch, tmp_path, clock):
    """A Linux host with systemd --user: no launchd, the systemd backend
    chosen, systemctl a stateful fake."""
    fake = FakeSystemctl(tmp_path)
    monkeypatch.setattr(service, "launchd", lambda: False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("SESSIONPLATFORM_SERVICE_MANAGER", "systemd")
    monkeypatch.setenv("SESSIONPLATFORM_SYSTEMCTL", str(fake.program))
    monkeypatch.setattr(service, "_launchctl", _no_launchctl)
    monkeypatch.setattr(hearing, "RUN", no_stt)
    monkeypatch.setattr(hearing, "under_kit", lambda shell: False)
    return fake


@pytest.fixture
def rig(systemd, monkeypatch, tmp_path, given_seat):
    for k in [k for k in os.environ if k.startswith("DC_")]:
        monkeypatch.delenv(k)
    given_seat("ada-chat")
    monkeypatch.setenv("SESSIONPHONE_ROOT", str(tmp_path / "root"))
    monkeypatch.setattr(service.paths, "ensure_private", lambda *a, **k: None)
    monkeypatch.setattr(service, "named_python", lambda: PYTHON)
    monkeypatch.setattr(dc_env.socket, "getfqdn", lambda: "box.example.net")
    callers = tmp_path / "callers.txt"
    callers.write_text("owner@phone.example.org\n")
    monkeypatch.setenv("DC_CALLERS_FILE", str(callers))
    chans = tmp_path / "channels.txt"
    chans.write_text("owner  owner@phone.example.org\n")
    chans.chmod(0o600)
    monkeypatch.setenv("DC_CHANNELS_FILE", str(chans))
    return systemd


def _unit(name="ada") -> pathlib.Path:
    return pathlib.Path(os.environ["HOME"]) / ".config" / "systemd" / "user" / f"{service.label(name)}.service"


# ---- the host check ---------------------------------------------------------

def test_linux_with_systemd_passes_the_host_check(systemd):
    service.need_launchd("bot status")          # no refusal


def test_linux_without_systemd_refuses_in_one_line_naming_both_managers(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "launchd", lambda: False)
    monkeypatch.setattr(service, "systemd", lambda: False)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(service, "_launchctl", _no_launchctl)
    r = CliRunner().invoke(cli, ["bot", "status"])
    assert r.exit_code == 2, r.output
    assert r.stdout == ""
    assert r.stderr == ("sessionphone bot status: needs launchd (macOS) or systemd --user (Linux); "
                        "neither is running here. Run the bot with `sessionphone bot run`.\n")


def test_systemd_is_chosen_by_sessionplatform(monkeypatch):
    monkeypatch.setenv("SESSIONPLATFORM_SERVICE_MANAGER", "systemd")
    assert service.systemd() is True
    monkeypatch.setenv("SESSIONPLATFORM_SERVICE_MANAGER", "launchd")
    assert service.systemd() is False


# ---- install ----------------------------------------------------------------

def test_install_writes_a_private_unit_with_the_role_name_interpreter(rig):
    p = service.install("ada")
    assert p == _unit()
    assert stat.S_IMODE(p.stat().st_mode) == 0o600      # the job's env names signer paths, as the plist's 0600
    text = p.read_text()
    assert f"ExecStart={PYTHON} -m sessionphone.bridge.bot ada\n" in text
    assert "Restart=always\n" in text and "RestartSec=30\n" in text
    assert "WantedBy=default.target" in text
    root = str(pathlib.Path(os.environ["SESSIONPHONE_ROOT"]))
    assert f"WorkingDirectory={root}\n" in text
    job = service.read_job(p)
    env = job["EnvironmentVariables"]
    assert env["PATH"] == service.BASE_PATH
    assert env["DC_AGENT"] == "ada" and env["SESSIONPHONE_ROOT"] == root
    assert env["PYTHONUNBUFFERED"] == "1"
    log = str(service.paths.launchd_log("ada", "", root))
    assert job["StandardOutPath"] == log and job["StandardErrorPath"] == log
    assert job["KeepAlive"] is True
    assert pathlib.Path(log).parent.is_dir()            # made before the unit starts: systemd makes no folder


def test_install_stops_the_old_unit_reloads_then_enables(rig):
    rig.unit(service.label("ada"), ActiveState="active", SubState="running", MainPID="99")
    service.install("ada")
    verbs = rig.verbs()
    assert "disable --now" in verbs and "daemon-reload" in verbs and "enable --now" in verbs
    assert verbs.index("disable --now") < verbs.index("daemon-reload") < verbs.index("enable --now")
    assert next(c for c in rig.calls() if c[1] == "enable")[-1] == f"{service.label('ada')}.service"
    assert rig.props(service.label("ada"))["ActiveState"] == "active"


def test_a_unit_that_will_not_start_is_a_loud_failure(rig):
    rig.set(enable_rc=1, enable_words="Failed to enable unit: boom")
    with pytest.raises(service.NotLoaded) as e:
        service.install("ada")
    msg = str(e.value)
    assert service.label("ada") in msg and "NOT loaded" in msg and "boom" in msg
    assert "launchctl" not in msg and "systemctl --user enable --now" in msg


def test_bot_install_on_linux_says_installed_and_the_pid(rig, given_seat, monkeypatch):
    given_seat("claude-chat")
    monkeypatch.setattr(media, "require", lambda verb: None)
    r = CliRunner().invoke(cli, ["bot", "install"])
    assert r.exit_code == 0, r.output
    assert f"installed: {_unit('claude')}" in r.output
    assert f"pid {PID}" in r.output
    assert "launchctl" not in r.output and "Traceback" not in r.output
    assert "mail:" in r.output and "not confirmed" not in r.output   # env read back from the unit


def test_replace_retires_the_rival_unit(rig, monkeypatch, tmp_path):
    """--replace on Linux: the rival's unit is stopped, disabled and removed."""
    rival = service.label("bob")
    rig.unit(rival, ActiveState="active", SubState="running", MainPID="77")
    _unit("bob").parent.mkdir(parents=True, exist_ok=True)
    _unit("bob").write_text("[Service]\nExecStart=/x\n")
    said = service._retire_rivals({"bob": tmp_path / "root"}, None)
    assert not _unit("bob").exists()
    assert rig.props(rival)["ActiveState"] == "inactive"
    assert said == [(f"replaced bot bob, on the same root ({tmp_path / 'root'}): systemd user unit "
                     f"{rival} stopped, unit removed")]


# ---- status -----------------------------------------------------------------

def test_status_reads_the_unit_and_systemctl(rig):
    service.install("ada")
    st = service.status("ada")
    assert st["label"] == service.label("ada")
    assert st["plist"] == str(_unit())
    assert st["installed"] and st["loaded"] and st["pid"] == PID
    assert st["legacy"] is None


def test_status_of_a_failed_unit_gives_its_exit(rig):
    rig.unit(service.label("ada"), ActiveState="failed", SubState="failed", MainPID="0",
             ExecMainCode="1", ExecMainStatus="2")
    st = service.status("ada")
    assert st["loaded"] and st["pid"] is None and st["last_exit"] == "2"


def test_status_with_no_user_bus_never_raises(rig):
    rig.set(nobus=True)
    st = service.status("ada")
    assert st["loaded"] is False and st["pid"] is None


def test_bot_status_cli_on_linux(rig, monkeypatch):
    monkeypatch.setenv("DC_AGENT", "ada")
    service.install("ada")
    r = CliRunner().invoke(cli, ["bot", "status"])
    assert r.exit_code == 0, r.output
    assert f"job:     {service.label('ada')} (installed)" in r.output
    assert f"running: pid {PID}" in r.output
    assert "launchctl" not in r.output and "Traceback" not in r.output


def test_log_paths_read_the_unit(rig):
    service.install("ada")
    _bot, launchd_log = service.log_paths("ada")
    assert launchd_log == pathlib.Path(service.read_job(_unit())["StandardErrorPath"])


# ---- uninstall --------------------------------------------------------------

def test_uninstall_stops_disables_and_removes_the_unit(rig):
    service.install("ada")
    said = service.uninstall("ada")
    assert said == [f"removed systemd user unit {service.label('ada')} (stopped, unit removed)"]
    assert not _unit().exists()
    assert rig.props(service.label("ada"))["ActiveState"] == "inactive"
    assert rig.verbs()[-1] == "daemon-reload"


def test_bot_uninstall_with_nothing_installed_says_so_in_systemd_words(rig, monkeypatch):
    monkeypatch.setenv("DC_AGENT", "ada")
    r = CliRunner().invoke(cli, ["bot", "uninstall"])
    assert r.exit_code == 0, r.output
    assert r.output.strip().splitlines()[-1] == "no systemd user unit was installed"


def test_bot_uninstall_with_no_user_bus_is_one_line_exit_1(rig, monkeypatch):
    monkeypatch.setenv("DC_AGENT", "ada")
    rig.set(nobus=True)
    r = CliRunner().invoke(cli, ["bot", "uninstall"])
    assert r.exit_code == 1, r.output
    assert "systemd --user cannot be reached" in r.output
    assert "Traceback" not in r.output


def test_the_unit_reads_back_the_job_it_was_rendered_from(tmp_path):
    """Every field the readers use survives job -> unit -> read_job, values
    with spaces, %, $, quotes and backslashes included (systemd would expand
    an unescaped % or $)."""
    env = {"PATH": service.BASE_PATH, "DC_AGENT": "ada", "DC_NAME": 'Ada "the" Bot',
           "DC_MESSAGE": "/opt/my tools/message", "DC_X": "50% of $HOME \\ done"}
    j = {"Label": service.label("ada"), "ProgramArguments": [PYTHON, "-m", "sessionphone.bridge.bot", "ada"],
         "EnvironmentVariables": env, "WorkingDirectory": "/srv/phone state", "RunAtLoad": True,
         "KeepAlive": True, "ThrottleInterval": 30,
         "StandardOutPath": "/srv/log/bot.launchd.log", "StandardErrorPath": "/srv/log/bot.launchd.log"}
    p = tmp_path / f"{j['Label']}.service"
    p.write_text(service.render_unit(service.job_spec(j, "ada")))
    got = service.read_job(p)
    assert got["EnvironmentVariables"] == env
    assert got["ProgramArguments"] == j["ProgramArguments"]
    for k in ("WorkingDirectory", "StandardOutPath", "StandardErrorPath", "KeepAlive"):
        assert got[k] == j[k], k
