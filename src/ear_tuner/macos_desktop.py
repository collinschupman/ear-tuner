"""Standalone macOS host for the shared browser UI and application service."""

import argparse
import asyncio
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
from ear_tuner.settings import EarTunerSettings, SettingsManager, normalize_ear_tuner


class MacOSDesktopPlugin(DesktopAudioSession):
    def __init__(
        self,
        settings: SettingsManager,
        routing: MacOSAudioService,
        logger: logging.Logger,
        *,
        at_login: bool = False,
        native_window: bool = False,
        spatial_backends: tuple[Path, Path] | None = None,
    ):
        super().__init__(
            settings,
            logger,
            routing,
            MacOSBackendClient(routing, logger),
            at_login=at_login,
            log_path=routing.log_path,
        )
        self.on_demand = native_window
        self._mac_audio = routing
        self._closed = False
        self._starting = False
        self._start_failed = False
        self._switching_spatial = False
        self._spatial_backends = spatial_backends
        self._spatial_enabled = bool(
            spatial_backends and routing.executable == spatial_backends[1]
        )

    async def restore(self) -> None:
        if not self.on_demand:
            await super().restore()
            return
        # Even a saved enabled profile must not start capture on a fresh launch.
        self._stopped = True
        self._monitor = asyncio.create_task(self._monitor_audio())
        self._monitor.add_done_callback(self._monitor_finished)

    async def stop(self) -> bool:
        self._closed = True
        self._mac_audio.begin_shutdown()
        return await super().stop()

    async def get_ear_tuner(self) -> EarTunerSettings:
        profile = await super().get_ear_tuner()
        if self.on_demand:
            profile["enabled"] = not self._stopped or self._stop_failed
        return profile

    async def set_ear_tuner(self, value: dict[str, object]) -> bool:
        if not self.on_demand:
            return await super().set_ear_tuner(value)
        async with self._lifecycle_lock:
            if self._closed or not isinstance(value.get("enabled"), bool):
                self._logger.warning("Rejected invalid or late Mac profile change")
                return False
            previous = await self.get_ear_tuner()
            if value.get("expected") != previous:
                self._logger.warning("Rejected stale Mac profile change")
                return False
            profile = normalize_ear_tuner(value)
            if not await self._apply_profile(profile):
                return False
            # Power is session-only. Changing it alone need not touch the saved tuning.
            if {**previous, "enabled": False} != {**profile, "enabled": False}:
                try:
                    self._settings.setSetting(
                        "ear_tuner", {**profile, "enabled": False}
                    )
                except OSError as error:
                    self._logger.warning("Could not save Mac tuning: %s", error)
                    # Roll back a new capture or live edit, never a confirmed Disable.
                    if profile["enabled"] and not await self._apply_profile(previous):
                        self._reapply_pending = previous["enabled"]
                        self._logger.warning(
                            "Could not restore previous Mac audio state"
                        )
                    return False
            return True

    async def _apply_profile(self, profile: EarTunerSettings) -> bool:
        if not profile["enabled"]:
            if not self._stopped or self._stop_failed:
                self._stopped = True
                self._stop_failed = not await self._audio_routing.execute("stop")
            return not self._stop_failed
        if self._stop_failed:
            self._logger.warning("Cannot enable until capture has stopped")
            return False
        if not self._stopped:
            if self._mac_audio.stereo_unavailable:
                # The monitor reapplies the latest saved tuning once stereo returns.
                self._reapply_pending = True
                return True
            return await self._apply_to_backend(profile)
        self._starting = True
        try:
            self._start_failed = not await self._start(profile)
            if self._start_failed:
                self._stop_failed = not await self._audio_routing.execute("stop")
                return False
            self._stopped = False
            return True
        finally:
            self._starting = False

    async def audio_state(self) -> str:
        if self._starting or self._switching_spatial:
            return "starting"
        if (
            self.on_demand
            and self._mac_audio.stereo_unavailable
            and not self._stop_failed
        ):
            if not self._stopped:
                return "waiting_stereo"
            if self._start_failed:
                return "no_stereo"
        if self._start_failed and not self._stop_failed:
            return "start_failed"
        return await super().audio_state()

    async def get_spatial_limiter(self) -> dict[str, bool]:
        async with self._lifecycle_lock:
            return {
                "available": bool(
                    self._spatial_backends
                    and all(path.is_file() for path in self._spatial_backends)
                ),
                "enabled": self._spatial_enabled,
            }

    async def set_spatial_limiter(self, enabled: bool, expected: bool) -> bool:
        async with self._lifecycle_lock:
            backends = self._spatial_backends
            if (
                self._closed
                or not backends
                or not all(path.is_file() for path in backends)
                or self._spatial_enabled != expected
            ):
                self._logger.warning(
                    "Spatial limiter selection is unavailable or stale"
                )
                return False
            if enabled == expected:
                return True
            if not self._stopped and self._mac_audio.stereo_unavailable:
                self._logger.warning(
                    "Cannot switch limiter while stereo is unavailable"
                )
                return False
            if self._stopped:
                if self._stop_failed:
                    self._logger.warning(
                        "Cannot switch limiter until capture has stopped"
                    )
                    return False
                self._mac_audio.executable = backends[int(enabled)]
                self._spatial_enabled = enabled
                return True

            profile = await self.get_ear_tuner()
            previous = self._mac_audio.executable
            self._switching_spatial = True
            try:
                if not await self._apply_profile({**profile, "enabled": False}):
                    return False
                self._mac_audio.executable = backends[int(enabled)]
                if await self._apply_profile(profile):
                    self._spatial_enabled = enabled
                    return True
                self._mac_audio.executable = previous
                if not self._stop_failed and not self._closed:
                    if not await self._apply_profile(profile):
                        self._logger.warning(
                            "Could not restore the previous audio backend"
                        )
                return False
            finally:
                self._switching_spatial = False

    async def set_audio_service(self, running: bool) -> bool:
        if self.on_demand:
            self._logger.warning("Use the native Ear Tuner power switch")
            return False
        return await self.start() if running else await self.stop_audio()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--login", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, help="Local web UI port")
    parser.add_argument(
        "--native-backend", type=Path, help="Use a specific native backend build"
    )
    parser.add_argument(
        "--native-window", action="store_true", help="Open the experimental EACP window"
    )
    arguments = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("This launcher requires macOS")
    if arguments.port is not None and not 1 <= arguments.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    root = desktop_root()
    executable = arguments.native_backend or (
        root / "native" / "build-current" / "ear_tuner_macos"
    )
    spatial_backends = None
    if arguments.native_window:
        pair = tuple(
            (root / "native" / "build-current" / name / "ear_tuner_macos").resolve()
            for name in ("compare-standard", "compare-spatial64")
        )
        if all(path.is_file() for path in pair) and (
            arguments.native_backend is None or executable.resolve() in pair
        ):
            spatial_backends = (pair[0], pair[1])
            if arguments.native_backend is None:
                executable = pair[0]
    if not executable.is_file():
        parser.error(f"Native backend not found: {executable}")
    executable = executable.resolve()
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
            "Opening Mac controls" if arguments.native_window else "Starting Core Audio"
        )
        previous_handler = signal.signal(signal.SIGTERM, signal.default_int_handler)
        try:
            run_desktop_server(
                str(root),
                lambda: MacOSDesktopPlugin(
                    settings,
                    routing,
                    logger,
                    at_login=arguments.login,
                    native_window=arguments.native_window,
                    spatial_backends=spatial_backends,
                ),
                port=arguments.port or (0 if arguments.native_window else 5173),
                window_command=window_command,
                options=DesktopOptions(data, background_by_default=True)
                if arguments.native_window
                else None,
            )
        except (OSError, RuntimeError) as error:
            logger.error("Desktop startup/runtime failed: %s", error)
            return 1
        finally:
            signal.signal(signal.SIGTERM, previous_handler)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
