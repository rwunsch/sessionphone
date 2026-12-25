"""The resident bot as this user's launchd job: install, uninstall, status.

Calls need a process that is always there: a phone rings for about two
minutes, and the invite handshake needs a live peer. So the bot runs under
launchd, not inside a Claude Code session. The job runs the interpreter
this CLI runs under (the plugin's own venv, which `uv run` built), so a
plugin update means running `sessionphone bot install` again. It runs that
interpreter by its role name, <venv>/libexec/session-phone, so ps and top
show "session-phone", not "Python" (procname.py).

On Linux with systemd running, the same job is a systemd user unit,
~/.config/systemd/user/<label>.service, driven by sessionplatform's
SystemdUser (`systemctl --user`): the same label, argv, environment,
working folder and log files, rendered from the one job() dict
(job_spec). launchd() is asked first, so a Mac never reaches systemd, and
every launchd path below is unchanged. sessionphone 0.1.0 never ran on
Linux, so there is no legacy job there to retire.
"""
from __future__ import annotations

from sessionphone import _fileio

import contextlib
import json
import os
import pathlib
import plistlib
import shlex
import shutil
import subprocess
import sys
import time

from sessionplatform.services.base import Failed as _ManagerFailed
from sessionplatform.services.base import Unreachable as _Unreachable
from sessionplatform.services.spec import JobSpec, render_unit
from sessionplatform.services.systemd import SystemdUser, parse_unit, unit_name

from sessionphone import channels, displayname, paths, seat, settings
from sessionphone.bridge import dc_env, pidfile, seatmail, stt
from sessionphone.procname import named_python
from sessionphone import _private
from sessionplatform import services as platform_services

# every launchd label the kit ships is dev.sessionkit.<package>.<job>: the kit's label scheme
LABEL_PREFIX = "dev.sessionkit.phone.bot"
# the label sessionphone 0.1.0 installed under: read ONLY to find and retire that
# one old job for the same agent (install, uninstall, status). Never written.
LEGACY_LABEL_PREFIX = "com.sessionphone.bot"
# the legacy plist's EnvironmentVariables keys install ALWAYS regenerates from
# this host, so a differing value there is no carried setting moving (the
# carry-over guard). Every other key, dropped or changed, refuses the install.
REGENERATED_KEYS = {
    # launchd's bare PATH: always BASE_PATH, where the job finds its tools
    "PATH": "always written as BASE_PATH, the job's tool lookup",
}
# NOT exempt, on purpose: DC_EARS_SRC picks WHICH ears code the bot imports, and
# an operator may hand-set it (a checkout), so a changed one refuses like any key.
# launchd starts jobs with a bare PATH: no Homebrew (ffmpeg), no ~/.local/bin
BASE_PATH = "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
# where `uv tool install` puts a tool's shims, in uv's own order:
# UV_TOOL_BIN_DIR, XDG_BIN_HOME, XDG_DATA_HOME/../bin, ~/.local/bin
UV_BIN_DIRS = ("UV_TOOL_BIN_DIR", "XDG_BIN_HOME")
EARS_SHIM = "ears"
EARS_PROBE_S = 10.0
# install: how long to wait for a booted-out job to go, how many bootstraps to
# try, and how long a bootstrapped job has to show up in `launchctl print`
BOOTOUT_WAIT_S = 10.0
BOOTSTRAP_TRIES = 3
VERIFY_WAIT_S = 3.0
POLL_S = 0.2
# the clock and the sleep, as names the tests can replace
_clock = time.monotonic
_sleep = time.sleep
# sessionmail's MAIL-ROUTE settings, carried into the job from the installing
# shell, because the environment is sessionmail's one seam today (its setup says
# to set SESSIONMAIL_SENDMAIL=drop "in every agent's starting environment
# (launchd services included)"), and launchd gives a job no other environment.
# Why a named allowlist: these say HOW and WHERE this host's mail goes; the other
# SESSIONMAIL_* are the installing SEAT's (FROM_NAME, SUBSCRIBE, PAGE_RULES,
# PAGER_REQUIRED ...) and must not reach the bot.
# Each was read in sessionmail 148dd21: SESSIONMAIL_SENDMAIL picks the carrier
# (_drop.selected, _sender); RELAY_DOMAIN is general delivery's relay
# (_sender.preflight); HOME is the host's seat-files root (_seat.home); ROOT is
# the maildir root the drop writes to (_drop.mail_root); HOST is the sender's
# host (_drop, _sender, and our own seatmail.id_host). None is seat-scoped.
# NOT carried: SESSIONMAIL_ORIGIN (ORIGIN_VAR). It is the domain a signature is
# made on, and the reader verifies with its own: a value only the bot's job
# holds makes every mail verify bad. Signer and reader on one host read the
# same settings, so it needs no pin; a wanted one goes in sessionmail's
# settings key postfix.origin, which both sides read.
MAIL_KEYS = ("SESSIONMAIL_SENDMAIL", "SESSIONMAIL_RELAY_DOMAIN",
             "SESSIONMAIL_HOME", "SESSIONMAIL_ROOT", "SESSIONMAIL_HOST")
ORIGIN_VAR = "SESSIONMAIL_ORIGIN"
ORIGIN_NOT_CARRIED = (f"{ORIGIN_VAR} is set in this shell and NOT carried: a value the reader "
                      "lacks makes every mail verify bad; set it in sessionmail's settings key "
                      "postfix.origin, which both sides read")


def agent() -> str:
    """Who the bot speaks for, picked as install picks it (dc_env.agent_from):
    DC_AGENT, else this session's durable seat, else the one bot phone.json
    records, else the harness vendor's word (`session agent default`, else
    "claude")."""
    return dc_env.agent_from()[0]


def label(name: str | None = None) -> str:
    return f"{LABEL_PREFIX}.{name or agent()}"


def launch_agents_dir() -> pathlib.Path:
    """The user's LaunchAgents, where a Mac's job plist lives."""
    return pathlib.Path.home() / "Library" / "LaunchAgents"


def plist_path(name: str | None = None) -> pathlib.Path:
    """The job's file: its plist in ~/Library/LaunchAgents, or, on Linux with
    systemd (_manager), its user unit ~/.config/systemd/user/<label>.service."""
    sd = _manager()
    if sd is not None:
        return sd.job_path(label(name), pathlib.Path.home())
    return launch_agents_dir() / f"{label(name)}.plist"


def legacy_label(name: str | None = None) -> str:
    """The label sessionphone 0.1.0 gave this agent's job: the one exact old
    form install and uninstall retire, never a pattern."""
    return f"{LEGACY_LABEL_PREFIX}.{name or agent()}"


def legacy_plist_path(name: str | None = None) -> pathlib.Path:
    """The old job's plist, beside the new one in the same LaunchAgents."""
    return plist_path(name).with_name(f"{legacy_label(name)}.plist")


def uv_bin_dir() -> pathlib.Path:
    """The directory `uv tool install` links its shims into, read from this
    shell the way uv reads it."""
    for k in UV_BIN_DIRS:
        if os.environ.get(k):
            return pathlib.Path(os.environ[k])
    if os.environ.get("XDG_DATA_HOME"):
        return pathlib.Path(os.environ["XDG_DATA_HOME"]).parent / "bin"
    return pathlib.Path.home() / ".local" / "bin"


