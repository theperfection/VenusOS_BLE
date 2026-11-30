import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.name == "posix" and shutil.which("sh"), "requires a POSIX shell")
class VenusInstallerTest(unittest.TestCase):
    def setUp(self):
        temp_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temp_directory.cleanup)
        self.root = Path(temp_directory.name)
        self.project = self.root / "data" / "victron-ble-dbus"
        self.service = self.project / "venus-os" / "service"
        self.service.mkdir(parents=True)
        run_script = self.service / "run"
        run_script.write_text("#!/bin/sh\nexit 0\n")
        run_script.chmod(0o755)
        self.service_link = self.root / "service" / "victron-ble-dbus"
        self.service_link.parent.mkdir()
        (self.root / "log").mkdir()
        self.rc_local = self.root / "data" / "rc.local"
        self.installer = self.root / "install.sh"
        source_installer = Path(__file__).resolve().parent.parent / "venus-os" / "install-service.sh"
        self.installer.write_text(source_installer.read_text()
                                  .replace("/data/victron-ble-dbus", str(self.project))
                                  .replace("/data/rc.local", str(self.rc_local))
                                  .replace("/service/$SERVICE_NAME", str(self.service_link.parent) + "/$SERVICE_NAME")
                                  .replace("/var/log/", str(self.root / "log") + "/"))
        mock_bin = self.root / "bin"
        mock_bin.mkdir()
        self.svc_calls = self.root / "svc-calls"
        fake_svc = mock_bin / "svc"
        fake_svc.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {shlex.quote(str(self.svc_calls))}\n')
        fake_svc.chmod(0o755)
        self.process_env = dict(os.environ, PATH=str(mock_bin) + os.pathsep + os.environ["PATH"])

    def run_shell(self, *arguments, check=True):
        return subprocess.run(["sh", *map(str, arguments)], check=check,
                              env=self.process_env, capture_output=True, text=True)

    def test_replaces_broken_hook_preserves_content_and_recreates_link(self):
        original_body = '# custom entry\ncustom_setting="preserve  spacing"\nexit 0\n'
        self.rc_local.write_text("#!/bin/sh\n" + original_body +
                                 "# BEGIN victron-ble-dbus\nln -s service_dir service_link\n"
                                 "# END victron-ble-dbus\n")
        self.run_shell(self.installer)
        self.run_shell("-n", self.rc_local)
        generated = self.rc_local.read_text()
        self.assertIn(original_body, generated)
        self.assertNotIn("service_dir service_link", generated)
        self.assertEqual(generated.count("# BEGIN victron-ble-dbus"), 1)
        rc_inode = self.rc_local.stat().st_ino
        self.run_shell(self.installer)
        self.assertEqual(self.rc_local.stat().st_ino, rc_inode)
        self.assertEqual(self.rc_local.read_text(), generated)
        self.assertEqual(self.service_link.readlink(), self.service)
        self.service_link.unlink()
        self.run_shell(self.rc_local)
        self.assertEqual(self.service_link.readlink(), self.service)
        self.assertEqual(self.svc_calls.read_text().splitlines()[-1], f"-u {self.service_link}")

    def test_refuses_foreign_service_without_touching_startup(self):
        self.service_link.mkdir()
        result = self.run_shell(self.installer, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.service_link.is_dir())
        self.assertFalse(self.rc_local.exists())

    def test_refuses_unterminated_managed_block(self):
        original = "#!/bin/sh\n# BEGIN victron-ble-dbus\nexit 0\n"
        self.rc_local.write_text(original)
        result = self.run_shell(self.installer, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.rc_local.read_text(), original)
        self.assertFalse(self.service_link.exists())
