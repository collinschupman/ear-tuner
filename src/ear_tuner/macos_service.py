import asyncio
import http.client
import json
import logging
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path
from typing import cast

from ear_tuner.backend_client import BackendClient
from ear_tuner.settings import EarTunerSettings

DIAGNOSTICS_URL = "http://127.0.0.1:19285/api/v1/diagnostics"
CONTROL_URL = "http://127.0.0.1:19285/api/v1/control"
STEREO_UNAVAILABLE = 2
FIRST_START_TIMEOUT = 45
RECONNECT_TIMEOUT = 10


class MacOSAudioService:
    """Own only the native child process created by this desktop instance."""

    def __init__(
        self,
        executable: Path,
        log_path: Path,
        logger: logging.Logger,
    ):
        self.executable = executable
        self.bilinear = False if executable.name == "ear_tuner_live" else None
        self.log_path = log_path
        self.logger = logger
        self._process: asyncio.subprocess.Process | None = None
        self._session = ""
        self._output_uid: str | None = None
        self.output_name: str | None = None
        self._lifecycle_lock = asyncio.Lock()
        self._started_once = False
        self._closing = False
        self.stereo_unavailable = False

    def begin_shutdown(self) -> None:
        self._closing = True

    def _read_diagnostics(self) -> dict[str, object]:
        with urllib.request.urlopen(DIAGNOSTICS_URL, timeout=1) as response:
            value = json.load(response)
        if not isinstance(value, dict):
            raise ValueError("Native diagnostics must be an object")
        return cast(dict[str, object], value)

    async def set_bilinear(self, selected: bool) -> bool:
        async with self._lifecycle_lock:
            if self.bilinear is None or self._closing:
                return False
            process = self._process
            if process is None or process.returncode is not None:
                self.bilinear = selected
                return True
            if not await self.output_ready() or process.stdin is None:
                return False
            previous = self.bilinear
            self.bilinear = selected
            try:
                process.stdin.write(b"B" if selected else b"A")
                await process.stdin.drain()
                if await self._confirm_filter():
                    return True
            except OSError as error:
                self.logger.error("Live filter command failed: %s", error)
            # A late command cannot be allowed to diverge from the confirmed UI.
            self.bilinear = previous
            self.logger.error("Could not confirm live filter; restarting audio")
            await self._stop()
            return False

    async def _confirm_filter(self) -> bool:
        for _ in range(5):
            if await self.output_ready():
                return True
            await asyncio.sleep(0.02)
        return False

    async def output_ready(self) -> bool:
        process = self._process
        session = self._session
        if process is None or process.returncode is not None:
            self.output_name = None
            return False
        try:
            value = await asyncio.to_thread(self._read_diagnostics)
        except (OSError, ValueError, http.client.HTTPException) as error:
            self.logger.debug("Native diagnostics unavailable: %s", error)
            self.output_name = None
            return False
        output_uid = value.get("output_uid")
        ready = (
            self._process is process
            and process.returncode is None
            and value.get("platform") == "coreaudio"
            and value.get("session") == session
            and value.get("pid") == process.pid
            and value.get("audio_ready") is True
            and (self.bilinear is None or value.get("bilinear") is self.bilinear)
            and isinstance(output_uid, str)
            and bool(output_uid)
        )
        self._output_uid = output_uid if ready else None
        name = value.get("output_name")
        self.output_name = name if ready and isinstance(name, str) and name else None
        return ready

    async def current_output(self) -> str | None:
        return self._output_uid if await self.output_ready() else None

    async def execute(self, command: str) -> bool:
        async with self._lifecycle_lock:
            return await self._execute(command)

    async def _execute(self, command: str) -> bool:
        if command in ("stop", "uninstall"):
            return await self._stop()
        if command != "start":
            raise ValueError(f"Unknown macOS lifecycle command: {command}")
        if self._closing:
            return False
        if await self.output_ready():
            return True
        if not await self._stop():
            return False
        self._session = uuid.uuid4().hex
        self._output_uid = None
        try:
            with self.log_path.open("ab") as log:
                launch = asyncio.create_task(
                    asyncio.create_subprocess_exec(
                        str(self.executable),
                        "--session",
                        self._session,
                        "--watch-host",
                        stdin=subprocess.PIPE,
                        stdout=log,
                        stderr=log,
                    )
                )
                try:
                    process = await asyncio.shield(launch)
                    self._process = process
                    if self.bilinear:
                        assert process.stdin is not None
                        process.stdin.write(b"B")
                        await process.stdin.drain()
                except asyncio.CancelledError:
                    self._process = await launch
                    raise
            timeout = RECONNECT_TIMEOUT if self._started_once else FIRST_START_TIMEOUT
            deadline = time.monotonic() + timeout
            while not self._closing and time.monotonic() < deadline:
                if await self.output_ready():
                    if self._closing:
                        break
                    self._started_once = True
                    self.stereo_unavailable = False
                    return True
                if process.returncode is not None:
                    break
                await asyncio.sleep(0.1)
            if process.returncode == STEREO_UNAVAILABLE:
                if not self.stereo_unavailable:
                    self.logger.info("Waiting for a stereo Mac output")
                self.stereo_unavailable = True
            elif not self._closing:
                self.stereo_unavailable = False
                self.logger.error(
                    "Core Audio backend failed to become ready (exit=%s, timeout=%ss). See %s",
                    process.returncode,
                    timeout,
                    self.log_path,
                )
        except OSError as error:
            self.logger.error("Could not start Core Audio backend: %s", error)
        except asyncio.CancelledError:
            await self._stop()
            raise
        await self._stop()
        return False

    async def _stop(self) -> bool:
        process = self._process
        if process is None:
            return True
        if process.returncode is None:
            try:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), timeout=5)
                except asyncio.TimeoutError:
                    self.logger.warning(
                        "Core Audio backend did not stop; killing child"
                    )
                    process.kill()
                    await asyncio.wait_for(process.wait(), timeout=5)
            except ProcessLookupError:
                await process.wait()
            except (OSError, asyncio.TimeoutError) as error:
                self.logger.error("Could not stop Core Audio backend: %s", error)
                return False
        self._process = None
        self._output_uid = None
        self.output_name = None
        return True


class MacOSBackendClient(BackendClient):
    """Do not send settings to another instance sharing the control port."""

    def __init__(self, routing: MacOSAudioService, logger: logging.Logger):
        super().__init__(CONTROL_URL, logger)
        self._routing = routing

    async def is_healthy(self) -> bool:
        return await self._routing.output_ready() and await super().is_healthy()

    async def apply_ear_tuner(self, value: EarTunerSettings) -> bool:
        if not await self._routing.output_ready():
            self._logger.warning("Owned Core Audio backend is not ready")
            return False
        return await super().apply_ear_tuner(value)