def ears_src() -> str | None:
    """The site-packages of an ears installed as a uv tool, for the job's
    DC_EARS_SRC; None if there is none.

    The bot runs the plugin venv's interpreter, and a uv tool is a venv of its
    own, so the bot cannot import it: PATH does not help (imports read
    sys.path), and PYTHONPATH puts the tool's compiled dependencies (numpy)
    ahead of the bot's, which crashes the bot when the two venvs run different
    Pythons. DC_EARS_SRC is added to sys.path by bridge/calls.py after the
    bot's own imports. The tool is found by its shim, not by its name (the
    distribution is `sessionvoice`, not `ears`): the shim in uv's bin dir is a
    link to <tool>/bin/ears, beside the tool's own python, which names its
    site-packages. A shim that is no link, or a site-packages with no ears
    package in it, carries nothing."""
    shim = uv_bin_dir() / EARS_SHIM
    if not shim.is_symlink():
        return None
    python = shim.resolve().parent / "python"
    if not python.exists():
        return None
    try:
        r = subprocess.run([str(python), "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
                           capture_output=True, text=True, timeout=EARS_PROBE_S, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    site = r.stdout.strip()
    if r.returncode != 0 or not site or not (pathlib.Path(site) / "ears").is_dir():
        return None
    return site


def carried_mail(environ=None) -> dict[str, str]:
    """The SESSIONMAIL_* settings the job carries: each of MAIL_KEYS set, and
    not empty, in ENVIRON (this shell). Nothing else is carried by this rule:
    no seat setting, and not the legacy SESSION_MAIL_* spelling."""
    e = os.environ if environ is None else environ
    return {k: e[k] for k in MAIL_KEYS if e.get(k)}


def mail_line(env, shell=None, probe=None) -> str:
    """What `bot install` says of the job's mail, judged on ENV, the job's own
    environment read back from its plist: which SESSIONMAIL_* it carried (by
    name; SESSIONMAIL_SENDMAIL with its value), and the carrier the bot's
    `message send` will use. With SESSIONMAIL_SENDMAIL unset it says how to get
    the mail drop, since a Mac's default MTA (seatmail.DEFAULT_MTA) is always
    there but sends nowhere without a configured postfix. When SHELL (the
    installing shell) sets SESSIONMAIL_ORIGIN, it says that was not carried,
    and where it belongs: a statement, never a refusal.
    PROBE is settings.mail_file's answer: when the installed sessionmail reads
    its own mail.json, a job that carries no SESSIONMAIL_SENDMAIL sends by the
    carrier sessionmail reads there (or its default), and the line says so.
    The carrier's words are seatmail.carrier_said's, the bot's own start line's."""
    carried = carried_mail(env)
    names = [f"{k}={v}" if k == seatmail.CARRIER_VAR else k for k, v in sorted(carried.items())]
    said = f"carried {', '.join(names)}" if names else "carried no SESSIONMAIL_* setting"
    mail_file = settings.shown(settings.MAIL_FILE)
    # the one speaker for the carrier; the advice around it is install's own
    kind, words = seatmail.carrier_said(env, probe)
    if kind == seatmail.NOT_KNOWN:
        line = f"{said}; the bot's mail carrier is {words}. Fix that file, then run `{INSTALL}` again"
    elif kind == seatmail.NOWHERE:
        line = f"{said}; the bot's mail goes {words}. Fix it, then run `{INSTALL}` again"
    else:
        line = f"{said}; the bot's mail goes by {words}"
        filed = (probe or {}).get(seatmail.CARRIER_KEY)
        if seatmail.CARRIER_VAR in carried:
            pass                        # the variable wins: sessionmail never reads the file
        elif filed is None:
            line += (f". With no MTA configured (no postfix) that mail reaches no one: export "
                     f"{seatmail.CARRIER_VAR}={seatmail.DROP}, then run `{INSTALL}` again")
        elif filed[0] != seatmail.DROP:
            line += (f". With no MTA configured (no postfix) that mail reaches no one: write "
                     f'"sendmail": "{seatmail.DROP}" in {mail_file}')
    if shell is not None and shell.get(ORIGIN_VAR):
        line += f". {ORIGIN_NOT_CARRIED}"
    return line


def claude_profile(environ=None) -> str | None:
    """The installing shell's CLAUDE_CONFIG_DIR when it names a profile other
    than the default ``~/.claude`` (absolute, normalised); else None. The bot's
    mail reaches a seat's live session only when the mail drop looks in that
    profile's sessions (V121), so the job carries it; the default adds nothing."""
    raw = (os.environ if environ is None else environ).get("CLAUDE_CONFIG_DIR", "")
    if not raw or not os.path.isabs(os.path.expanduser(raw)):
        return None
    path = os.path.normpath(os.path.expanduser(raw))
    return None if path == os.path.normpath(str(pathlib.Path.home() / ".claude")) else path


def job(name: str | None = None, python: str | None = None, given=None) -> dict:
    """The launchd job, as a dict. DC_* set in GIVEN are carried into it, so
    `DC_MESSAGE=... sessionphone bot install` configures the bot, and so are
    the mail-route SESSIONMAIL_* (MAIL_KEYS, carried_mail), so
    `SESSIONMAIL_SENDMAIL=drop sessionphone bot install` makes the bot's
    `message send` use the mail drop on a Mac with no MTA. Carried, never
    chosen here: the carrier is sessionmail's to pick.
    GIVEN is what install resolved (settings.resolve: this shell's values
    over the settings file's), else this shell; its SESSIONPHONE_ROOT is the
    root.
    An ears installed as a uv tool is carried as DC_EARS_SRC (ears_src), unless
    GIVEN sets DC_EARS_SRC itself."""
    name = name or agent()
    if given is None:
        given, root = os.environ, paths.root()
    else:
        r = given.get("SESSIONPHONE_ROOT")
        root = pathlib.Path(r).expanduser() if r else paths.default_root()
    env = {"PATH": BASE_PATH, "SESSIONPHONE_ROOT": str(root), "DC_AGENT": name,
           "PYTHONUNBUFFERED": "1"}
    env.update(carried_mail(given))
    env.update({k: v for k, v in given.items() if k.startswith("DC_") and v})
    env["DC_AGENT"] = name
    profile = claude_profile(given)
    if profile:
        env["CLAUDE_CONFIG_DIR"] = profile
    if "DC_EARS_SRC" not in env:
        src = ears_src()
        if src:
            env["DC_EARS_SRC"] = src
    # launchd's capture of the bot's output, in the bot's log folder (paths.log_dir):
    # ~/.sessionkit/phone/log/<bot>[/<profile>]/ under the default root, else
    # <root>/log/<bot>[/<profile>]/, the root being the one the bot runs under
    # (DC_ROOT, which wins, else SESSIONPHONE_ROOT: dc_env.root_of)
    log = str(paths.launchd_log(name, dc_env.profile(env), dc_env.root_of(env)))
    return {
        "Label": label(name),
        # the agent in argv, so `ps` tells two bots apart (dc-live reads the bot's bot.pid)
        "ProgramArguments": [python or sys.executable, "-m", "sessionphone.bridge.bot", name],
        "EnvironmentVariables": env,
        "WorkingDirectory": str(root),
        "RunAtLoad": True,
        # restart it whenever it exits, CLEAN EXITS TOO: {SuccessfulExit: False}
        # left a bot that exited 0 down for good, and nothing said so. The bot
        # exits non-zero when it is offline too long (bot.py Watchdog), and
        # launchd's restart is its reconnect. ThrottleInterval keeps a bot that
        # refuses to start (exit 2: no account yet, an unsafe root, a junk mail
        # host) from spinning: one try every 30 s, each one logging its refusal
        # to bot.log. launchd makes neither log's folder: install does
        # (paths.make_log_dir), before the job is loaded.
        "KeepAlive": True,
        "ThrottleInterval": 30,
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }


def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, check=False)


class NoLaunchd(Exception):
    """A launchd verb on a host without launchd: exit 2, one plain line."""


def launchd() -> bool:
    """Can this host run the bot's launchd job? macOS, with `launchctl` on
    PATH, where _launchctl runs it from."""
    return sys.platform == "darwin" and shutil.which("launchctl") is not None


def need_launchd(verb: str) -> None:
    """Refuse `verb` (bot install, uninstall, status) on a host with neither
    launchd nor systemd --user, before it reads or writes anything. Its words
    name the verb and the way that works there: the bot in the foreground,
    `bot run`."""
    if launchd() or systemd() or windows_tasks():
        return
    if sys.platform != "darwin":
        raise NoLaunchd(f"sessionphone {verb}: needs launchd (macOS) or systemd --user (Linux); "
                        "neither is running here. Run the bot with `sessionphone bot run`.")
    raise NoLaunchd(f"sessionphone {verb}: launchctl is not on PATH (macOS keeps it in /bin). "
                    "Put /bin on PATH, or run the bot with `sessionphone bot run`.")


def systemd() -> bool:
    """Can this host run the bot as a systemd user unit? Yes when
    sessionplatform's pick (services.current(): SESSIONPLATFORM_SERVICE_MANAGER,
    else Linux with systemd running) is systemd --user."""
    try:
        return isinstance(platform_services.current(), SystemdUser)
    except platform_services.NoManager:
        return False


def _manager():
    """The service manager the bot's job runs under when it is not launchd:
    systemd --user on Linux (SystemdUser), Task Scheduler on Windows
    (sessionplatform's TaskScheduler); None on a Mac, whose launchd path is
    unchanged, and where there is neither. launchd() is asked first, so a Mac
    never gets here."""
    if launchd():
        return None
    if systemd():
        return SystemdUser()
    if windows_tasks():
        return platform_services.current()
    return None


def windows_tasks() -> bool:
    """Can this host run the bot as a Task Scheduler task? Yes when
    sessionplatform's pick (services.current()) is Task Scheduler (Windows)."""
    try:
        return type(platform_services.current()).__name__ == "TaskScheduler"
    except platform_services.NoManager:
        return False


def job_word() -> str:
    """What the bot's job is called here: "launchd job", "systemd user unit" or "scheduled task"."""
    m = _manager()
    if m is None:
        return "launchd job"
    return "systemd user unit" if isinstance(m, SystemdUser) else "scheduled task"


class UserManagerDown(RuntimeError):
    """`systemctl --user` could not be asked (no user bus in this shell) or
    failed: exit 1, its words, never a traceback."""


@contextlib.contextmanager
def _asking(sd: SystemdUser):
    """sessionplatform's Unreachable and Failed, as UserManagerDown."""
    try:
        yield
    except _Unreachable as exc:
        raise UserManagerDown(sd.unreachable_words(exc)) from None
    except _ManagerFailed as exc:
        raise UserManagerDown(f"systemctl --user failed: {exc}") from None


def domain() -> str:
    return f"gui/{os.getuid()}"


# the seat step's refusals (seat.py), here beside install's others
NoSigner = seat.NoSigner         # no usable key: exit 2, naming the steps
SeatFailed = seat.SeatFailed     # `message seat agent --install` failed: exit 1, naming the recovery
NoBox = seat.NoBox               # the agent's box is not on this host: exit 2


class NoMailHost(Exception):
    """The bot's own address would be <agent>-chat@<junk host>: set DC_HOST. Exit code 2."""


class NoSTTModel(Exception):
    """The job's DC_STT_URL names no model: its kind is unknown or has no
    default, and DC_STT_MODEL is unset. The bot would refuse to start
    (bot.check_stt), so install refuses first. Exit code 2, naming both
    settings."""


class ProfileFiles(Exception):
    """A named profile's job would read the default profile's allow-list or
    callers file (dc_env.profile_files_problem). The bot would refuse to start
    (bot.check_profile_files), so install refuses first. Exit code 2, naming
    the file, the setting and the fix in the bot's own words."""


class NoCallers(Exception):
    """Nobody may ring the bot: no address in the callers file, and no --owner.
    Or DC_CALLERS is set, which grants nothing. Exit code 2, naming the
    file."""


class NoChannels(Exception):
    """The bot could send nowhere: channels.txt is missing or empty and there
    is no owner to seed it from (no --owner, no owner line in the callers
    file), or the file is there but the bot would refuse it. Exit code 2,
    naming the file."""


class LegacyCarryOver(Exception):
    """The legacy job's plist carries a setting the new job would drop or
    change: a rename must never silently move a bot's calls dir or its
    recording switch. Refused before anything is written. Exit code 2, naming
    each key old -> new and the fix."""


class CallLive(Exception):
    """A call is up on a bot this verb would stop (live_call): booting its job
    out drops the call, with no warning to the person on it. Refused before
    anything is written or booted out, unless --force. Exit code 2, the line
    CALL_LIVE first, then the call as dc-live says it."""


# the refusal's first words, as the task asked them
CALL_LIVE = "a call is live; hang up or pass --force"


class LegacyStillLoaded(RuntimeError):
    """The legacy job was booted out but launchd still lists it after
    BOOTOUT_WAIT_S: the new job is not started beside it (never two bots on one
    account). Exit code 1, saying what is on disk and to re-run install."""


class RivalStillLoaded(RuntimeError):
    """A bot --replace retires was booted out but launchd still lists it after
    BOOTOUT_WAIT_S: the new job is not started beside it (never two bots on one
    account). Exit code 1, saying what is on disk and to re-run install."""


class NotLoaded(RuntimeError):
    """`bot install` wrote the plist but launchd does not have the job loaded,
    so the bot is not running. Never reported as installed."""


def _loaded(target: str) -> bool:
    return _launchctl("print", target).returncode == 0


def _wait(target: str, loaded: bool, wait_s: float) -> bool:
    """Poll `launchctl print` until the job's loaded state is `loaded`, for
    at most wait_s. -> whether it got there."""
    deadline = _clock() + wait_s
    while True:
        if _loaded(target) == loaded:
            return True
        if _clock() >= deadline:
            return False
        _sleep(POLL_S)


def _bootstrap(p: pathlib.Path, target: str) -> None:
    """Bootstrap the plist once the old job has gone, then check that it is
    loaded. Raises NotLoaded, with launchctl's reason, if it is not.

    bootout returns before launchd has removed the job, and a bootstrap in
    that window fails "5: Input/output error" (or races, leaving nothing
    loaded). So: wait, bounded, for `print` to stop finding the old job; then
    bootstrap, retrying error 5 with a growing pause; then VERIFY.
    The same wait lives in sessionvoice's ears/services.py:154 (_bootstrap);
    it is the shared piece to adopt when it is shared, not copied here."""
    _wait(target, loaded=False, wait_s=BOOTOUT_WAIT_S)
    why = ""
    for attempt in range(1, BOOTSTRAP_TRIES + 1):
        r = _launchctl("bootstrap", domain(), str(p))
        if r.returncode == 0:
            why = ""
            break
        why = (r.stderr or r.stdout or f"exit {r.returncode}").strip()
        if r.returncode != 5 or attempt == BOOTSTRAP_TRIES:
            break
        _sleep(float(attempt))      # 1 s, then 2 s: the window can outlast print's answer
    if why:
        raise NotLoaded(f"{target} is NOT loaded: launchctl bootstrap {domain()} {p} failed"
                        f" ({attempt} {'try' if attempt == 1 else 'tries'}): {why}."
                        " The bot is not running. Run `sessionphone bot install` again.")
    if not _wait(target, loaded=True, wait_s=VERIFY_WAIT_S):
        raise NotLoaded(f"{target} is NOT loaded: launchctl bootstrap answered 0, but"
                        f" `launchctl print {target}` does not find the job."
                        " The bot is not running. Run `sessionphone bot install` again.")


def job_spec(j: dict, name: str) -> JobSpec:
    """The launchd job J (job()) as sessionplatform's JobSpec, field for field:
    ProgramArguments (the role-name interpreter), EnvironmentVariables,
    WorkingDirectory, RunAtLoad, KeepAlive, ThrottleInterval and both logs."""
    return JobSpec(label=j["Label"], argv=tuple(j["ProgramArguments"]),
                   env=dict(j["EnvironmentVariables"]), workdir=j.get("WorkingDirectory"),
                   keepalive=j["KeepAlive"], throttle=j.get("ThrottleInterval"),
                   stdout=j.get("StandardOutPath"), stderr=j.get("StandardErrorPath"),
                   description=f"sessionphone bot {name}", run_at_load=j["RunAtLoad"])


def _unit_loaded(sd: SystemdUser, lab: str) -> bool:
    """launchd's "loaded", in systemd's words: the unit runs, has failed, or
    is enabled (sessionplatform's listed())."""
    return lab in sd.listed(pathlib.Path.home())


def _unit_wait(sd: SystemdUser, lab: str, loaded: bool, wait_s: float) -> bool:
    """_wait, for a unit: poll until its loaded state is LOADED, at most WAIT_S."""
    deadline = _clock() + wait_s
    while True:
        if _unit_loaded(sd, lab) == loaded:
            return True
        if _clock() >= deadline:
            return False
        _sleep(POLL_S)


def _write_unit(sd, spec: JobSpec, p: pathlib.Path) -> None:
    """Write the unit at P whole, 0600 as the plist is (its Environment= names
    the signer's socket and key), then have the user manager read it. Another
    manager (Task Scheduler) writes its own job file and task, 0600 where the
    OS has modes."""
    if not isinstance(sd, SystemdUser):
        sd.install(spec, pathlib.Path.home(), mode=0o600)
        return
    tmp = p.with_name(f".{p.name}.part")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _fileio.BINARY, 0o600)
    with open(fd, "w", encoding="utf-8") as fh:
        os.fchmod(fh.fileno(), 0o600)
        fh.write(render_unit(spec))
    tmp.replace(p)
    sd.systemctl("daemon-reload")


