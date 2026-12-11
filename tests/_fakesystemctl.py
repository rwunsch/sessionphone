"""A fake `systemctl --user` that keeps state: units start, stop, and log argv.

Adapted from sessionplatform's tests/_fakesystemctl.py (that file is not
importable from here), with one change: the verbs CHANGE the fake's state,
as the real user manager's do, so an install, a status and an uninstall can
be followed through. `enable --now`/`start` make a unit active with a pid;
`disable --now`/`stop` make it inactive (disable also drops `enabled`).
Point SESSIONPLATFORM_SYSTEMCTL at `fake.program`; every call is logged
(`calls()`). `<verb>_rc` (`-` as `_`) scripts a verb's exit code, and
`nobus` makes every call fail as a shell with no user bus does.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

PID = 4343

SCRIPT = r"""#!{python}
import json, sys
from pathlib import Path
here = Path(__file__).resolve().parent
state = json.loads((here / "state.json").read_text())
args = sys.argv[1:]
with open(here / "calls.log", "a") as f:
    f.write(json.dumps(args) + "\n")
def save():
    (here / "state.json").write_text(json.dumps(state))
if state.get("nobus"):
    sys.stderr.write("Failed to connect to bus: No medium found\n")
    sys.exit(1)
assert args[0] == "--user", args
verb = args[1]
units = state.setdefault("units", {{}})
rc = state.get(verb.replace("-", "_") + "_rc", 0)
if verb == "list-units":
    for unit, props in units.items():
        if props.get("LoadState") == "loaded":
            print(f"{{unit}} loaded {{props.get('ActiveState')}} {{props.get('SubState')}} x")
    sys.exit(0)
if verb == "show":
    names = args[args.index("--") + 1:]
    blocks = []
    for unit in names:
        props = units.get(unit, {{"LoadState": "not-found", "ActiveState": "inactive",
                                 "SubState": "dead", "MainPID": "0"}})
        blocks.append("\n".join(f"{{k}}={{v}}" for k, v in {{"Id": unit, **props}}.items()))
    print("\n\n".join(blocks))
    sys.exit(0)
if verb == "daemon-reload":
    sys.exit(rc)
if verb in ("enable", "disable", "start", "stop", "restart"):
    unit = args[-1]
    if rc:
        sys.stderr.write(state.get(verb + "_words", f"Failed to {{verb}} {{unit}}: scripted") + "\n")
        sys.exit(rc)
    if verb in ("enable", "start", "restart"):
        props = units.setdefault(unit, {{"LoadState": "loaded", "ExecMainCode": "0",
                                         "ExecMainStatus": "0", "Restart": "always"}})
        props.update({{"LoadState": "loaded", "ActiveState": "active", "SubState": "running",
                      "MainPID": str(state.get("pid", {pid}))}})
        if verb == "enable":
            props["UnitFileState"] = "enabled"
    else:
        if unit not in units:
            sys.stderr.write(f"Failed to {{verb}} unit: Unit file {{unit}} does not exist.\n")
            sys.exit(1 if verb == "disable" else 5)
        units[unit].update({{"ActiveState": "inactive", "SubState": "dead", "MainPID": "0"}})
        if verb == "disable":
            units[unit]["UnitFileState"] = "disabled"
    save()
    sys.exit(0)
sys.stderr.write(f"fake systemctl: no answer for {{args}}\n")
sys.exit(64)
"""


class FakeSystemctl:
    def __init__(self, tmp: Path) -> None:
        self.dir = tmp / "fakesystemctl"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.program = self.dir / "systemctl"
        self.program.write_text(SCRIPT.format(python=sys.executable, pid=PID), encoding="utf-8")
        self.program.chmod(self.program.stat().st_mode | stat.S_IXUSR)
        self.state: dict = {"units": {}}
        self.save()

    def load(self) -> dict:
        self.state = json.loads((self.dir / "state.json").read_text(encoding="utf-8"))
        return self.state

    def save(self) -> None:
        (self.dir / "state.json").write_text(json.dumps(self.state), encoding="utf-8")

    def set(self, **kw) -> FakeSystemctl:
        self.load()
        self.state.update(kw)
        self.save()
        return self

    def unit(self, label: str, **props: str) -> FakeSystemctl:
        base = {"LoadState": "loaded", "ActiveState": "inactive", "SubState": "dead",
                "MainPID": "0", "ExecMainCode": "0", "ExecMainStatus": "0",
                "UnitFileState": "enabled", "Restart": "always"}
        self.load()
        self.state["units"][f"{label}.service"] = {**base, **props}
        self.save()
        return self

    def props(self, label: str) -> dict | None:
        return self.load()["units"].get(f"{label}.service")

    def calls(self) -> list[list[str]]:
        log = self.dir / "calls.log"
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []

    def verbs(self) -> list[str]:
        """Each call's verb, `--now` kept: ["disable --now", "daemon-reload", ...]."""
        return [" ".join(c[1:3]) if c[2:3] == ["--now"] else c[1] for c in self.calls()]
