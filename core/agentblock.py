"""
AgentBlock: hide chosen folders from chosen apps and terminal commands, using Firejail.

A protected app gets a launcher that starts it through `runner.py`, which is a copy of
this file kept outside the Clinux folder. Launchers therefore keep working when Clinux
is moved or updated. For that reason this file must only use the standard library.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

_LOCK = threading.Lock()  # the web server handles requests in parallel
_WRAPPED_EXEC = re.compile(r'^Exec=python3 "([^"]+)" run ', re.MULTILINE)
_COMMAND_NAME = re.compile(r"[A-Za-z0-9][\w.+-]*")
_NEVER_WRAP = {"firejail", "python3", "env", "sh"}  # the wrapper itself needs these
_OWN_LAUNCHERS = {"agentblock.desktop", "clinux.desktop"}


class AgentBlock:
    def __init__(self, home: Optional[Path] = None):
        self.home = Path(home) if home else Path.home()
        self.conf = self.home / ".config" / "agentblock"
        self.data = self.home / ".local" / "share" / "agentblock"
        self.apps = self.home / ".local" / "share" / "applications"
        self.system_apps = [Path("/usr/share/applications"), Path("/usr/local/share/applications")]
        self.state_file = self.conf / "state.json"
        self.shims = self.data / "bin"
        self.runner = self.data / "runner.py"
        self.claude_settings = self.home / ".claude" / "settings.json"

    # ---- state -----------------------------------------------------------
    def load(self) -> Dict[str, Any]:
        # claude_rules lists the deny rules we added, so we never remove the user's own.
        state = {"folders": [], "apps": {}, "cmds": [], "claude": False, "claude_rules": []}
        if self.state_file.exists():
            state.update(json.loads(self.state_file.read_text(encoding="utf-8")))
        return state

    def save(self, state: Dict[str, Any]):
        self.conf.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, self.state_file)

    # ---- running a protected program ---------------------------------------
    def run(self, argv: List[str]):
        """Replace this process with argv, blocked folders hidden. Never starts it unprotected."""
        if not shutil.which("firejail"):
            self._fail("Firejail is not installed, so this protected app was not started.")
        try:
            folders = self.load()["folders"]
        except (OSError, ValueError) as e:
            self._fail(f"Cannot read {self.state_file}, so this protected app was not started: {e}")
        args = ["firejail", "--noprofile", "--quiet"]
        args += [f"--blacklist={f}" for f in folders if os.path.exists(f)]
        # A protected app must not be able to edit its own lock.
        for p in (self.conf, self.data, self.apps, self.home / ".bashrc", self.home / ".zshrc",
                  self.home / ".local" / "opt" / "clinux"):
            if p.exists():
                args.append(f"--read-only={p}")
        os.execvp("firejail", args + argv)

    @staticmethod
    def _fail(message: str):
        # Apps started from the menu have no terminal, so also show a desktop message.
        if shutil.which("notify-send"):
            subprocess.run(["notify-send", "AgentBlock", message], check=False)
        sys.exit(f"AgentBlock: {message}")

    def install_runner(self):
        """Launchers point at the runner, so it must exist before any launcher is written."""
        source = Path(__file__).resolve()
        if source == self.runner.resolve():
            return
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.runner.with_suffix(".tmp")
        shutil.copyfile(source, tmp)
        os.replace(tmp, self.runner)

    def refresh_runner(self):
        """After a Clinux update, bring an already installed runner up to date."""
        if self.runner.exists() and self.runner.read_bytes() != Path(__file__).read_bytes():
            self.install_runner()

    # ---- status ------------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        state = self.load()
        firejail = bool(shutil.which("firejail"))
        running = ""
        if firejail:
            try:
                running = subprocess.run(["firejail", "--list"], capture_output=True, text=True, timeout=5).stdout.strip()
            except (OSError, subprocess.SubprocessError):
                running = "Could not list running apps."
        launchers = self._launchers()
        return {
            "firejail": firejail,
            "folders": [{"path": f, "exists": os.path.isdir(f)} for f in state["folders"]],
            "apps": [{"id": a, "name": self._app_name(self.apps / a),
                      "icon": self._app_name(self.apps / a, "Icon"), "problem": self._app_problem(a)}
                     for a in state["apps"]],
            "cmds": state["cmds"],
            "available_apps": [{"id": i, "name": self._app_name(p)} for i, p in sorted(launchers.items())
                               if i not in state["apps"] and i not in _OWN_LAUNCHERS],
            "running": running,
            "claude": self._claude_status(state),
        }

    def _launchers(self) -> Dict[str, Path]:
        found = {}
        for d in self.system_apps + [self.apps]:  # the user's own launcher wins
            for f in d.glob("*.desktop"):
                found[f.name] = f
        return found

    @staticmethod
    def _app_name(launcher: Path, field: str = "Name") -> str:
        try:
            m = re.search(rf"^{field}=(.+)$", launcher.read_text(encoding="utf-8", errors="replace"), re.MULTILINE)
        except OSError:
            m = None
        return m.group(1).strip() if m else launcher.stem

    def _app_problem(self, name: str) -> str:
        try:
            m = _WRAPPED_EXEC.search((self.apps / name).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            m = None
        if not m:
            return "Not protected: its launcher was replaced. Remove it, then protect it again."
        if not Path(m.group(1)).exists():
            return "Will not open: a needed file is missing. Remove it, then protect it again."
        return ""

    # ---- changes -----------------------------------------------------------
    def act(self, action: str, value: str = "", old: str = "") -> Dict[str, Any]:
        """Run one change from the web page. Returns {success, message}."""
        handlers = {
            "add_folder": lambda s: self._add_folder(s, value),
            "change_folder": lambda s: self._add_folder(s, value, old),
            "remove_folder": lambda s: self._remove_folder(s, value),
            "test_folder": lambda s: self._test_folder(s, value),
            "add_app": lambda s: self._add_app(s, value),
            "remove_app": lambda s: self._remove_app(s, value),
            "add_cmd": lambda s: self._add_cmd(s, value),
            "remove_cmd": lambda s: self._remove_cmd(s, value),
            "set_claude": lambda s: self._set_claude(s, value),
        }
        if action not in handlers:
            return {"success": False, "message": "Unknown action."}
        value = value.strip()
        with _LOCK:
            state = self.load()
            try:
                message = handlers[action](state)
            except ValueError as e:
                return {"success": False, "message": str(e)}
            if state["claude"] and action in ("add_folder", "change_folder", "remove_folder"):
                try:
                    self._sync_claude(state)
                except (OSError, ValueError) as e:
                    message += f" Claude Code's deny list was not updated: {e}"
            if action != "test_folder":
                self.save(state)
        return {"success": True, "message": message}

    def _add_folder(self, state, value: str, old: str = "") -> str:
        path = Path(value).expanduser()
        if not value or not path.is_dir():
            raise ValueError("That folder does not exist.")
        path = path.resolve()
        needed = [self.home.resolve(), self.data.resolve(), self.conf.resolve()]
        if any(path == n or path in n.parents for n in needed):
            raise ValueError("That folder is too broad and would break your apps.")
        if old in state["folders"]:
            state["folders"].remove(old)
        if str(path) not in state["folders"]:
            state["folders"].append(str(path))
        return f"Blocked {path}. Restart protected apps to apply."

    def _remove_folder(self, state, value: str) -> str:
        if value not in state["folders"]:
            raise ValueError("That folder is not on the list.")
        state["folders"].remove(value)
        return f"Unblocked {value}. Restart protected apps to apply."

    # ---- Claude Code's own deny list -----------------------------------------
    def _claude_rules(self, folders: List[str]) -> List[str]:
        rules = []
        for folder in folders:
            try:
                path = "~/" + str(Path(folder).relative_to(self.home.resolve()))
            except ValueError:
                path = "/" + folder  # two slashes mean "from the root of the disk"
            # These characters have a meaning in rules. "?" stands for any single character.
            path = re.sub(r"[*?\[\]()\\]", "?", path)
            rules += [f"Edit({path}/**)", f"Read({path}/**)"]
        return rules

    def _read_claude(self) -> Dict[str, Any]:
        if not self.claude_settings.exists():
            return {}
        try:
            settings = json.loads(self.claude_settings.read_text(encoding="utf-8"))
        except ValueError:
            raise ValueError(f"{self.claude_settings} is not valid JSON.")
        permissions = settings.get("permissions", {}) if isinstance(settings, dict) else None
        if not isinstance(permissions, dict) or not isinstance(permissions.get("deny", []), list):
            raise ValueError(f"{self.claude_settings} has an unexpected layout.")
        return settings

    def _claude_status(self, state) -> Dict[str, Any]:
        status = {"available": self.claude_settings.parent.is_dir(), "on": state["claude"], "problem": ""}
        if state["claude"]:
            try:
                deny = self._read_claude().get("permissions", {}).get("deny", [])
                if any(rule not in deny for rule in self._claude_rules(state["folders"])):
                    status["problem"] = "Some folders are missing from the deny list. Turn this off and on again."
            except (OSError, ValueError) as e:
                status["problem"] = str(e)
        return status

    def _set_claude(self, state, value: str) -> str:
        if not self.claude_settings.parent.is_dir():
            raise ValueError("Claude Code was not found.")
        state["claude"] = value == "on"
        try:
            self._sync_claude(state)
        except OSError as e:
            raise ValueError(f"Could not change Claude Code's settings: {e}")
        if state["claude"]:
            return "Added to Claude Code's deny list."
        return "Removed from Claude Code's deny list."

    def _sync_claude(self, state):
        """Make the deny list match the hidden folders, touching only rules we added."""
        settings = self._read_claude()
        wanted = self._claude_rules(state["folders"]) if state["claude"] else []
        before = settings.get("permissions", {}).get("deny", [])
        deny = [r for r in before if r not in state["claude_rules"] or r in wanted]
        new = [r for r in wanted if r not in deny]
        state["claude_rules"] = [r for r in state["claude_rules"] if r in wanted and r in deny] + new
        if deny + new != before:
            settings.setdefault("permissions", {})["deny"] = deny + new
            self._write_claude(settings)

    def _write_claude(self, settings: Dict[str, Any]):
        target = self.claude_settings.resolve()  # keeps a link into a dotfiles folder intact
        indent: Any = 2
        if target.exists():
            m = re.match(r"\{\r?\n([ \t]+)", target.read_text(encoding="utf-8"))
            indent = m.group(1) if m else 2
            self.conf.mkdir(parents=True, exist_ok=True)
            backup = self.conf / "claude-settings.json.bak"
            shutil.copyfile(target, backup)
            backup.chmod(0o600)  # settings can hold tokens
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=".settings-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(json.dumps(settings, indent=indent, ensure_ascii=False) + "\n")
            if target.exists():
                shutil.copymode(target, tmp)
            os.replace(tmp, target)
        except OSError:
            os.unlink(tmp)
            raise

    def _test_folder(self, state, value: str) -> str:
        if value not in state["folders"]:
            raise ValueError("That folder is not on the list.")
        self._need_firejail()
        try:
            r = subprocess.run(["firejail", "--noprofile", "--quiet", f"--blacklist={value}", "ls", "-A", value],
                               capture_output=True, text=True, errors="replace", timeout=20,
                               env={**os.environ, "LC_ALL": "C"})
        except subprocess.TimeoutExpired:
            raise ValueError("The test took too long.")
        if r.returncode and "permission denied" in r.stderr.lower():
            return f"OK: {value} is hidden from protected apps."
        raise ValueError(f"NOT BLOCKED, or the test failed, for {value}. {r.stderr[:200]}")

    @staticmethod
    def _need_firejail():
        if not shutil.which("firejail"):
            raise ValueError("Firejail is not installed. Install it with your package manager first.")

    def _add_app(self, state, name: str) -> str:
        source = self._launchers().get(name)
        if not source or name in _OWN_LAUNCHERS:
            raise ValueError("App not found.")
        if name in state["apps"]:
            raise ValueError("Already protected.")
        self._need_firejail()
        text = source.read_text(encoding="utf-8", errors="replace")
        if "flatpak run" in text or "/snap/" in text:
            raise ValueError("Snap and Flatpak apps are not supported.")
        if _WRAPPED_EXEC.search(text):
            raise ValueError("This launcher is already wrapped by AgentBlock.")

        out = []
        for line in text.splitlines():
            if line.startswith("DBusActivatable="):
                continue  # would start the app without its Exec line
            if line.startswith("Exec="):
                parts = line[5:].strip().split(" ")
                if parts[0].endswith("firejail"):  # drop an older manual firejail prefix
                    parts = parts[1:]
                    while parts and parts[0].startswith("--"):
                        parts = parts[1:]
                line = f'Exec=python3 "{self.runner}" run ' + " ".join(parts)
            out.append(line)

        self.install_runner()
        target = self.apps / name
        backup = None
        if target.exists():
            backup = str(self.data / (name + ".bak"))
            shutil.copy(target, backup)
        self.apps.mkdir(parents=True, exist_ok=True)
        target.write_text("\n".join(out) + "\n", encoding="utf-8")
        state["apps"][name] = backup
        return f"Protected {self._app_name(target)}. Quit it fully, then open it from the app menu."

    def _remove_app(self, state, name: str) -> str:
        if name not in state["apps"]:
            raise ValueError("That app is not on the list.")
        backup = state["apps"].pop(name)
        target = self.apps / name
        # Only touch the launcher if it is still ours; something else may have replaced it.
        ours = not target.exists() or _WRAPPED_EXEC.search(target.read_text(encoding="utf-8", errors="replace"))
        if ours and backup and Path(backup).exists():
            shutil.move(backup, str(target))
        elif ours and target.exists():
            target.unlink()
        return f"Removed protection from {name}."

    def _add_cmd(self, state, name: str) -> str:
        if not _COMMAND_NAME.fullmatch(name) or name in _NEVER_WRAP:
            raise ValueError("Type just the command name, like opencode.")
        self._need_firejail()
        search = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p and Path(p) != self.shims]
        search.append(str(self.home / ".local" / "bin"))  # often missing when started from the menu
        target = shutil.which(name, path=os.pathsep.join(search))
        if not target:
            raise ValueError(f"Command '{name}' was not found. If it works in your terminal, start Clinux from there.")
        self.install_runner()
        self.shims.mkdir(parents=True, exist_ok=True)
        shim = self.shims / name
        shim.write_text(f'#!/bin/sh\nexec python3 {shlex.quote(str(self.runner))} run {shlex.quote(target)} "$@"\n')
        shim.chmod(0o755)
        line = f'export PATH="{self.shims}:$PATH"'
        for rc in (self.home / ".bashrc", self.home / ".zshrc"):
            if rc.exists() and line not in rc.read_text(encoding="utf-8", errors="replace"):
                with rc.open("a", encoding="utf-8") as f:
                    f.write(f"\n{line}\n")
        if name not in state["cmds"]:
            state["cmds"].append(name)
        return f"Protected '{name}'. Open a new terminal to use it."

    def _remove_cmd(self, state, name: str) -> str:
        if name not in state["cmds"]:
            raise ValueError("That command is not on the list.")
        state["cmds"].remove(name)
        shim = self.shims / name
        if shim.exists():
            shim.unlink()
        return f"Removed protection from {name}."


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "run":
        AgentBlock().run(sys.argv[2:])
    sys.exit("Usage: runner.py run COMMAND [ARGS...]")