def _drop_job(sd, lab: str, p: pathlib.Path) -> None:
    """Delete the job's file P (the caller has stopped LAB). systemd: the file
    and a reload, as always; another manager (Task Scheduler) deletes its
    task and files with `remove`."""
    if isinstance(sd, SystemdUser):
        p.unlink()
        sd.systemctl("daemon-reload")
    else:
        sd.remove(lab, pathlib.Path.home())


def _word(sd) -> str:
    """What SD calls the bot's job: the same words as job_word(), from the manager in hand."""
    return "systemd user unit" if isinstance(sd, SystemdUser) else "scheduled task"


def _how(sd, verb: str, lab: str = "") -> str:
    """The command that does VERB to the bot's job, in this manager's words:
    `systemctl --user VERB UNIT` on Linux, Task Scheduler's on Windows."""
    if isinstance(sd, SystemdUser):
        return f"systemctl --user {verb} {unit_name(lab)}".rstrip()
    return f"Task Scheduler ({verb})"


def _start_unit(sd: SystemdUser, j: dict, name: str, p: pathlib.Path) -> None:
    """install's last step on Linux: stop the old unit (a reinstall replaces
    it), write the new one, `enable --now` it, and check that it is loaded.
    Raises NotLoaded, with systemctl's reason, if it is not."""
    lab = j["Label"]
    again = " The bot is not running. Run `sessionphone bot install` again."
    try:
        sd.unload(lab)                 # a reinstall replaces the old unit; none there is fine
        _write_unit(sd, job_spec(j, name), p)
        ran = sd.load(lab, pathlib.Path.home())
        if ran.rc != 0:
            raise NotLoaded(f"{lab} is NOT loaded: {_how(sd, 'enable --now', lab)} "
                            f"failed: {ran.words}.{again}")
        if not _unit_wait(sd, lab, loaded=True, wait_s=VERIFY_WAIT_S):
            raise NotLoaded(f"{lab} is NOT loaded: {_how(sd, 'enable --now', lab)} answered 0, but "
                            f"`{_how(sd, 'status', lab)}` does not find it running "
                            f"or enabled.{again}")
    except _Unreachable as exc:
        raise NotLoaded(f"{lab} is NOT loaded: {sd.unreachable_words(exc)}.{again}") from None
    except _ManagerFailed as exc:
        raise NotLoaded(f"{lab} is NOT loaded: {_how(sd, 'start')} failed: {exc}.{again}") from None


