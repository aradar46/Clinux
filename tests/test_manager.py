import os
import sys
import json
import time
import shutil
import tempfile
import unittest
from unittest import mock
import urllib.request
import urllib.error
from pathlib import Path

PROJECT_ROOT = Path(__file__).parent.parent.resolve()
sys.path.insert(0, str(PROJECT_ROOT))

from core.db import Database
from core.installer import Installer, ArchiveError
from core.scanner import SystemScanner
from core.server import create_server


class TestTarGzManager(unittest.TestCase):
    def setUp(self):
        self.temp_dir = Path(tempfile.mkdtemp(prefix="targz_test_"))
        self.db_path = self.temp_dir / "test_apps.db"
        self.db = Database(self.db_path)
        self.installer = Installer(self.db)

        self.sample_app_dir = self.temp_dir / "sample-app-1.0.0"
        self.sample_app_dir.mkdir()
        (self.sample_app_dir / "bin").mkdir()

        exec_file = self.sample_app_dir / "bin" / "sampleapp"
        with open(exec_file, "w") as f:
            f.write("#!/bin/sh\necho 'Running sampleapp v1.0.0'\n")
        exec_file.chmod(0o755)

        icon_file = self.sample_app_dir / "icon.png"
        with open(icon_file, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82")

        self.tar_gz_path = self.temp_dir / "sample-app-1.0.0-linux-x64.tar.gz"
        shutil.make_archive(
            str(self.temp_dir / "sample-app-1.0.0-linux-x64"),
            "gztar",
            root_dir=str(self.temp_dir),
            base_dir="sample-app-1.0.0"
        )

        self.sample_app_v2 = self.temp_dir / "sample-app-2.0.0"
        self.sample_app_v2.mkdir()
        (self.sample_app_v2 / "bin").mkdir()
        v2_exec = self.sample_app_v2 / "bin" / "sampleapp"
        with open(v2_exec, "w") as f:
            f.write("#!/bin/sh\necho 'Running sampleapp v2.0.0'\n")
        v2_exec.chmod(0o755)

        self.tar_gz_v2_path = self.temp_dir / "sample-app-2.0.0-linux-x64.tar.gz"
        shutil.make_archive(
            str(self.temp_dir / "sample-app-2.0.0-linux-x64"),
            "gztar",
            root_dir=str(self.temp_dir),
            base_dir="sample-app-2.0.0"
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_database_crud_and_stats(self):
        self.assertEqual(len(self.db.list_apps()), 0)

        app_id = self.db.add_app({
            "name": "test-app",
            "display_name": "Test Application",
            "version": "1.0.0",
            "category": "Development",
            "install_path": str(self.temp_dir / "installed" / "test-app"),
            "executable_path": str(self.temp_dir / "installed" / "test-app" / "bin" / "testapp"),
            "size_bytes": 1024 * 1024 * 10,
        })
        self.assertTrue(app_id > 0)

        app = self.db.get_app(app_id)
        self.assertEqual(app["name"], "test-app")
        self.assertEqual(app["display_name"], "Test Application")
        self.assertEqual(app["version"], "1.0.0")

        updated = self.db.update_app(app_id, {"version": "1.1.0", "display_name": "Test App Updated"})
        self.assertTrue(updated)
        app = self.db.get_app(app_id)
        self.assertEqual(app["version"], "1.1.0")
        self.assertEqual(app["display_name"], "Test App Updated")

        stats = self.db.get_stats()
        self.assertEqual(stats["total_apps"], 1)
        self.assertIn("Development", stats["categories"])

        deleted = self.db.delete_app(app_id)
        self.assertTrue(deleted)
        self.assertEqual(len(self.db.list_apps()), 0)

    def test_ignored_discoveries_methods(self):
        self.assertEqual(self.db.get_ignored_keys_set(), set())
        self.assertEqual(len(self.db.list_ignored_discoveries()), 0)

        self.db.ignore_discovery("/opt/ignored_app1", "Ignored App 1")
        self.db.ignore_discovery("/opt/ignored_app2", "Ignored App 2")

        keys_set = self.db.get_ignored_keys_set()
        self.assertEqual(keys_set, {"/opt/ignored_app1", "/opt/ignored_app2"})

        list_ignored = self.db.list_ignored_discoveries()
        self.assertEqual(len(list_ignored), 2)

        self.db.unignore_discovery("/opt/ignored_app1")
        self.assertEqual(self.db.get_ignored_keys_set(), {"/opt/ignored_app2"})

    def test_inspect_archive(self):
        info = self.installer.inspect_archive(str(self.tar_gz_path))
        self.assertEqual(info["guessed_name"], "sample-app")
        self.assertEqual(info["guessed_version"], "1.0.0")
        self.assertTrue(info["has_wrapper_folder"])
        self.assertEqual(info["wrapper_folder"], "sample-app-1.0.0")
        self.assertTrue(len(info["executables"]) >= 1)
        self.assertEqual(info["executables"][0]["path"], "bin/sampleapp")
        self.assertTrue(len(info["icons"]) >= 1)

    def test_install_update_and_uninstall_lifecycle(self):
        dest_path = self.temp_dir / "opt" / "sample-app"

        app = self.installer.install_app(
            archive_path=str(self.tar_gz_path),
            name="sample-app",
            display_name="Sample App",
            version="1.0.0",
            category="Utility",
            install_path=str(dest_path),
            create_desktop=True,
            create_bin_symlink=True,
            flatten_wrapper=True
        )

        self.assertTrue(dest_path.exists())
        self.assertTrue((dest_path / "bin" / "sampleapp").exists())
        self.assertTrue(Path(app["executable_path"]).exists())
        self.assertTrue(Path(app["desktop_entry_path"]).exists())
        self.assertTrue(Path(app["symlink_path"]).exists())

        updated_app = self.installer.update_app(
            app_id=app["id"],
            archive_path=str(self.tar_gz_v2_path),
            new_version="2.0.0",
            flatten_wrapper=True
        )
        self.assertEqual(updated_app["version"], "2.0.0")
        self.assertTrue(dest_path.exists())
        self.assertTrue((dest_path / "bin" / "sampleapp").exists())

        with open(dest_path / "bin" / "sampleapp", "r") as f:
            content = f.read()
        self.assertIn("v2.0.0", content)

        uninst_res = self.installer.uninstall_app(
            app_id=app["id"],
            delete_files=True,
            delete_desktop=True,
            delete_symlink=True
        )
        self.assertTrue(uninst_res["success"])
        self.assertFalse(dest_path.exists())
        self.assertFalse(Path(app["desktop_entry_path"]).exists())
        self.assertFalse(Path(app["symlink_path"]).exists())
        self.assertIsNone(self.db.get_app(app["id"]))

    def test_uninstall_app_errors(self):
        # Test uninstalling non-existent app_id
        with self.assertRaises(ArchiveError) as ctx:
            self.installer.uninstall_app(99999)
        self.assertIn("not found", str(ctx.exception))

        # Test failure during file deletion during uninstall
        dest_path = self.temp_dir / "opt" / "sample-app-err"
        app = self.installer.install_app(
            archive_path=str(self.tar_gz_path),
            name="sample-app-err",
            display_name="Sample App Error Test",
            version="1.0.0",
            category="Utility",
            install_path=str(dest_path),
            create_desktop=False,
            create_bin_symlink=False
        )

        with mock.patch("shutil.rmtree", side_effect=PermissionError("Permission denied")):
            with self.assertRaises(ArchiveError) as ctx:
                self.installer.uninstall_app(app["id"], delete_files=True)
            self.assertIn("Failed to delete install directory", str(ctx.exception))

        # Verify DB record still exists after deletion failure
        retained_app = self.db.get_app(app["id"])
        self.assertIsNotNone(retained_app)
        self.assertEqual(retained_app["name"], "sample-app-err")

    def test_register_existing_app(self):
        app = self.installer.register_existing_app(
            name="existing-app",
            display_name="Existing App",
            install_path=str(self.sample_app_dir),
            executable_path=str(self.sample_app_dir / "bin" / "sampleapp"),
            version="1.0.0",
            category="Development",
            create_desktop=True,
            create_bin_symlink=True
        )

        self.assertEqual(app["source_type"], "registered")
        self.assertTrue(Path(app["desktop_entry_path"]).exists())
        self.assertTrue(Path(app["symlink_path"]).exists())

        self.installer.uninstall_app(
            app_id=app["id"],
            delete_files=False,
            delete_desktop=True,
            delete_symlink=True
        )
        self.assertTrue(self.sample_app_dir.exists())
    def test_scanner_auto_resolve_and_discovery(self):
        from core.scanner import SystemScanner
        scanner = SystemScanner(self.db, self.installer)

        resolved = scanner.auto_resolve_directory(str(self.sample_app_dir))
        self.assertEqual(resolved["name"], "sample-app")
        self.assertEqual(resolved["version"], "1.0.0")
        self.assertTrue(resolved["executable_path"].endswith("sampleapp"))
        self.assertTrue(resolved["icon_path"].endswith("icon.png"))

        self.db.ignore_discovery(str(self.sample_app_dir))
        discovered = scanner.discover_unmanaged_apps()
        self.assertTrue(isinstance(discovered, list))
        sample_items = [item for item in discovered if item.get("install_path") == str(self.sample_app_dir)]
        if sample_items:
            self.assertTrue(sample_items[0]["ignored"])


class TestSystemIcons(unittest.TestCase):
    def test_names_with_dots_and_capitals_are_found(self):
        with tempfile.TemporaryDirectory() as home, \
                mock.patch("core.scanner.Path.home", return_value=Path(home)), \
                mock.patch.dict("core.scanner.SystemScanner._icon_cache", clear=True):
            icons = Path(home) / ".local/share/icons/hicolor/128x128/apps"
            icons.mkdir(parents=True)
            for name in ("zz.test.dotted", "zz.test.Capital", "zztestplain"):
                (icons / f"{name}.png").write_bytes(b"x")
                self.assertEqual(SystemScanner.find_system_icon(name), str((icons / f"{name}.png").resolve()))
            self.assertIsNotNone(SystemScanner.find_system_icon("zztestplain.png"))
            self.assertIsNotNone(SystemScanner.find_system_icon("ZZTestPlain"))


class TestHttpServerApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = Path(tempfile.mkdtemp(prefix="targz_server_test_"))
        cls.db_path = cls.temp_dir / "api_test.db"
        cls.db = Database(cls.db_path)
        cls.installer = Installer(cls.db)

        cls.port = 8499
        cls.server = create_server(host="127.0.0.1", port=cls.port, installer=cls.installer)

        import threading
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        time.sleep(0.1)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_get_index_html(self):
        url = f"http://127.0.0.1:{self.port}/"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            content = resp.read().decode('utf-8')
            self.assertIn("Clinux", content)
            self.assertIn("Install from archive", content)

    def test_get_stats_and_system_info(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/stats") as resp:
            data = json.loads(resp.read().decode('utf-8'))
            self.assertIn("stats", data)
            self.assertEqual(data["stats"]["total_apps"], 0)

        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/system-info") as resp:
            data = json.loads(resp.read().decode('utf-8'))
            self.assertIn("home", data)
            self.assertIn("opt_dir", data)

    def test_get_discovered_api(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/discovered") as resp:
            data = json.loads(resp.read().decode('utf-8'))
            self.assertIn("discovered", data)
            self.assertTrue(isinstance(data["discovered"], list))

    def test_filesystem_browse_api(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/browse?path={str(Path.home())}") as resp:
            data = json.loads(resp.read().decode('utf-8'))
            self.assertIn("current_path", data)
            self.assertIn("quick_links", data)
            self.assertIn("items", data)

    def test_cross_origin_blocked(self):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/stats",
            headers={"Origin": "http://evil.com"}
        )
        try:
            with urllib.request.urlopen(req) as resp:
                self.fail("Expected 403 Forbidden for cross-origin request")
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 403)

    @mock.patch("core.server.subprocess.run")
    def test_self_update_api(self, mock_run):
        mock_proc = mock.MagicMock()
        mock_proc.returncode = 0
        mock_proc.stdout = "Updating existing install...\nDone."
        mock_proc.stderr = ""
        mock_run.return_value = mock_proc

        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/self-update",
            data=json.dumps({}).encode('utf-8'),
            headers={"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            data = json.loads(resp.read().decode('utf-8'))
            self.assertTrue(data.get("success"))
            self.assertIn("Updating existing install", data.get("output", ""))

        # Verify subprocess.run was called safely without shell=True
        self.assertTrue(mock_run.called)
        # Check that none of the calls used shell=True
        for call in mock_run.call_args_list:
            kwargs = call.kwargs
            self.assertFalse(kwargs.get("shell", False), "subprocess.run must not use shell=True")
            cmd_arg = call.args[0] if call.args else kwargs.get("args")
            self.assertIsInstance(cmd_arg, list, "Command must be passed as a list of arguments")
            self.assertIn(cmd_arg[0], ("git", "bash"), "First command element should be executable binary")


    def test_watchdog_disconnect_grace_and_cancel(self):
        from core.server import ThreadedHTTPServer
        srv = ThreadedHTTPServer(("127.0.0.1", 0), lambda *args: None, auto_shutdown=False, shutdown_timeout=1.0, disconnect_grace=0.4)
        try:
            # Simulate client connecting
            srv.record_heartbeat("client-1")
            self.assertTrue(srv.first_request_received)
            self.assertIn("client-1", srv.active_clients)
            self.assertIsNone(srv.disconnect_timestamp)

            # Simulate client disconnecting (tab close beacon)
            srv.record_disconnect("client-1")
            self.assertNotIn("client-1", srv.active_clients)
            self.assertIsNotNone(srv.disconnect_timestamp)

            # Simulate page reload or reconnect cancelling the disconnect
            srv.record_heartbeat("client-2")
            self.assertIsNone(srv.disconnect_timestamp)
            self.assertIn("client-2", srv.active_clients)
        finally:
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
