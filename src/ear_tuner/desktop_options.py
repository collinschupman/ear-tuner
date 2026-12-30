"""Per-user desktop options, independent of the shared six-field audio profile."""

import json
import os
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

LOGIN_ID = "com.collinschupman.EarTuner.preview.login"
WINDOWS_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
WINDOWS_NAME = "Ear Tuner Preview"


def _write(path: Path, contents: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        pending = Path(temp.name)
        try:
            temp.write(contents)
            temp.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def _login_executable() -> Path | None:
    if not getattr(sys, "frozen", False):
        return None
    if sys.platform == "linux":
        # AppRun is inside a temporary mount or extraction directory.
        path = Path(os.environ.get("APPIMAGE", ""))
        if path == Path(sys.executable) or not os.access(path, os.X_OK):
            return None
    else:
        path = Path(sys.executable)
    if sys.platform == "darwin" and (
        path.parent.name != "MacOS" or path.parent.parent.parent.suffix != ".app"
    ):
        return None
    if not path.is_absolute() or not path.is_file() or "AppTranslocation" in path.parts:
        return None
    return path


def _login_file(executable: Path) -> tuple[Path, bytes]:
    if sys.platform == "darwin":
        path = Path.home() / "Library/LaunchAgents" / f"{LOGIN_ID}.plist"
        return path, plistlib.dumps(
            {
                "Label": LOGIN_ID,
                "ProgramArguments": [str(executable), "--login"],
                "RunAtLoad": True,
            }
        )
    config = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    path = config / "autostart" / f"{LOGIN_ID}.desktop"
    name = str(executable)
    if any(ch in name for ch in "\n\r\t"):
        raise ValueError("Unsupported AppImage path")
    # Escape the Exec argument, then the desktop-entry string containing it.
    quoted = "".join("\\" + ch if ch in '\\"`$' else ch for ch in name)
    quoted = quoted.replace("\\", "\\\\").replace("%", "%%")
    entry = (
        "[Desktop Entry]\nType=Application\nName=Ear Tuner\n"
        f'Exec="{quoted}" --appimage-extract-and-run --login\nTerminal=false\n'
    )
    return path, entry.encode("utf-8")


class DesktopOptions:
    def __init__(self, directory: Path, *, background_by_default: bool = False):
        self._background_by_default = background_by_default
        self._background = directory / (
            "quit-on-close" if background_by_default else "keep-running"
        )
        self._devices = directory / "windows-devices.json"
        self.executable = _login_executable()

    def save_devices(self, input_uid: str, output_uid: str) -> None:
        _write(self._devices, json.dumps([input_uid, output_uid]).encode("utf-8"))

    def load_devices(self) -> tuple[str, str]:
        try:
            devices = json.loads(self._devices.read_bytes())
        except (OSError, ValueError) as error:
            raise RuntimeError(
                "Open Ear Tuner manually to select Windows devices"
            ) from error
        if not (
            isinstance(devices, list)
            and len(devices) == 2
            and all(
                isinstance(uid, str) and uid.strip() and "\0" not in uid
                for uid in devices
            )
            and devices[0] != devices[1]
        ):
            raise RuntimeError("Invalid saved Windows devices; select them again")
        return devices[0], devices[1]

    @property
    def background(self) -> bool:
        return self._background.is_file() != self._background_by_default

    def set_background(self, enabled: bool) -> None:
        if enabled != self._background_by_default:
            _write(self._background, b"")
        else:
            self._background.unlink(missing_ok=True)

    @property
    def login(self) -> bool:
        if self.executable is None:
            return False
        if sys.platform == "win32":
            import winreg

            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_RUN) as key:
                    command, kind = winreg.QueryValueEx(key, WINDOWS_NAME)
                return kind == winreg.REG_SZ and command == subprocess.list2cmdline(
                    [str(self.executable), "--login"]
                )
            except FileNotFoundError:
                return False
        path, contents = _login_file(self.executable)
        try:
            return path.read_bytes() == contents
        except FileNotFoundError:
            return False

    def set_login(self, enabled: bool) -> None:
        if self.executable is None:
            raise ValueError("Launch at login needs a stable packaged application")
        if sys.platform == "win32":
            import winreg

            with winreg.CreateKeyEx(
                winreg.HKEY_CURRENT_USER, WINDOWS_RUN, 0, winreg.KEY_SET_VALUE
            ) as key:
                if enabled:
                    command = subprocess.list2cmdline([str(self.executable), "--login"])
                    if len(command) > 260:
                        raise ValueError("Application path too long for Windows login")
                    winreg.SetValueEx(key, WINDOWS_NAME, 0, winreg.REG_SZ, command)
                else:
                    winreg.DeleteValue(key, WINDOWS_NAME)
        else:
            path, contents = _login_file(self.executable)
            if enabled:
                _write(path, contents)
            else:
                path.unlink(missing_ok=True)
        if self.login != enabled:
            raise OSError("The login setting was not confirmed")