def carry_over(legacy_env: dict, new_env: dict) -> list[tuple[str, str, str | None]]:
    """Every key of LEGACY_ENV (the old plist's EnvironmentVariables) that the
    new job's NEW_ENV drops or gives another value, except REGENERATED_KEYS:
    -> [(key, old, new or None)], sorted by key."""
    return [(k, str(v), str(new_env[k]) if k in new_env else None)
            for k, v in sorted(legacy_env.items())
            if k not in REGENERATED_KEYS and (k not in new_env or str(new_env[k]) != str(v))]


def _carried(key: str) -> bool:
    """Would `job()` carry KEY from the installing shell? DC_*, MAIL_KEYS, and
    SESSIONPHONE_ROOT (paths.root() reads it), so an old root is kept by
    re-running with it in the env, never by uninstalling first."""
    return (key.startswith("DC_") or key in MAIL_KEYS
            or key in ("SESSIONPHONE_ROOT", "CLAUDE_CONFIG_DIR"))


def check_carry_over(name: str, new_env: dict) -> None:
    """Refuse (LegacyCarryOver) when the legacy job's plist holds a setting the
    new job would drop or change, naming each key old -> new and the fix.
    No legacy plist: nothing to judge here (check_legacy_orphan asks launchd).
    An unreadable one refuses: what it carries cannot be known. Reads files
    only, never launchctl."""
    old = legacy_plist_path(name)
    if not old.exists():
        return
    retire = (f"or, if the change is meant, `sessionphone bot uninstall` first (it removes "
              f"{legacy_label(name)}), then `{INSTALL}`.")
    try:
        with open(old, "rb") as fh:
            legacy_env = plistlib.load(fh).get("EnvironmentVariables") or {}
        if not isinstance(legacy_env, dict):
            raise TypeError("EnvironmentVariables is not a dictionary")
    except (OSError, ValueError, TypeError, plistlib.InvalidFileException, AttributeError) as exc:
        raise LegacyCarryOver(
            f"the legacy launchd job {legacy_label(name)} has a plist {old} that could not be "
            f"read ({exc}), so what it carries is not known and nothing was written. Fix or "
            f"remove it, {retire}") from exc
    moved = carry_over(legacy_env, new_env)
    if not moved:
        return
    lines = []
    for k, was, now in moved:
        how = "dropped" if now is None else repr(now)
        fix = ("the install name: see the last line" if k == "DC_AGENT"
               else f"re-run with {k}={shlex.quote(was)} in the env" if _carried(k)
               else ("install no longer carries it: a value the reader lacks makes every mail "
                     "verify bad; set it in sessionmail's settings key postfix.origin")
               if k == ORIGIN_VAR
               else f"install never carries {k}")
        lines.append(f"  {k}: {was!r} -> {how} ({fix})")
    agent_was = next((was for k, was, _ in moved if k == "DC_AGENT"), None)
    if agent_was is not None:
        # job() always sets DC_AGENT to the install name, so the env cannot keep the old
        # one; the name is install's pick, DC_AGENT first (cli: no name option).
        # A DC_AGENT=<old> install alone would leave this legacy job running beside it.
        # Both ways uninstall first, which removes the plist this guard compares, so each
        # install line carries the other moved keys install takes from the shell.
        keep, env = agent_was.strip().lower(), "".join(
            f"{k}={shlex.quote(was)} " for k, was, _ in moved if k != "DC_AGENT" and _carried(k))
        lost = [k for k, _, _ in moved if not _carried(k)]
        fix = (f"This legacy job's DC_AGENT is {agent_was}, not {name}: install as {keep} "
               f"(`sessionphone bot uninstall` first, it removes {legacy_label(name)}, then "
               f"`DC_AGENT={shlex.quote(agent_was)} {env}{INSTALL}`: install's name is "
               f"DC_AGENT, else this session's seat, else the one bot phone.json records, "
               f"else the harness vendor's word, else claude), or `sessionphone bot "
               f"uninstall` first to accept the change, then `{env}{INSTALL}`."
               if keep and keep != name else
               f"This legacy job's DC_AGENT is {agent_was!r}, which install keeps as no name "
               f"but {name} (it lowercases the name; an empty one is no name): `sessionphone "
               f"bot uninstall` first (it removes {legacy_label(name)}), then `{env}{INSTALL}`.")
        if lost:
            fix += f" Either way {', '.join(lost)} is dropped: install never carries it."
    elif all(_carried(k) for k, _, _ in moved):
        fix = f"Re-run `{INSTALL}` with the old values in the env, {retire}"
    else:   # a key install never carries cannot be kept by the env: only dropped, on purpose
        fix = (f"A key install never carries cannot be kept by the new job: if dropping it is "
               f"meant, `sessionphone bot uninstall` first (it removes {legacy_label(name)}), "
               f"then `{INSTALL}`.")
    raise LegacyCarryOver(
        f"the legacy launchd job {legacy_label(name)} ({old}) carries "
        f"{len(moved)} setting{'s' if len(moved) != 1 else ''} the new job "
        f"{label(name)} would drop or change, so nothing was written and nothing was "
        "booted out:\n" + "\n".join(lines) + "\n" + fix)


def check_legacy_orphan(name: str) -> None:
    """Refuse (LegacyCarryOver) when launchd has the legacy job loaded but its
    plist is gone: its env cannot be compared, so the carry-over guard cannot
    clear it. Asks launchd, so install runs it last, just before its first
    write: a refusal that comes earlier still makes no launchctl call."""
    if _manager() is not None:
        return                          # 0.1.0 was launchd only: no legacy job on Linux
    if legacy_plist_path(name).exists() or not _loaded(f"{domain()}/{legacy_label(name)}"):
        return
    raise LegacyCarryOver(
        f"legacy job {legacy_label(name)} is loaded but its plist is gone: its env cannot be "
        f"compared, so nothing was written and nothing was booted out. "
        f"`sessionphone bot uninstall` first (it boots out {legacy_label(name)}), then `{INSTALL}`.")


