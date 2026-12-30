"""Standalone Windows host for the shared browser UI and application service."""

import argparse
import contextlib
import logging
import os
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

from ear_tuner.desktop_audio import DesktopAudioSession
from ear_tuner.desktop_options import DesktopOptions
from ear_tuner.desktop_server import desktop_root, run_desktop_server
from ear_tuner.settings import SettingsManager
from ear_tuner.windows_service import WindowsAudioService, WindowsBackendClient


class WindowsDesktopPlugin(DesktopAudioSession):
    def __init__(
        self,
        settings: SettingsManager,
        routing: WindowsAudioService,
        logger: logging.Logger,
        *,
        options: DesktopOptions | None = None,
        at_login: bool = False,
    ):
        super().__init__(
            settings,
            logger,
            routing,
            WindowsBackendClient(routing, logger),
            at_login=at_login,
            log_path=routing.log_path,
        )
        self._routing = routing
        self._options = options

    async def restore(self) -> None:
        await super().restore()
        if self._options and not self._at_login:
            self._options.save_devices(
                self._routing.input_uid, self._routing.output_uid
            )

    async def get_outputs(self) -> dict[str, object]:
        outputs = await self._routing.outputs()
        async with self._lifecycle_lock:
            return {"outputs": outputs, "selected": self._routing.output_uid}

    async def set_output(self, uid: str, expected: str) -> bool:
        if not any(device["uid"] == uid for device in await self._routing.outputs()):
            self._logger.warning("Selected Windows output is no longer available")
            return False
        async with self._lifecycle_lock:
            if self._stopped or self._routing.output_uid != expected:
                self._logger.warning("Rejected stale Windows output change")
                return False
            if uid == expected:
                return True
            if not await self._routing.execute("stop"):
                self._logger.warning("Could not stop the current Windows bridge")
                return False
            self._routing.output_uid = uid
            try:
                if await self._start() and await self._routing.output_ready():
                    if self._options:
                        self._options.save_devices(self._routing.input_uid, uid)
                    return True
            except OSError as error:
                self._logger.warning("Could not switch Windows output: %s", error)
            self._logger.warning("Restoring previous Windows output")
            # Keep the last confirmed target even if the rejected child won't exit.
            self._routing.output_uid = expected
            self._reapply_pending = True
            if not await self._routing.execute("stop") or not await self._start():
                self._logger.warning("Previous Windows output unavailable; will retry")
            return False


@contextlib.contextmanager
def _instance_lock(path: Path) -> Iterator[None]:
    import msvcrt

    with path.open("a+b") as lock:
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b"\0")
            lock.flush()
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--login", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--input", help="VB-CABLE recording endpoint UID")
    parser.add_argument("--output", help="Physical headphone output UID (not its name)")
    parser.add_argument("--port", type=int, help="Local web UI port")
    parser.add_argument(
        "--native-window", action="store_true", help="Use the EACP WebView2 window"
    )
    arguments = parser.parse_args()
    if sys.platform != "win32":
        parser.error("This launcher requires Windows")
    if arguments.port is not None and not 1 <= arguments.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    root = desktop_root()
    executable = (
        root / "native" / "build-current" / "bin" / "Release" / "ear_tuner_windows.exe"
    )
    if not executable.is_file():
        parser.error(
            "Build the Release ear_tuner_windows target first; see docs/WINDOWS.md"
        )
    if arguments.list_devices:
        return subprocess.run(
            [str(executable), "--list-devices"], check=False
        ).returncode
    if not arguments.login and (not arguments.input or not arguments.output):
        parser.error("--input and --output are required; use --list-devices for UIDs")
    if not (root / "dist-web" / "index.html").is_file():
        parser.error("Build the desktop UI first: pnpm run build:web")
    window_command = ()
    if arguments.native_window:
        window = root / "tmp" / "gui" / "Release" / "desktop.exe"
        if not window.is_file():
            parser.error("Build the EACP window first: pnpm run build:windows:window")
        window_command = (str(window),)

    if not (local_data := os.environ.get("LOCALAPPDATA")):
        parser.error("LOCALAPPDATA is not set")
    data = Path(local_data) / "Ear Tuner"
    logs = data / "logs"
    data.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s][%(levelname)s] %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(logs / "desktop.log", encoding="utf-8"),
        ],
    )
    logger = logging.getLogger("ear-tuner-windows")
    try:
        with _instance_lock(data / "desktop.lock"):
            options = DesktopOptions(data)
            if arguments.login:
                arguments.input, arguments.output = options.load_devices()
            settings = SettingsManager("settings", str(data))
            settings.read()
            routing = WindowsAudioService(
                executable,
                arguments.input,
                arguments.output,
                logs / "native.log",
                logger,
            )
            logger.info(
                "Route Windows playback to CABLE Input; restore physical headphones on exit. "
                "Ear Tuner does not change system routing. Press Ctrl+C to stop."
            )
            previous_handler = signal.signal(signal.SIGTERM, signal.default_int_handler)
            try:
                run_desktop_server(
                    str(root),
                    lambda: WindowsDesktopPlugin(
                        settings,
                        routing,
                        logger,
                        options=options,
                        at_login=arguments.login,
                    ),
                    port=arguments.port or (0 if arguments.native_window else 5173),
                    window_command=window_command,
                    options=options if arguments.native_window else None,
                )
            finally:
                signal.signal(signal.SIGTERM, previous_handler)
    except (OSError, RuntimeError) as error:
        logger.error("Desktop startup/runtime or instance lock failed: %s", error)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
