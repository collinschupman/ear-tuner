import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from ear_tuner.desktop_options import DesktopOptions


class DesktopOptionsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.app = self.home / "Ear Tuner.app/Contents/MacOS/Ear Tuner"
        self.app.parent.mkdir(parents=True)
        self.app.touch()

    def test_source_or_translocated_window_cannot_register_for_login(self):
        with patch.object(sys, "frozen", False, create=True):
            options = DesktopOptions(self.home)
            self.assertFalse(options.login)
            with self.assertRaises(ValueError):
                options.set_login(True)
        with (
            patch.object(sys, "frozen", True, create=True),
            patch("sys.platform", "darwin"),
            patch.object(Path, "is_file", return_value=True),
        ):
            for path in (
                "tmp/gui/desktop",
                "AppTranslocation/Ear Tuner.app/Contents/MacOS/Ear Tuner",
            ):
                with patch("sys.executable", str(self.home / path)):
                    self.assertIsNone(DesktopOptions(self.home).executable)

    def test_macos_login_is_one_shot_and_independent_of_close_behavior(self):
        with (
            patch("sys.platform", "darwin"),
            patch.object(sys, "frozen", True, create=True),
            patch("sys.executable", str(self.app)),
            patch.object(Path, "home", return_value=self.home),
        ):
            options = DesktopOptions(self.home)
            self.assertFalse(options.background)
            self.assertFalse(options.login)
            options.set_login(True)
            self.assertFalse(options.background)
            (agent,) = (self.home / "Library/LaunchAgents").glob("*.plist")
            registration = plistlib.loads(agent.read_bytes())
            self.assertEqual(
                registration["ProgramArguments"], [str(self.app), "--login"]
            )
            self.assertTrue(registration["RunAtLoad"])
            self.assertNotIn("KeepAlive", registration)
            options.set_background(True)
            reopened = DesktopOptions(self.home)
            self.assertTrue(reopened.login)
            reopened.set_login(False)
            self.assertFalse(agent.exists())
            self.assertTrue(reopened.background)
            reopened.set_background(False)
            self.assertFalse(options.background)

    @unittest.skipIf(sys.platform == "win32", "Test POSIX desktop entry paths")
    def test_linux_uses_the_original_appimage_not_its_temporary_apprun(self):
        image = self.home / 'Ear "Tuner" $HOME 20%.AppImage'
        image.touch(mode=0o700)
        with (
            patch("sys.platform", "linux"),
            patch.object(sys, "frozen", True, create=True),
            patch("sys.executable", str(self.home / "extracted/AppRun")),
            patch.dict(os.environ, XDG_CONFIG_HOME=str(self.home), APPIMAGE=str(image)),
        ):
            options = DesktopOptions(self.home)
            self.assertFalse(options.login)
            options.set_login(True)
            (entry,) = (self.home / "autostart").glob("*.desktop")
            self.assertIn(
                r'Ear \\"Tuner\\" \\$HOME 20%%.AppImage" --appimage-extract-and-run --login',
                entry.read_text(),
            )
            self.assertNotIn("AppRun", entry.read_text())
            options.set_login(False)
            self.assertFalse(entry.exists())
            del os.environ["APPIMAGE"]
            self.assertIsNone(DesktopOptions(self.home).executable)

    def test_windows_uses_the_current_user_and_packaged_host(self):
        host = self.home / "Ear Tuner.exe"
        host.touch()
        registry = MagicMock()
        registry.QueryValueEx.side_effect = [
            FileNotFoundError,
            (subprocess.list2cmdline([str(host), "--login"]), registry.REG_SZ),
            FileNotFoundError,
        ]
        with (
            patch.dict(sys.modules, {"winreg": registry}),
            patch("sys.platform", "win32"),
            patch.object(sys, "frozen", True, create=True),
            patch("sys.executable", str(host)),
        ):
            options = DesktopOptions(self.home)
            self.assertFalse(options.login)
            options.set_login(True)
            self.assertEqual(
                registry.CreateKeyEx.call_args.args[0], registry.HKEY_CURRENT_USER
            )
            self.assertEqual(
                registry.SetValueEx.call_args.args[-1], f'"{host}" --login'
            )
            options.set_login(False)
            self.assertEqual(
                registry.DeleteValue.call_args.args[1],
                registry.SetValueEx.call_args.args[1],
            )

    def test_windows_does_not_guess_missing_or_invalid_device_pairs(self):
        options = DesktopOptions(self.home)
        for pair in (None, ("in", "in"), ("", "out"), ("in", "bad\0id")):
            if pair:
                options.save_devices(*pair)
            with self.assertRaises(RuntimeError):
                options.load_devices()