# >>> live-call-guard
def live_call(env) -> dict | None:
    """The call up on the bot a job with environment ENV runs, as dc-live
    judges it, else None. The bot writes call-live.json (calls.py LIVE_FILE:
    DC_LIVE, else <home>/call-live.json) when a call connects and removes it at
    hang-up; bot.pid (DC_PID_FILE, else <home>/bot.pid) says whether that
    bot runs (pidfile.started, dc-live's rule).
    A file with no running bot behind it is stale: the bot that wrote it is
    gone. So is a file older than the running bot (its `since` before the
    bot's start, one second allowed for ps's resolution): a bot stopped
    mid-call (a bootout's SIGTERM skips the bot's close) leaves the file, and
    the next bot never removes it. A file a running bot may have just written,
    but that cannot be read or has no `since`, counts as live: dropping a call
    is the harm, so the doubt refuses. -> the file's fields, plus `path`."""
    v = dc_env._get(env, "LIVE")
    live = pathlib.Path(v).expanduser() if v else dc_env.home(env) / "call-live.json"
    if not live.exists():
        return None
    v = dc_env._get(env, "PID_FILE")
    pid = pathlib.Path(v).expanduser() if v else dc_env.home(env) / "bot.pid"
    start, _why = pidfile.started(pid, dc_env.root_of(env))
    if start is None:
        return None
    try:
        d = json.loads(live.read_text(encoding="utf-8"))
        since = float(d["since"])
    except (OSError, ValueError, TypeError, KeyError) as exc:
        return {"path": str(live), "unreadable": f"{exc.__class__.__name__}: {exc}"}
    if since < start - 1:
        return None
    return {**d, "path": str(live)}


def _call_line(call: dict) -> str:
    """The call, as dc-live says it, for the refusal."""
    if "unreadable" in call:
        return (f"{call['path']} is there and its bot runs, but it cannot be read "
                f"({call['unreadable']}); a call may be connecting")
    try:
        mins = f", up {(time.time() - float(call['since'])) / 60:.0f} min"
    except (KeyError, TypeError, ValueError):
        mins = ""
    return (f"call msg {call.get('call_id')} - chat {call.get('chat_id')} with "
            f"{call.get('caller', '?')}{mins} ({call['path']})")


def _job_envs(plists, fallback) -> list[dict]:
    """The environment each job in PLISTS runs with: its plist's
    EnvironmentVariables, which the running bot read at its start, not this
    shell's (a reinstall may change the root or profile). With no plist
    readable at all (nothing installed, or a job install did not make), it is
    FALLBACK alone."""
    envs = [e for e in (_plist(p).get("EnvironmentVariables") for p in plists) if isinstance(e, dict) and e]
    return envs or [fallback]


def check_no_live_call(plists, fallback, force: bool = False) -> None:
    """Refuse (CallLive) while a call is up on the bot any job in PLISTS runs
    (live_call, judged on each plist's environment; on FALLBACK when no plist
    can be read), unless FORCE. Reads files and asks ps: never launchd, never
    a write."""
    if force:
        return
    for env in _job_envs(plists, fallback):
        try:
            call = live_call(env)
        except settings.Bad:
            continue        # no root to look in: no bot of this job's runs there
        if call is not None:
            raise CallLive(f"{CALL_LIVE}. {_call_line(call)}. Nothing was booted out.")
# <<< live-call-guard


def _retire_legacy(name: str, say) -> list[str]:
    """Boot out the legacy job if launchd has it, remove its plist if it
    exists, for this one agent's exact old label. -> one line per act, each
    also given to SAY. Raises LegacyStillLoaded, its plist kept, if launchd
    still lists the old job BOOTOUT_WAIT_S after the bootout: a re-run, which
    is safe, retires it then."""
    if _manager() is not None:
        return []                       # 0.1.0 was launchd only: no legacy job on Linux
    old_label = legacy_label(name)
    target = f"{domain()}/{old_label}"
    old = legacy_plist_path(name)
    said = []
    if _loaded(target):
        _launchctl("bootout", target)
        if not _wait(target, loaded=False, wait_s=BOOTOUT_WAIT_S):
            kept = f"its plist {old} is kept" if old.exists() else "it has no plist"
            raise LegacyStillLoaded(
                f"the legacy launchd job {old_label} is still going: launchd lists it "
                f"{BOOTOUT_WAIT_S:g} s after its bootout, so the new job {label(name)} was NOT "
                f"started and its plist was not written ({kept}). Re-run `{INSTALL}`: it is "
                "safe to repeat.")
        said.append(f"retired legacy launchd job {old_label} (booted out)")
    if old.exists():
        old.unlink()
        said.append(f"retired legacy launchd job {old_label} (plist removed)")
    for line in said:
        if say is not None:
            say(line)
    return said


def _retire_rivals(replace, say) -> list[str]:
    """Retire each bot `--replace` names (settings.Resolved.replace: bot ->
    the root it shared): boot out its job if launchd has it, remove its
    plist, and retire its legacy job too (_retire_legacy). -> one line per
    act, each also given to SAY. phone.json forgets it later, in
    settings.save, once the new job is loaded. Raises RivalStillLoaded, its
    plist kept, if launchd still lists it BOOTOUT_WAIT_S after the bootout:
    a re-run, which is safe, retires it then."""
    said = []
    sd = _manager()
    if sd is not None:
        for old, root in replace.items():
            line = _retire_rival_unit(sd, old, root)
            said.append(line)
            if say is not None:
                say(line)
        return said
    for old, root in replace.items():
        target = f"{domain()}/{label(old)}"
        p = plist_path(old)
        acts = []
        if _loaded(target):
            _launchctl("bootout", target)
            if not _wait(target, loaded=False, wait_s=BOOTOUT_WAIT_S):
                kept = f"its plist {p} is kept" if p.exists() else "it has no plist"
                raise RivalStillLoaded(
                    f"bot {old}'s launchd job {label(old)} is still going: launchd lists it "
                    f"{BOOTOUT_WAIT_S:g} s after its bootout, so the new job was NOT started "
                    f"({kept}). Re-run `{INSTALL} --replace {old}`: it is safe to repeat.")
            acts.append("booted out")
        if p.exists():
            p.unlink()
            acts.append("plist removed")
        line = (f"replaced bot {old}, on the same root ({root}): launchd job {label(old)} "
                f"{', '.join(acts) if acts else 'was not installed'}")
        said.append(line)
        if say is not None:
            say(line)
        said += _retire_legacy(old, say)
    return said


def _retire_rival_unit(sd: SystemdUser, old: str, root) -> str:
    """_retire_rivals for one bot on Linux: stop and disable its unit if the
    user manager has it, remove its unit file. -> the line said."""
    lab, p, acts = label(old), plist_path(old), []
    with _asking(sd):
        if _unit_loaded(sd, lab):
            sd.unload(lab)
            if not _unit_wait(sd, lab, loaded=False, wait_s=BOOTOUT_WAIT_S):
                kept = f"its unit {p} is kept" if p.exists() else "it has no unit file"
                raise RivalStillLoaded(
                    f"bot {old}'s {_word(sd)} {lab} is still going: it is listed "
                    f"{BOOTOUT_WAIT_S:g} s after `{_how(sd, 'disable --now')}`, so the new job "
                    f"was NOT started ({kept}). Re-run `{INSTALL} --replace {old}`: it is safe "
                    "to repeat.")
            acts.append("stopped")
        if p.exists():
            _drop_job(sd, lab, p)
            acts.append("unit removed")
    return (f"replaced bot {old}, on the same root ({root}): {_word(sd)} {lab} "
            f"{', '.join(acts) if acts else 'was not installed'}")


def _record_replaced(res, say) -> None:
    """After --replace: write the retired bots' names under the root
    (displayname.record_replaced), so the new bot's start takes the old
    agent's name as a default nobody chose. A failed write is said, not raised:
    the bot then keeps that name as the user's, and install's `name:` line
    gives the DC_NAME line that changes it."""
    if not res.replace:
        return
    try:
        displayname.record_replaced(dc_env.home(res.env, res.root), res.replace)   # the bot's own home
    except OSError as exc:
        if say is not None:
            say(f"warning: could not record the replaced bot under {res.root} ({exc.strerror or exc}); "
                "the bot keeps its current name at its start")


