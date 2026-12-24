"""Run on an isolated CI PipeWire daemon, not a user's audio session."""

import tempfile
from pathlib import Path

from ear_tuner.desktop_server import run_desktop_server
from ear_tuner.linux_desktop import LinuxAudioService, LinuxDesktopPlugin, logger
from ear_tuner.settings import SettingsManager

root = Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory() as directory:
    runtime = Path(directory)
    audio = LinuxAudioService(root, runtime)
    settings = SettingsManager("settings", directory)
    plugin = LinuxDesktopPlugin(settings, logger, audio, audio)
    run_desktop_server(
        str(root),
        lambda: plugin,
        port=0,
        window_command=(str(root / "tmp/gui/desktop"), "--smoke"),
    )
    if audio.child is not None or (runtime / "ear-tuner/control.sock").exists():
        raise RuntimeError("Closing the window did not clean up the PipeWire backend")
