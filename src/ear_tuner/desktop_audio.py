"""Lifecycle of an audio session owned by the desktop launcher."""

import asyncio
import contextlib
import logging
import time
from pathlib import Path

from ear_tuner.application_service import (
    AudioRoutingControl,
    BackendControl,
    EarTunerCoordinator,
    SettingsStore,
)


class DesktopAudioSession(EarTunerCoordinator):
    _initial_profile = {"left_level": 1, "right_level": 1}

    def __init__(
        self,
        settings: SettingsStore,
        logger: logging.Logger,
        routing: AudioRoutingControl,
        backend: BackendControl,
        *,
        at_login: bool = False,
        log_path: Path | None = None,
    ):
        super().__init__(settings, logger, routing, backend)
        self._at_login = at_login
        self._log_path = log_path
        self._monitor: asyncio.Task[None] | None = None
        self._stop_failed = False

    async def restore(self) -> None:
        hint = f" See {self._log_path}" if self._log_path else ""
        started = await self.start(retry_on_failure=self._at_login)
        if not started and not self._at_login:
            raise RuntimeError(f"Audio startup failed.{hint}")
        if started and not await self._audio_routing.output_ready():
            if not self._at_login:
                raise RuntimeError(f"Settings restore failed.{hint}")
            self._reapply_pending = True
        self._monitor = asyncio.create_task(self._monitor_audio())
        self._monitor.add_done_callback(self._monitor_finished)

    def _monitor_finished(self, task: asyncio.Task[None]) -> None:
        if not task.cancelled() and (error := task.exception()) is not None:
            logging.getLogger(__name__).error("Audio health monitor failed: %s", error)

    async def _monitor_audio(self) -> None:
        while True:
            # Wall time includes suspend on systems where the event loop clock does not.
            before = time.time()
            await asyncio.sleep(2)
            try:
                await self.health_check(resumed=time.time() - before >= 5)
            except (OSError, asyncio.TimeoutError) as error:
                self._logger.warning("Audio health check failed; will retry: %s", error)

    async def audio_state(self) -> str:
        if self._stopped:
            return "unavailable" if self._stop_failed else "stopped"
        if self._monitor and self._monitor.done():
            return "unavailable"
        if self._reapply_pending or self._output_missing:
            return "reconnecting"
        return "enabled" if (await self.get_ear_tuner())["enabled"] else "bypassed"

    async def stop(self) -> bool:
        try:
            if self._monitor:
                self._monitor.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await self._monitor
        finally:
            stopped = await super().stop()
        return stopped

    async def stop_audio(self) -> bool:
        stopped = await super().stop()
        self._stop_failed = not stopped
        return stopped
