"""Run on an isolated CI PipeWire daemon, not a user's audio session."""

import asyncio
import tempfile
from pathlib import Path

from ear_tuner.desktop_server import run_desktop_server
from ear_tuner.linux_desktop import LinuxAudioService, LinuxDesktopPlugin, logger
from ear_tuner.settings import SettingsManager


async def exercise_lifecycle(
    root: Path, runtime: Path, settings: SettingsManager
) -> None:
    audio = LinuxAudioService(root, runtime)
    plugin = LinuxDesktopPlugin(settings, logger, audio, audio)
    try:
        await plugin.restore()
        first = audio.child
        if first is None or not await plugin.set_audio_service(False):
            raise RuntimeError("Could not stop audio")
        await plugin.health_check()
        if first.returncode is None or audio.child is not None:
            raise RuntimeError("Health check restarted stopped audio")
        if not await plugin.set_audio_service(True):
            raise RuntimeError("Could not resume audio")
        resumed = audio.child
        if resumed is None:
            raise RuntimeError("Missing resumed backend")
        resumed.terminate()
        await asyncio.wait_for(resumed.wait(), 5)
        await plugin.health_check()
        if audio.child is resumed or not await audio.is_healthy():
            raise RuntimeError("Backend did not recover")
    finally:
        await plugin.stop()


root = Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory() as directory:
    runtime = Path(directory)
    audio = LinuxAudioService(root, runtime)
    settings = SettingsManager("settings", directory)
    asyncio.run(exercise_lifecycle(root, runtime, settings))
    plugin = LinuxDesktopPlugin(settings, logger, audio, audio)
    run_desktop_server(
        str(root),
        lambda: plugin,
        port=0,
        window_command=(str(root / "tmp/gui/desktop"), "--smoke"),
    )
    if audio.child is not None or (runtime / "ear-tuner/control.sock").exists():
        raise RuntimeError("Closing the window did not clean up the PipeWire backend")
