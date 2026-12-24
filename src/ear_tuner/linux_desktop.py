"""Standalone Linux window with an owned PipeWire child, independent of Decky."""

import argparse
import asyncio
import contextlib
import logging
import os
import signal
import sys
import tempfile
from pathlib import Path

from ear_tuner.application_service import EarTunerCoordinator
from ear_tuner.backend_client import BackendClient
from ear_tuner.control_credentials import control_request, ensure_control_token
from ear_tuner.desktop_server import run_desktop_server
from ear_tuner.service import AudioRoutingScriptAdapter
from ear_tuner.settings import SettingsManager

logger = logging.getLogger("ear-tuner-linux")


class LinuxAudioService(BackendClient):
    def __init__(self, root: Path, runtime: Path):
        super().__init__(
            "http://127.0.0.1:19285/api/v1/control", logger, authenticated=True
        )
        self.executable = root / "native/build-current/decky_ear_tuner_backend"
        self.runtime = runtime
        self.token = ensure_control_token(runtime)
        self.output = AudioRoutingScriptAdapter(str(root), logger)
        self.child: asyncio.subprocess.Process | None = None

    async def _request(self, url: str, timeout: int) -> None:
        if self.child is None or self.child.returncode is not None:
            raise OSError("PipeWire child is not running")
        await asyncio.to_thread(
            control_request, url, timeout, local=True, runtime=self.runtime
        )

    async def current_output(self) -> str | None:
        return await self.output.current_output()

    async def output_ready(self) -> bool:
        return await self.output.output_ready()

    async def execute(self, command: str) -> bool:
        if command not in ("start", "stop"):
            raise ValueError(f"Unknown Linux audio command: {command}")
        if self.child is not None and self.child.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self.child.terminate()
            try:
                await asyncio.wait_for(self.child.wait(), 3)
            except asyncio.TimeoutError:
                logger.warning("PipeWire child did not stop; terminating it")
                with contextlib.suppress(ProcessLookupError):
                    self.child.kill()
                await self.child.wait()
        self.child = None
        if command == "stop":
            return True

        launch = asyncio.create_task(
            asyncio.create_subprocess_exec(
                str(self.executable), "--control-token-file", str(self.token)
            )
        )
        try:
            self.child = await asyncio.shield(launch)
        except asyncio.CancelledError:
            self.child = await launch
            raise
        for _ in range(100):
            if self.child.returncode is not None:
                break
            if (
                self.token.with_name("control.sock").exists()
                and await self.is_healthy()
            ):
                return True
            await asyncio.sleep(0.1)
        logger.error("PipeWire child did not become ready")
        await self.execute("stop")
        return False


class LinuxDesktopPlugin(EarTunerCoordinator):
    _monitor: asyncio.Task[None] | None = None

    async def restore(self) -> None:
        if not await self.start():
            raise RuntimeError("Could not start PipeWire with the saved settings")
        self._monitor = asyncio.create_task(self._monitor_output())

    async def _monitor_output(self) -> None:
        while True:
            await asyncio.sleep(2)
            try:
                await self.health_check()
            except OSError:
                logger.exception("Could not recover PipeWire audio")

    async def stop(self) -> bool:
        try:
            if self._monitor:
                self._monitor.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._monitor
        finally:
            stopped = await super().stop()
        return stopped

    async def set_audio_service(self, running: bool) -> bool:
        return await self.start() if running else await super().stop()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser", action="store_true", help="Serve the UI without EACP"
    )
    arguments = parser.parse_args()
    if sys.platform != "linux":
        parser.error("This launcher requires Linux")
    import fcntl

    root = Path(__file__).resolve().parents[2]
    window = root / "tmp/gui/desktop"
    required = [
        root / "dist-web/index.html",
        root / "native/build-current/decky_ear_tuner_backend",
    ]
    if not arguments.browser:
        required.extend([window, root / "tmp/gui/eacp-webkit-helper"])
    if not all(path.is_file() for path in required):
        parser.error("Build the Linux window first: pnpm run build:linux:window")
    if not arguments.browser and not os.environ.get("DISPLAY"):
        parser.error("The WebKitGTK window needs X11 or XWayland; try --browser")

    logging.basicConfig(level=logging.INFO)
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    config = (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ear-tuner"
    )
    config.mkdir(parents=True, exist_ok=True)
    with (config / "desktop.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("Another Linux desktop instance is already running")
        if (runtime / "ear-tuner-backend.pid").exists():
            parser.error(
                "Stop the existing Ear Tuner service before launching the desktop"
            )
        settings = SettingsManager("settings", str(config))
        settings.read()
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        with tempfile.TemporaryDirectory(dir=runtime) as directory:
            audio = LinuxAudioService(root, Path(directory))
            run_desktop_server(
                str(root),
                lambda: LinuxDesktopPlugin(settings, logger, audio, audio),
                port=0,
                window_command=() if arguments.browser else (str(window),),
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
