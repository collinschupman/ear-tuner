"""Standalone macOS host for the shared browser UI and application service."""

import argparse
import fcntl
import logging
import signal
import subprocess
import sys
from pathlib import Path

from ear_tuner.desktop_audio import DesktopAudioSession
from ear_tuner.desktop_options import DesktopOptions
from ear_tuner.desktop_server import desktop_root, run_desktop_server
from ear_tuner.macos_service import MacOSAudioService, MacOSBackendClient
from ear_tuner.settings import SettingsManager


class MacOSDesktopPlugin(DesktopAudioSession):
    def __init__(
        self,
        settings: SettingsManager,
        routing: MacOSAudioService,
        logger: logging.Logger,
        *,
        at_login: bool = False,
    ):
        super().__init__(
            settings,
            logger,
            routing,
            MacOSBackendClient(routing, logger),
            at_login=at_login,
            log_path=routing.log_path,
        )

    async def set_audio_service(self, running: bool) -> bool:
        return await self.start() if running else await self.stop_audio()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--login", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, help="Local web UI port")
    parser.add_argument(
        "--native-window", action="store_true", help="Open the experimental EACP window"
    )
    arguments = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This launcher requires macOS")
    if arguments.port is not None and not 1 <= arguments.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    root = desktop_root()
    executable = root / "native" / "build-current" / "ear_tuner_macos"
    if not executable.is_file():
        parser.error("Build the native ear_tuner_macos target first; see docs/MACOS.md")
    if arguments.list_devices:
        return subprocess.run(
            [str(executable), "--list-devices"], check=False
        ).returncode
    if not (root / "dist-web" / "index.html").is_file():
        parser.error("Build the desktop UI first: pnpm run build:web")
    window_command = ()
    if arguments.native_window:
        window = root / "tmp" / "gui" / "desktop"
        if not window.is_file():
            parser.error("Build the EACP window first: pnpm run build:macos:window")
        window_command = (str(window),)

    data = Path.home() / "Library" / "Application Support" / "Ear Tuner"
    logs = Path.home() / "Library" / "Logs" / "Ear Tuner"
    data.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="[%(asctime)s][%(levelname)s] %(message)s",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(logs / "desktop.log"),
        ],
    )
    logger = logging.getLogger("ear-tuner-macos")
    with (data / "desktop.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logger.error("Another Ear Tuner desktop instance is already running")
            return 1
        settings = SettingsManager("settings", str(data))
        settings.read()
        routing = MacOSAudioService(executable, logs / "native.log", logger)
        logger.info(
            "Capturing the current macOS default output without changing routing."
        )
        previous_handler = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            run_desktop_server(
                str(root),
                lambda: MacOSDesktopPlugin(
                    settings, routing, logger, at_login=arguments.login
                ),
                port=arguments.port or (0 if arguments.native_window else 5173),
                window_command=window_command,
                options=DesktopOptions(data) if arguments.native_window else None,
            )
        except (OSError, RuntimeError) as error:
            logger.error("Desktop startup/runtime failed: %s", error)
            return 1
        finally:
            signal.signal(signal.SIGTERM, previous_handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