def install(name: str | None = None, owner: str | None = None,
            seeded=None, owner_key: str | None = None, say=None, seated=None, shell=None, forget=(),
            settled=None, registry: str | None = None, replace=(),
            force: bool = False, sets=None) -> pathlib.Path:
    """Write the plist (0600) and (re)load it, and check that launchd has it
    loaded. Refuses an unconfigured or unsafe root, a junk mail host, an STT
    URL with no model, and a bot nobody may ring, before it touches the old
    job. Raises NotLoaded if the job is not loaded.

    owner: the owner's Delta Chat address, approved in the callers file the
    job will read (DC_CALLERS_FILE, else <root>/callers.txt), bound to
    owner_key (`--owner-key FPR`) when it is given. Without a key, on a file
    from an older version, the line is unpinned and the bot's first start
    pins it (keygate.migrate); on a file that keeps keys it is refused
    (NoCallers), writing nothing, naming --owner-key. Without it the
    owner is whoever `sessionphone link` wrote there: there is nowhere else it
    is known, and the account cannot be opened while the old bot holds it.
    Nothing is read from the kit's operator setting: that is a mail address,
    and the owner must be a Delta Chat contact. Refused while DC_CALLERS is
    set: it grants nothing, and the job would carry it.

    The bot's allow-list is seeded here too, before launchd (plan_channels,
    write_channels), and judged before anything is written, so a refused install
    writes nothing: seeded, if given, is called with the channels.Entry written,
    if one was.

    A legacy job for the same agent (legacy_label: sessionphone 0.1.0's) is
    retired before the new plist is written: booted out if loaded, its plist
    removed if it exists, each act given to SAY as one line. Refused first
    (LegacyCarryOver, writing nothing) if its plist carries a setting the new
    job would drop or change (check_carry_over), or if it is loaded with its
    plist gone (check_legacy_orphan). Raises LegacyStillLoaded, the new job
    neither written nor started, if launchd still lists it after its bootout.

    Another bot phone.json records on the same root (one Delta Chat account)
    is refused (settings.Rival, exit 2, writing nothing), naming it, unless
    REPLACE (`--replace NAME`) names it. Then, where the legacy job is
    retired, its job is booted out and its plist removed (_retire_rivals),
    and phone.json forgets it once the new job is loaded. Raises
    RivalStillLoaded, the new job neither written nor started, if launchd
    still lists it after its bootout.

    A call live on any bot this run would boot out (this job, the legacy
    job, each --replace rival; check_no_live_call, each judged on its plist's
    environment) refuses (CallLive, exit 2), the last refusal before the
    first write, so nothing is written or booted out; FORCE (`--force`) goes
    ahead and the call drops.

    The bot's seat (seat.py), after every refusal above and before install's
    first write of its own: DC_MESSAGE is pinned to the installing shell's
    `message`. Whether a signer is wanted is seatmail.signing()'s ruling on
    the job's environment (the carrier this bot's own `message send` will
    use), never install's. On the mail drop with no signer given or saved the
    seat step is skipped, and so is the signer half of the start check: no
    key, no registry, no agent. A carrier sessionmail refuses, or one that
    cannot be known, refuses (seat.NoCarrier, a NoSigner), writing nothing.
    DC_SIGNER_* given (this shell's, or saved) are used as they are, on any
    carrier. REGISTRY (`--registry DIR`) asks for a key on any carrier, the
    drop included: with no DC_SIGNER_* given, install runs the seat's agent
    and, only if sessionmail says the seat has no key yet, first mints it
    into REGISTRY (seat.key: `message seat init --registry DIR <seat>`); a
    key already there is never minted again. The signer it prints is then
    SAVED (settings.Resolved.keyed), so later installs and starts sign
    without --registry. Else, with neither, and a sessionmail whose `message seat agent --help`
    says `Capability: install`, install runs `message seat agent --install
    <seat>` and the job carries the socket and .pub it prints (derived on
    each run, so never saved); a seat not yet minted, or any other refusal,
    is NoSigner and a failure SeatFailed, with nothing of the bot written.
    With only one set, or a sessionmail without that line, install refuses
    (NoSigner) with the bot's own start-up refusal, naming the steps, and
    writes nothing. Then the bot's own start check (seatmail.check) runs on
    the job's environment, and the box Delta text goes to is made and proved
    there (`message setup --box`, `message path`), so a job that would refuse
    to start, or mail no box, is never loaded. SEATED, if given, is
    called with (seat.Seat, seat.Box) once the job is loaded. SHELL is the
    installing shell's environment (os.environ).

    What the job carries is resolved FIRST (settings.resolve), the bot's name
    and root before anything else: this shell's values, then the settings
    file's (settings.FILE), then the default. A file that cannot be used, two
    bots recorded and no name, a locked key this shell changes, or a saved
    signer path that is gone refuses (settings.Bad, exit 2), writing nothing;
    when this sessionmail can run the seat's agent (seat.runs_agent), that
    refusal also names the --forget that lets install run it.
    FORGET names keys to drop from the file. SETS ({key: value}, `--set`)
    names host-only keys (settings.HOST_ONLY) to write into it: judged in
    resolve, never carried by the job. The file is written only once
    the job is loaded (settings.save), so a refused or failed install leaves
    the last settings that worked; SETTLED, if given, is then called with the
    settings.Resolved, its env the job's. A save that fails still calls
    SEATED and SETTLED (the job is loaded), then raises settings.NotSaved,
    its `plist` the job's plist. With the settings, the package's schema for
    phone.json is installed beside it (settings.install_schema); a schema
    that cannot be written is said to SAY as a warning, and changes nothing else.
    So is the Seat's own warning (seat.run_agent: `message seat agent
    --install` answered 3, its service file not written), as soon as the
    agent is run: the install goes on with the signer it printed."""
    shell = os.environ if shell is None else shell
    res = settings.resolve(shell, name=name, forget=forget,
                           runs_agent=lambda given: seat.runs_agent(given, shell), replace=replace,
                           sets=sets)
    name = res.name
    paths.ensure_private(at=res.root)
    j = job(name, python=named_python(), given=res.given)
    env = j["EnvironmentVariables"]
    # judged on the environment the job will carry, so the bot it starts would not refuse
    why = dc_env.host_problem(env)
    if why:
        raise NoMailHost(why)
    # the bot's own start check (bot.check_stt), reused so the two cannot drift
    why = stt.check(dc_env.stt_url(env), dc_env.stt_model(env))
    if why:
        raise NoSTTModel(why)
    # the bot's own start check (bot.check_profile_files), on the job's env, before any write
    why = dc_env.profile_files_problem(env)
    if why:
        raise ProfileFiles(why)
    why = dc_env.callers_ignored(env)
    if why:     # before anything is written: the job would carry a setting that does nothing
        raise NoCallers(f"{why} `sessionphone bot install` refuses while it is set: unset it, "
                        "then run it again.")
    # before anything is written: a rename must not move a carried setting
    check_carry_over(name, env)
    if owner_key is not None and not owner:
        raise ValueError("--owner-key needs --owner ADDR")
    if owner:
        # a refused install writes NOTHING: judge the
        # list before add_owner touches the callers file
        plan = plan_channels(env, owner, owner_key=owner_key)
        owner_key = judge_owner(owner, owner_key, dc_env.callers_file(env))
    else:
        why = dc_env.callers_problem(env)
        if why:
            raise NoCallers(why)
        plan = plan_channels(env)     # nothing written yet: the callers refusal comes first
    me = seat.seat_name(env, name)
    # writes nothing: no signer it can get refuses here. --registry asks for a key on any carrier
    given = seat.plan(env, me, shell, keyed=registry is not None)
    check_legacy_orphan(name)          # before the first write
    # the last refusal before the first write: never drop a live call on
    # any job this run boots out: the rivals --replace names, the legacy job, this one
    check_no_live_call([plist_path(n) for n in res.replace] + [legacy_plist_path(name), plist_path(name)],
                       env, force)
    if given:
        made = given
    elif registry is not None:         # sessionmail's writes: the seat's key if absent, its agent
        made = seat.key(env, me, shell, registry)
        res.keyed = {k: env[k] for k in seat.SIGNER_VARS}   # saved: later installs and starts sign
    else:
        made = seat.run_agent(env, me, shell)   # sessionmail's write: the seat's agent
    if made.warning and say is not None:     # run_agent's exit 3: the agent runs, said once
        say(made.warning)
    why = seatmail.check(env, seat=me)           # the bot's own start check, on the job's env
    if why:
        raise NoSigner(why)
    box = seat.ensure_box(env, shell)
    if owner:
        add_owner(owner, dc_env.callers_file(env), owner_key)
        why = dc_env.callers_problem(env)
        if why:
            raise NoCallers(why)
    entry = write_channels(plan)
    if entry is not None and seeded is not None:
        seeded(entry)
    try:
        _retire_rivals(res.replace, say)   # never two bots on one account: --replace NAME
        _record_replaced(res, say)     # the bot's start renames a default it carried
        _retire_legacy(name, say)      # never two bots on one account
    except (LegacyStillLoaded, RivalStillLoaded) as exc:   # say what this run did write
        wrote = [f"{owner.strip().lower()} approved in {dc_env.callers_file(env)}"] if owner else []
        if entry is not None:
            wrote.append(f"channel {entry.name} {entry.target} listed in {dc_env.channels_file(env)}")
        if not wrote:
            raise
        raise type(exc)(f"{exc} Kept from this run: {'; '.join(wrote)}.") from None
    p = plist_path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    # launchd opens the log at the job's start and makes no folder for it
    paths.make_log_dir(pathlib.Path(j["StandardErrorPath"]).parent)
    sd = _manager()
    if sd is not None:                 # Linux: the same job, as a systemd user unit
        _start_unit(sd, j, name, p)
    else:
        target = f"{domain()}/{label(name)}"
        _launchctl("bootout", target)      # a reinstall replaces the old job
        tmp = p.with_suffix(".plist.part")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _fileio.BINARY, 0o600), "wb") as fh:
            plistlib.dump(j, fh)
        tmp.replace(p)
        _bootstrap(p, target)
    res.env = dict(env)
    unsaved = None
    try:
        settings.save(res)             # only once the job is loaded
    except settings.NotSaved as exc:   # the job runs: say all of it, then this
        unsaved = exc
    try:
        settings.install_schema()      # beside phone.json, where the kit's reader looks
    except OSError as exc:
        if say is not None:
            say(f"warning: the settings schema was not installed at "
                f"{settings.shown(settings.schema_path())} ({exc.strerror or exc})")
    if seated is not None:
        seated(made, box)
    if settled is not None:
        settled(res)
    if unsaved is not None:
        unsaved.plist = p
        raise unsaved
    return p


