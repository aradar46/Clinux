import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from core.agentblock import AgentBlock
from core.db import Database
from core.installer import Installer
from core.server import create_server

LAUNCHER = "[Desktop Entry]\nName=Demo\nExec=/usr/bin/demo %F\nDBusActivatable=true\n" \
           "[Desktop Action new]\nExec=/usr/bin/demo --new\n"


class AgentBlockCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="clinux_agentblock_")).resolve()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.secret = self.home / "secret"
        self.secret.mkdir()
        (self.secret / "note.txt").write_text("private")
        self.block = AgentBlock(self.home)
        self.block.system_apps = [self.home / "system_apps"]
        self.block.system_apps[0].mkdir()
        (self.block.system_apps[0] / "demo.desktop").write_text(LAUNCHER)
        self.launcher = self.block.apps / "demo.desktop"


class TestAgentBlock(AgentBlockCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(AgentBlock, "_need_firejail")  # these tests start nothing
        patcher.start()
        self.addCleanup(patcher.stop)

    def ok(self, *args):
        result = self.block.act(*args)
        self.assertTrue(result["success"], result["message"])

    def fails(self, *args):
        self.assertFalse(self.block.act(*args)["success"])

    def test_protecting_an_app_installs_the_runner_first(self):
        self.ok("add_app", "demo.desktop")
        self.assertTrue(self.block.runner.exists())
        text = self.launcher.read_text()
        self.assertIn(f'Exec=python3 "{self.block.runner}" run /usr/bin/demo %F\n', text)
        self.assertIn(f'Exec=python3 "{self.block.runner}" run /usr/bin/demo --new\n', text)
        self.assertNotIn("DBusActivatable", text)
        self.fails("add_app", "demo.desktop")

    def test_removing_an_app_restores_the_users_own_launcher(self):
        self.block.apps.mkdir(parents=True)
        self.launcher.write_text(LAUNCHER + "# mine\n")
        self.ok("add_app", "demo.desktop")
        self.ok("remove_app", "demo.desktop")
        self.assertEqual(self.launcher.read_text(), LAUNCHER + "# mine\n")

    def test_removing_an_app_keeps_a_launcher_someone_else_replaced(self):
        self.ok("add_app", "demo.desktop")
        self.launcher.write_text(LAUNCHER)
        self.assertIn("Not protected", self.block.status()["apps"][0]["problem"])
        self.ok("remove_app", "demo.desktop")
        self.assertEqual(self.launcher.read_text(), LAUNCHER)

    def test_status_reports_a_missing_runner(self):
        self.ok("add_app", "demo.desktop")
        self.assertEqual(self.block.status()["apps"][0]["problem"], "")
        self.block.runner.unlink()
        self.assertIn("Will not open", self.block.status()["apps"][0]["problem"])

    def test_folders(self):
        self.ok("add_folder", str(self.secret))
        other = self.home / "other"
        other.mkdir()
        self.ok("change_folder", str(other), str(self.secret))
        self.assertEqual(self.block.load()["folders"], [str(other)])
        for bad in ("", "/", str(self.home), str(self.home.parent), str(self.home / "missing"),
                    str(self.home / ".config")):
            self.fails("add_folder", bad)
        self.assertEqual(self.block.load()["folders"], [str(other)])

    def test_commands(self):
        rc = self.home / ".bashrc"
        rc.write_text("# mine\n")
        self.ok("add_cmd", "ls")
        self.ok("add_cmd", "cat")
        self.assertEqual(rc.read_text().count("export PATH="), 1)
        self.assertTrue(os.access(self.block.shims / "ls", os.X_OK))
        self.ok("remove_cmd", "ls")
        self.assertFalse((self.block.shims / "ls").exists())
        for bad in ("../ls", "/bin/ls", "-x", "", "firejail", "no-such-command-xyz"):
            self.fails("add_cmd", bad)

    def claude(self, text=None):
        path = self.home / ".claude" / "settings.json"
        if text is not None:
            path.parent.mkdir(exist_ok=True)
            path.write_text(text)
        return path

    def test_claude_deny_list_follows_the_folders(self):
        original = json.dumps({"model": "é", "permissions": {"allow": ["Bash(ls)"], "deny": ["Read(~/mine/**)"]}},
                              indent=4, ensure_ascii=False) + "\n"
        path = self.claude(original)
        self.ok("add_folder", str(self.secret))
        self.assertEqual(path.read_text(), original)  # off until asked for
        self.ok("set_claude", "on")
        deny = lambda: json.loads(path.read_text())["permissions"]["deny"]
        self.assertEqual(deny(), ["Read(~/mine/**)", "Edit(~/secret/**)", "Read(~/secret/**)"])
        odd = self.home / "Photos (2024) [x]"
        odd.mkdir()
        self.ok("change_folder", str(odd), str(self.secret))
        self.assertEqual(deny(), ["Read(~/mine/**)", "Edit(~/Photos ?2024? ?x?/**)", "Read(~/Photos ?2024? ?x?/**)"])
        self.ok("remove_folder", str(odd))
        self.assertEqual(path.read_text(), original)
        self.ok("add_folder", "/usr/share")
        self.assertIn("Read(//usr/share/**)", deny())
        self.ok("set_claude", "off")
        self.assertEqual(path.read_text(), original)

    def test_claude_keeps_rules_the_user_already_had(self):
        path = self.claude('{"permissions": {"deny": ["Read(~/secret/**)"]}}')
        self.ok("add_folder", str(self.secret))
        self.ok("set_claude", "on")
        self.ok("set_claude", "off")
        self.assertEqual(json.loads(path.read_text())["permissions"]["deny"], ["Read(~/secret/**)"])

    def test_claude_settings_link_and_mode_are_kept(self):
        real = self.home / "dotfiles.json"
        real.write_text("{}")
        real.chmod(0o640)
        self.claude().parent.mkdir()
        self.claude().symlink_to(real)
        self.ok("add_folder", str(self.secret))
        self.ok("set_claude", "on")
        self.assertTrue(self.claude().is_symlink())
        self.assertEqual(real.stat().st_mode & 0o777, 0o640)
        self.assertIn("Read(~/secret/**)", real.read_text())

    def test_broken_claude_settings_are_left_alone(self):
        self.fails("set_claude", "on")  # Claude Code is not there at all
        path = self.claude("{}")
        self.ok("set_claude", "on")
        path.write_text("{ broken")
        result = self.block.act("add_folder", str(self.secret))
        self.assertIn("was not updated", result["message"])
        self.assertEqual(self.block.load()["folders"], [str(self.secret)])  # still hidden from apps
        self.assertIn("not valid JSON", self.block.status()["claude"]["problem"])
        self.fails("set_claude", "off")
        self.assertEqual(path.read_text(), "{ broken")

    def test_unknown_action(self):
        self.fails("nope")


class TestWithoutFirejail(AgentBlockCase):
    def test_nothing_is_wrapped(self):
        with mock.patch("core.agentblock.shutil.which", return_value=None):
            result = self.block.act("add_app", "demo.desktop")
        self.assertIn("Firejail is not installed", result["message"])
        self.assertFalse(self.launcher.exists())


@unittest.skipUnless(shutil.which("firejail"), "firejail is not installed")
class TestRealBlocking(AgentBlockCase):
    def run_protected(self, *argv):
        return subprocess.run([sys.executable, str(self.block.runner), "run", *argv], capture_output=True, text=True,
                              timeout=30, env={**os.environ, "HOME": str(self.home), "LC_ALL": "C"})

    def test_folder_is_hidden_and_settings_are_read_only(self):
        self.block.install_runner()
        self.assertIn("note.txt", self.run_protected("ls", str(self.secret)).stdout)
        self.assertTrue(self.block.act("add_folder", str(self.secret))["success"])
        result = self.run_protected("ls", str(self.secret))
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("note.txt", result.stdout)
        self.assertNotEqual(self.run_protected("touch", str(self.block.state_file)).returncode, 0)
        self.assertTrue(self.block.act("test_folder", str(self.secret))["success"])


class TestAgentBlockApi(AgentBlockCase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.home)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.server = create_server(port=0, installer=Installer(Database(self.home / "test.db")))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/agentblock/"

    def post(self, **body):
        req = urllib.request.Request(self.url + "action", data=json.dumps(body).encode())
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())

    def test_changes_need_the_key(self):
        change = {"action": "add_folder", "value": str(self.secret)}
        for wrong in ({}, {"key": "wrong"}, {"key": "é"}):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.post(**change, **wrong)
            self.assertEqual(caught.exception.code, 403)
            caught.exception.close()
        self.assertEqual(self.block.load()["folders"], [])

        self.assertTrue(self.post(**change, key=self.server.agentblock_key)["success"])
        with urllib.request.urlopen(self.url + "status", timeout=10) as resp:
            body = resp.read().decode()
        self.assertEqual(json.loads(body)["folders"], [{"path": str(self.secret), "exists": True}])
        self.assertNotIn(self.server.agentblock_key, body)


if __name__ == "__main__":
    unittest.main()
