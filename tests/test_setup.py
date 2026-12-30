import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(PROJECT_ROOT))

from core import instance, system_tools


class TestSystemTools(unittest.TestCase):
    def manager(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "os-release"
            path.write_text(text)
            return system_tools.package_manager(path)

    def test_package_manager_comes_from_os_release(self):
        self.assertEqual(self.manager('NAME="EndeavourOS"\nID="endeavouros"\nID_LIKE="arch"\n'), "pacman")
        self.assertEqual(self.manager("ID=debian\n"), "apt")
        self.assertEqual(self.manager('ID=linuxmint\nID_LIKE="ubuntu debian"\n'), "apt")
        self.assertEqual(self.manager("ID=fedora\n"), "dnf")
        self.assertEqual(self.manager("ID=nixos\n"), "")
        self.assertEqual(system_tools.package_manager(Path("/does/not/exist")), "")

    def status(self, manager, missing):
        with mock.patch.object(system_tools, "package_manager", return_value=manager), \
                mock.patch.object(system_tools.shutil, "which", side_effect=lambda c: None if c in missing else "/usr/bin/" + c):
            return system_tools.status()

    def test_missing_tools_get_the_right_command(self):
        result = self.status("apt", {"stow", "dconf"})
        self.assertEqual(result["install_all"], "sudo apt install stow dconf-cli")
        stow = next(t for t in result["tools"] if t["name"] == "stow")
        self.assertFalse(stow["installed"])
        self.assertEqual(stow["install"], "sudo apt install stow")
        self.assertEqual(self.status("pacman", {"stow", "firejail"})["install_all"], "sudo pacman -S --needed firejail stow")

    def test_nothing_missing_or_unknown_system(self):
        self.assertEqual(self.status("dnf", set())["install_all"], "")
        self.assertEqual(self.status("", {"stow"})["install_all"], "")


class TestInstance(unittest.TestCase):
    def test_build_id_follows_the_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "core" / "static").mkdir(parents=True)
            (root / "app.py").write_text("one")
            first = instance.build_id(root)
            self.assertEqual(first, instance.build_id(root))
            (root / "core" / "static" / "app.js").write_text("two")
            self.assertNotEqual(first, instance.build_id(root))

    def listen(self, folder, name):
        script = Path(folder) / name
        script.write_text("import socket, time\ns = socket.create_server(('127.0.0.1', 0))\n"
                          "print(s.getsockname()[1], flush=True)\ntime.sleep(30)\n")
        child = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (child.kill(), child.wait(), child.stdout.close()))
        return child, int(child.stdout.readline())

    def test_stops_only_an_app_py_on_that_port(self):
        with tempfile.TemporaryDirectory() as folder:
            other, other_port = self.listen(folder, "other.py")
            self.assertIsNone(instance.listener_pid(other_port))
            self.assertFalse(instance.stop_running("127.0.0.1", other_port))
            self.assertIsNone(other.poll())
            clinux, port = self.listen(folder, "app.py")
            self.assertEqual(instance.listener_pid(port), clinux.pid)
            self.assertTrue(instance.stop_running("127.0.0.1", port))
            self.assertIsNotNone(clinux.wait(timeout=5))

    def test_app_starts_and_quits(self):
        with tempfile.TemporaryDirectory() as home:
            with socket.create_server(("127.0.0.1", 0)) as probe:
                port = probe.getsockname()[1]
            app = subprocess.Popen(
                [sys.executable, str(PROJECT_ROOT / "app.py"), "--no-browser", "--port", str(port)],
                env={**os.environ, "HOME": home}, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            self.addCleanup(lambda: (app.kill(), app.wait(), app.stderr.close()))
            info = None
            for _ in range(100):
                info = instance.running_info("127.0.0.1", port)
                if info or app.poll() is not None:
                    break
                time.sleep(0.05)
            self.assertIsNotNone(info, app.stderr.read() if app.poll() is not None else "no answer")
            self.assertEqual(info["build"], instance.build_id())
            request = urllib.request.Request(f"http://127.0.0.1:{port}/api/shutdown", data=b'{"quit": true}',
                                             headers={"Content-Type": "application/json"})
            urllib.request.urlopen(request, timeout=5).close()
            self.assertEqual(app.wait(timeout=5), 0)


if __name__ == "__main__":
    unittest.main()
