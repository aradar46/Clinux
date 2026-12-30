"""The outside programs Clinux uses, and how to install the missing ones."""
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List

# command, page that uses it, what for, package name per package manager
_SAME = ("pacman", "apt", "dnf")


def _tool(command: str, page: str, why: str, package: str, **other: str) -> Dict[str, Any]:
    return {"command": command, "page": page, "why": why,
            "packages": {m: other.get(m, package) for m in _SAME}}


TOOLS: List[Dict[str, Any]] = [
    _tool("firejail", "AgentBlock", "Hides folders from apps", "firejail"),
    _tool("notify-send", "AgentBlock", "Tells you when a protected app could not start", "libnotify", apt="libnotify-bin"),
    _tool("stow", "Dotfiles", "Links your dotfiles into place", "stow"),
    _tool("git", "Dotfiles", "Commits, pushes and pulls", "git"),
    _tool("dconf", "Dotfiles", "Saves and loads GNOME settings (GNOME only)", "dconf", apt="dconf-cli"),
    _tool("sudo", "Cleaner", "Cleans system folders", "sudo"),
    _tool("pkexec", "Portable Apps", "Removes or moves apps in system folders", "polkit", apt="pkexec"),
    _tool("update-desktop-database", "Portable Apps", "Refreshes the app menu", "desktop-file-utils"),
    _tool("xdg-open", "Portable Apps", "Opens folders and the Clinux page", "xdg-utils"),
    _tool("ps", "Dashboard", "Lists the top programs", "procps-ng", apt="procps"),
    _tool("curl", "Settings", "Updates Clinux", "curl"),
]

_INSTALL = {"pacman": "sudo pacman -S --needed", "apt": "sudo apt install", "dnf": "sudo dnf install"}
_FAMILIES = {"arch": "pacman", "debian": "apt", "ubuntu": "apt", "fedora": "dnf", "rhel": "dnf"}


def package_manager(os_release: Path = Path("/etc/os-release")) -> str:
    """pacman, apt or dnf, or "" on a system Clinux does not know.

    Read from os-release, not PATH: Debian's "pacman" is a game.
    """
    try:
        text = os_release.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    names: List[str] = []
    for field in ("ID", "ID_LIKE"):
        match = re.search(rf"^{field}=(.*)$", text, re.MULTILINE)
        if match:
            names += match.group(1).strip().strip("\"'").lower().split()
    return next((_FAMILIES[n] for n in names if n in _FAMILIES), "")


def status() -> Dict[str, Any]:
    manager = package_manager()

    def command(packages: List[str]) -> str:
        return f"{_INSTALL[manager]} {' '.join(packages)}" if manager and packages else ""

    tools = []
    for tool in TOOLS:
        package = tool["packages"][manager or "pacman"]
        tools.append({"name": tool["command"], "page": tool["page"], "why": tool["why"], "package": package,
                      "installed": shutil.which(tool["command"]) is not None, "install": command([package])})
    missing = list(dict.fromkeys(t["package"] for t in tools if not t["installed"]))
    return {"tools": tools, "install_all": command(missing)}