def judge_owner(addr: str, key: str | None, path: pathlib.Path) -> str | None:
    """Judge --owner ADDR [--owner-key KEY] against the callers file at PATH,
    writing NOTHING. -> KEY normalised (None without one). Raises ValueError
    for a key that is not a fingerprint, and NoCallers when the line could
    not ring: ADDR already pinned to another key, or no key given for a file
    that keeps keys (keygate.MARKER) where ADDR is not pinned yet."""
    from sessionphone import keygate
    addr = addr.strip().lower()
    entries = keygate.read_caller_entries(path)
    have = next((e.key for e in entries if e.addr == addr and e.key), None)
    if key is not None:
        norm = keygate.normalize(key)
        if norm is None:
            raise ValueError(f"--owner-key {key!r} is not a key fingerprint (40 or 64 hex digits)")
        if have and have != norm:
            raise NoCallers(f"{addr} is already pinned to key {have} in {path}; "
                            f"`sessionphone callers pin {addr} --key FPR` replaces it")
        return norm
    if not have and keygate.is_marked(path):
        raise NoCallers(f"--owner {addr} with no --owner-key: {path} binds each caller to a key, so "
                        f"an address alone would be refused until pinned. Give --owner-key FPR "
                        f"({keygate.SHOWS}); nothing was written.")
    return None


def add_owner(addr: str, path: pathlib.Path, key: str | None = None) -> bool:
    """Approve addr as the owner in the callers file at path (made 0600, its
    directory 0700 if new), bound to KEY when given. -> False if nothing
    changed. Raises ValueError, writing nothing, if addr is not an address."""
    # account starts no rpc on import, but it is heavy: only when an owner is named
    from sessionphone.account import add_caller
    if "@" not in addr.strip():
        raise ValueError(f"--owner {addr!r} is not an address (want name@domain)")
    _private.make(path.parent, parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return add_caller(addr, f"owner, named by `sessionphone bot install --owner`, {stamp}", path, key=key)


INSTALL = "sessionphone bot install"     # plan_channels' default RETRY: install's own wording


def plan_channels(env: dict, owner: str | None = None, retry: str = INSTALL,
                  owner_key: str | None = None) -> tuple | None:
    """Judge the list dc_env.channels_file(env), writing NOTHING.

    -> None if it already has entries (it is left alone), else (path, addr,
    note, key): the owner line to seed, from OWNER (--owner, bound to
    OWNER_KEY, else to the key the callers file pins to OWNER), else from the
    callers file's owner line and its key. No key: the line is unpinned, for
    the bot's first start to pin (channels.migrate). Raises NoChannels, naming the file, when there is no one
    to seed it with, or when the file is there but the bot would refuse it
    (loose, unreadable): install never tightens it quietly, which would lift
    the bot's refusal of a loose list. Raises ValueError if OWNER is not an address. So every
    refusal comes before install writes anything.
    RETRY is the command a loose or unreadable list's refusal says to run again
    once it is fixed: install's own, unless `channels seed` calls it,
    whose bots install did not make (re-running install there would write a
    second launchd job for the same account). For the same reason, a seed with
    no owner line leads with `channels add owner ADDR`, never `bot install --owner`."""
    path = dc_env.channels_file(env)
    listing = channels.load(path, log=lambda _msg: None)
    if listing.refusal and path.exists():
        raise NoChannels(f"the bot would send NOWHERE: {listing.refusal}. Fix it, then run "
                         f"`{retry}` again.")
    if listing.entries:
        return None
    callers = dc_env.callers_file(env)
    from sessionphone import keygate
    entries = keygate.read_caller_entries(callers)
    if owner:
        addr, came = owner.strip().lower(), "named by `sessionphone bot install --owner`"
        norm = channels.parse_target(addr)
        if norm is None or norm.startswith("chat:"):
            raise ValueError(f"--owner {owner!r} is not an address (want name@domain)")
        key = keygate.normalize(owner_key) if owner_key is not None else None
        if key is None:
            key = next((e.key for e in entries if e.addr == addr and e.key), None)
    else:
        found = next((e for e in entries if e.note.lower().startswith("owner")), None)
        addr, came = (found.addr if found else None), f"the owner line of {callers}"
        key = found.key if found else None
    if not addr:
        what = "has no channel in it" if path.exists() else "does not exist"
        if retry == INSTALL:
            name = (f"Name the owner: run `sessionphone link` and let them scan the invite (the "
                    f"first to join becomes the owner), or `sessionphone bot install --owner ADDR` "
                    f"(writes `owner ADDR` into {path}), or `sessionphone channels add owner ADDR`; "
                    f"{dc_env.DELTA_ADDR}.")
        else:   # `channels seed`: its bots were not made by install, so never lead with it
            name = (f"Name the owner: `DC_CHANNELS_FILE={shlex.quote(str(path))} sessionphone "
                    f"channels add owner ADDR` (writes `owner ADDR` into {path}), or run "
                    f"`sessionphone link` and let them scan the invite (the first to join becomes "
                    f"the owner), then run `{retry}` again; {dc_env.DELTA_ADDR}.")
        raise NoChannels(
            f"the bot would send NOWHERE: {path} {what}, and there is no owner to list in it "
            f"(no --owner, and no owner line in {callers}), so every send would be refused. "
            + name)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return path, addr, f"owner, {came}, {stamp}", key


def write_channels(plan: tuple | None) -> channels.Entry | None:
    """Write what plan_channels judged: -> the Entry written, or None (nothing to do,
    or the address is already listed). Raises NoChannels if the write is refused."""
    if plan is None:
        return None
    path, addr, note, key = plan
    _private.make(path.parent, parents=True, exist_ok=True)
    try:
        return channels.seed_owner(addr, note, path, key=key)
    except ValueError as exc:
        raise NoChannels(f"the bot would send NOWHERE: {exc}") from exc


def uninstall(name: str | None = None, force: bool = False) -> list[str]:
    """Stop the job and remove its plist, and the same for a legacy job of
    this agent (legacy_label). -> one line per job removed, saying what was
    done to it; empty if neither job was there. Refused (CallLive), nothing
    stopped or removed, while a call is up on either job's bot (live_call:
    each judged on its plist's environment, else this shell's), unless
    FORCE."""
    name = name or agent()
    sd = _manager()
    if sd is not None:
        return _uninstall_unit(sd, name, force)
    check_no_live_call([plist_path(name), legacy_plist_path(name)], os.environ, force)
    said = []
    for lab, p, what in ((label(name), plist_path(name), "removed launchd job"),
                         (legacy_label(name), legacy_plist_path(name), "retired legacy launchd job")):
        acts = []
        if _launchctl("bootout", f"{domain()}/{lab}").returncode == 0:
            acts.append("booted out")
        if p.exists():
            p.unlink()
            acts.append("plist removed")
        if acts:
            said.append(f"{what} {lab} ({', '.join(acts)})")
    return said


def _uninstall_unit(sd: SystemdUser, name: str, force: bool) -> list[str]:
    """uninstall on Linux: stop and disable the unit, remove its file. Refused
    (CallLive) as on a Mac. Raises UserManagerDown when systemctl --user
    cannot be asked."""
    check_no_live_call([plist_path(name)], os.environ, force)
    lab, p, acts = label(name), plist_path(name), []
    with _asking(sd):
        if _unit_loaded(sd, lab) and sd.unload(lab).rc == 0:
            acts.append("stopped")
        if p.exists():
            _drop_job(sd, lab, p)
            acts.append("unit removed")
    return [f"removed {_word(sd)} {lab} ({', '.join(acts)})"] if acts else []


def read_job(p: pathlib.Path) -> dict:
    """The job file at P in plist keys: a plist as plistlib reads it, a
    systemd unit (.service) as sessionplatform's parse_unit reads it
    (EnvironmentVariables, ProgramArguments, WorkingDirectory, KeepAlive,
    StandardOutPath, StandardErrorPath). Raises OSError, ValueError or
    plistlib.InvalidFileException."""
    if p.suffix == ".service":
        return parse_unit(p.read_text(encoding="utf-8"))
    with open(p, "rb") as fh:
        return plistlib.load(fh)


def _plist(p: pathlib.Path) -> dict:
    """The job file at P (read_job) as a dict; {} when it is missing or unreadable."""
    try:
        j = read_job(p)
        return j if isinstance(j, dict) else {}
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}


