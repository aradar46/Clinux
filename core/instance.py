"""Tells running copies of Clinux apart, so a new version can take over from an old one."""
import hashlib
import json
import os
import signal
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent.parent
INSTALL_DIR = Path.home() / ".local" / "opt" / "clinux"


def build_id(root: Path = ROOT) -> str:
    """A fingerprint of the program's own files."""
    digest = hashlib.sha256()
    files = [root / "app.py", *sorted((root / "core").glob("*.py")), *sorted((root / "core" / "static").glob("*"))]
    for path in files:
        if path.is_file():
            digest.update(path.name.encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:16]


def running_info(host: str, port: int) -> Optional[Dict[str, Any]]:
    """What the Clinux on this port says about itself, or None if there is none."""
    try:
        request = urllib.request.Request(f"http://{host}:{port}/api/system-info", headers={"User-Agent": "ClinuxLauncher"})
        with urllib.request.urlopen(request, timeout=1) as response:
            info = json.loads(response.read())
        return info if isinstance(info, dict) and "opt_dir" in info else None
    except (OSError, ValueError):
        return None


def listener_pid(port: int) -> Optional[int]:
    """The process of ours that runs an app.py and listens on this port."""
    sockets = set()
    try:
        for line in Path("/proc/net/tcp").read_text().splitlines()[1:]:
            fields = line.split()
            if fields[3] == "0A" and int(fields[1].split(":")[1], 16) == port:
                sockets.add(f"socket:[{fields[9]}]")
    except (OSError, IndexError, ValueError):
        return None
    for process in Path("/proc").iterdir():
        if not process.name.isdigit() or int(process.name) == os.getpid():
            continue
        try:
            args = (process / "cmdline").read_bytes().split(b"\0")
            if not any(os.path.basename(a) == b"app.py" for a in args):
                continue
            if any(os.readlink(fd) in sockets for fd in (process / "fd").iterdir()):
                return int(process.name)
        except OSError:
            continue  # it ended meanwhile, or it is not ours
    return None


def _started_by(pid: int) -> bool:
    current = os.getpid()
    while current > 1:
        if current == pid:
            return True
        try:
            current = int(Path(f"/proc/{current}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            return False
    return False


def stop_running(host: str, port: int) -> bool:
    """Stop the Clinux on this port. True once the port is free."""
    pid = listener_pid(port)
    if pid is None:
        return False
    if _started_by(pid):
        # The old version's update started us and reads our output. It is about to be gone.
        null = os.open(os.devnull, os.O_RDWR)
        os.dup2(null, 1)
        os.dup2(null, 2)
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    for _ in range(50):
        if listener_pid(port) is None:
            return True
        time.sleep(0.1)
    return False
