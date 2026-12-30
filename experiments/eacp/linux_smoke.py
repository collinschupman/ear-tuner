"""Run on an isolated CI PipeWire daemon, not a user's audio session."""

import asyncio
import os
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ear_tuner.desktop_options import DesktopOptions
from ear_tuner.desktop_server import run_desktop_server
from ear_tuner.linux_desktop import LinuxAudioService, LinuxDesktopPlugin, logger
from ear_tuner.settings import SettingsManager, write_atomic


async def disposable_host(root: Path, runtime: Path) -> None:
    audio = LinuxAudioService(root, runtime)
    if not await audio.execute("start") or audio.child is None:
        raise RuntimeError("Could not start the host-loss probe")
    write_atomic(runtime / "helper.pid", str(audio.child.pid).encode())
    await asyncio.Event().wait()


def check_host_exit(runtime: Path) -> None:
    ready = runtime / "helper.pid"
    with subprocess.Popen([sys.executable, __file__, "--host", str(runtime)]) as host:
        try:
            deadline = time.monotonic() + 20
            while not ready.exists():
                if host.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Host-loss probe failed to become ready")
                time.sleep(0.05)
            helper = os.pidfd_open(int(ready.read_text()))
        finally:
            host.kill()
    try:
        if not select.select([helper], [], [], 5)[0]:
            signal.pidfd_send_signal(helper, signal.SIGKILL)
            raise RuntimeError("PipeWire helper survived the desktop host")
        if (runtime / "ear-tuner/control.sock").exists():
            raise RuntimeError("Host loss left the control socket behind")
    finally:
        os.close(helper)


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
        await plugin.health_check(resumed=True)
        if first.returncode is None or audio.child is not None:
            raise RuntimeError("Health check restarted stopped audio")
        if not await plugin.set_audio_service(True):
            raise RuntimeError("Could not resume audio")
        resumed = audio.child
        if resumed is None:
            raise RuntimeError("Missing resumed backend")
        await plugin.health_check(resumed=True)
        if audio.child is not resumed or not await audio.is_healthy():
            raise RuntimeError("Wake interrupted a healthy PipeWire session")
        resumed.terminate()
        await asyncio.wait_for(resumed.wait(), 5)
        await plugin.health_check()
        if audio.child is resumed or not await audio.is_healthy():
            raise RuntimeError("Backend did not recover")
    finally:
        await plugin.stop()


root = Path(__file__).resolve().parents[2]
if sys.argv[1:2] == ["--host"]:
    asyncio.run(disposable_host(root, Path(sys.argv[2])))
    raise SystemExit(1)

with tempfile.TemporaryDirectory() as directory:
    runtime = Path(directory)
    check_host_exit(runtime)
    audio = LinuxAudioService(root, runtime)
    settings = SettingsManager("settings", directory)
    asyncio.run(exercise_lifecycle(root, runtime, settings))
    plugin = LinuxDesktopPlugin(settings, logger, audio, audio)
    options = DesktopOptions(runtime)
    options.set_background(True)
    os.environ["EAR_TUNER_SMOKE_REQUIRE_TRAY"] = "1"
    with subprocess.Popen(["stalonetray"]) as tray:
        try:
            run_desktop_server(
                str(root),
                lambda: plugin,
                port=0,
                window_command=(str(root / "tmp/gui/desktop"), "--smoke"),
                options=options,
            )
        finally:
            tray.terminate()
    if options.background:
        raise RuntimeError("Desktop menu did not confirm the change")
    if audio.child is not None or (runtime / "ear-tuner/control.sock").exists():
        raise RuntimeError("Closing the window did not clean up the PipeWire backend")