def log_paths(name: str | None = None) -> tuple[pathlib.Path, pathlib.Path]:
    """(the bot's own log, launchd's log for its job), as the installed plist
    names them. The bot's: DC_LOG, else <log folder>/bot.log (dc_env.log_for_reader;
    the folder is ~/.sessionkit/phone/log/<bot>[/<DC_PROFILE>]/ under the default
    root, else <root>/log/<bot>[/<DC_PROFILE>]/, paths.log_dir), unless only the
    bot's old log is there (a bot not started on this version yet):
    <home>/bot.log, the home being <root>[/<DC_PROFILE>], the root being DC_ROOT,
    else SESSIONPHONE_ROOT, else paths.root(). launchd's: the job's
    StandardErrorPath, which an older plist names where it was then
    (<root>/bot.launchd.log, or the kit's folder), else paths.launchd_log,
    unless only <root>/bot.launchd.log is there. Read from the plist, never this
    shell, so a job not yet installed again is still found where it writes."""
    name = name or agent()
    j = _plist(plist_path(name))
    env = j.get("EnvironmentVariables") or {}
    env = env if isinstance(env, dict) else {}
    r = dc_env._get(env, "ROOT") or env.get("SESSIONPHONE_ROOT")
    root = pathlib.Path(r).expanduser() if r else paths.root()
    bot_log = dc_env.log_for_reader(env, agent=name, root=root)
    err = j.get("StandardErrorPath")
    if isinstance(err, str) and err:
        launchd_log = pathlib.Path(err)
    else:
        launchd_log = paths.legacy_or(paths.launchd_log(name, dc_env.profile(env), root),
                                      root / paths.LAUNCHD_LOG)
    return bot_log, launchd_log


def undelivered_dir(name: str | None = None) -> pathlib.Path:
    """The bot's undelivered spool (bridge/spool.py), as the installed plist
    names it: DC_UNDELIVERED, else <home>/undelivered, the home being
    <DC_ROOT, else SESSIONPHONE_ROOT, else the root>[/<DC_PROFILE>] (bin/dc-env's
    DC_UNDELIVERED, dc_env.home). Read from the job, never this shell, so status
    counts the spool the running bot writes."""
    env = (_plist(plist_path(name)).get("EnvironmentVariables") or {})
    env = env if isinstance(env, dict) else {}
    given = dc_env._get(env, "UNDELIVERED")
    if given:
        return pathlib.Path(given).expanduser()
    return dc_env.home(env) / "undelivered"


def last_line(p: pathlib.Path, tail: int = 65536) -> str | None:
    """The last non-empty line of the file at P (its last TAIL bytes), or None."""
    try:
        with open(p, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - tail))
            text = fh.read().decode("utf-8", "replace")
    except OSError:
        return None
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1] if lines else None


def last_log(name: str | None = None) -> tuple[pathlib.Path, str | None, bool]:
    """-> (the log, its last line or None, whether it is launchd's log). The bot's
    own log first; when it has no line yet (a bot that refused at start writes
    only to stderr), launchd's log for the job, which holds that refusal."""
    bot_log, launchd_log = log_paths(name)
    line = last_line(bot_log)
    if line is not None:
        return bot_log, line, False
    line = last_line(launchd_log)
    if line is not None:
        return launchd_log, line, True
    return bot_log, None, False


def legacy_status(name: str | None = None) -> dict:
    """{label, plist, installed, loaded} of the legacy job; never raises."""
    p = legacy_plist_path(name)
    if _manager() is not None:          # 0.1.0 was launchd only: no legacy job on Linux
        return {"label": legacy_label(name), "plist": str(p), "installed": False, "loaded": False}
    return {"label": legacy_label(name), "plist": str(p), "installed": p.exists(),
            "loaded": _loaded(f"{domain()}/{legacy_label(name)}")}


def status(name: str | None = None) -> dict:
    """{label, installed, loaded, pid, last_exit, plist, legacy}; never raises.
    legacy is legacy_status(), or None when no legacy job is loaded and no
    legacy plist exists."""
    p = plist_path(name)
    out = {"label": label(name), "plist": str(p), "installed": p.exists(), "loaded": False,
           "pid": None, "last_exit": None, "legacy": None}
    sd = _manager()
    if sd is not None:
        return _unit_status(sd, out)
    old = legacy_status(name)
    if old["installed"] or old["loaded"]:
        out["legacy"] = old
    r = _launchctl("print", f"{domain()}/{label(name)}")
    if r.returncode == 0:
        out["loaded"] = True
        for line in r.stdout.splitlines():
            line = line.strip()
            if line.startswith("pid = "):
                out["pid"] = int(line.split("=", 1)[1])
            elif line.startswith("last exit code = "):
                out["last_exit"] = line.split("=", 1)[1].strip()
    return out


def _unit_status(sd: SystemdUser, out: dict) -> dict:
    """status on Linux: loaded, pid and last exit from `systemctl --user show`
    (sessionplatform's listed() and printed()). A user manager this shell
    cannot reach leaves them unknown: never raises."""
    lab = out["label"]
    try:
        if not _unit_loaded(sd, lab):
            return out
        out["loaded"] = True
        got = sd.printed(lab)
    except (_Unreachable, _ManagerFailed):
        return out
    if got is None:
        return out
    out["pid"] = got.pid
    if got.exit_code is not None:
        out["last_exit"] = str(got.exit_code)
    elif got.signal is not None:
        out["last_exit"] = f"signal {got.signal}" + (f" ({got.signal_name})" if got.signal_name else "")
    return out
