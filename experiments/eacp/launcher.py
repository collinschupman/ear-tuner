"""Entry point for portable desktop test builds."""

import subprocess
import sys
import tempfile
from pathlib import Path

from ear_tuner.desktop_options import DesktopOptions
from ear_tuner.desktop_server import desktop_root, run_desktop_server
from ear_tuner.settings import EarTunerSettings, normalize_ear_tuner

if sys.platform == "darwin":
    from ear_tuner.macos_desktop import main
elif sys.platform == "win32":
    from ear_tuner.windows_desktop import main
else:
    from ear_tuner.linux_desktop import main


class OfflinePreview:
    bilinear = (
        False
        if (desktop_root() / "native/build-current/ear_tuner_live").is_file()
        else None
    )
    requested = False
    on_demand = sys.platform == "darwin"

    async def set_bilinear(self, selected: bool) -> bool:
        self.bilinear = selected
        return True

    async def restore(self) -> None:
        pass

    async def stop(self) -> bool:
        return True

    async def get_ear_tuner(self) -> EarTunerSettings:
        self.requested = True
        return normalize_ear_tuner({})

    async def set_ear_tuner(self, value: dict[str, object]) -> bool:
        return False

    async def get_service_status(self) -> dict[str, bool]:
        return {"backend_running": False, "output_ready": False}

    async def audio_state(self) -> str:
        return "stopped" if self.on_demand else "bypassed"


def smoke() -> int:
    root = desktop_root()
    window = (
        root
        / "tmp/gui"
        / ("Release/desktop.exe" if sys.platform == "win32" else "desktop")
    )
    preview = OfflinePreview()
    with tempfile.TemporaryDirectory() as directory:
        options = DesktopOptions(
            Path(directory), background_by_default=preview.on_demand
        )
        if getattr(sys, "frozen", False) and options.executable is None:
            raise RuntimeError("Could not identify the packaged login entry point")
        options.executable = None
        if not preview.on_demand:
            options.set_background(True)
        run_desktop_server(
            str(root),
            lambda: preview,
            port=0,
            window_command=(str(window), "--smoke"),
            options=options,
        )
        if options.background:
            raise RuntimeError("The packaged UI did not confirm the menu change")
    if not preview.requested:
        raise RuntimeError("The packaged UI did not request settings")
    return 0


def choose_windows_devices() -> None:
    from ear_tuner.windows_service import list_devices

    backend = desktop_root() / "native/build-current/bin/Release/ear_tuner_windows.exe"
    devices = list_devices(backend)
    for option, direction, label in (
        ("--input", "capture", "VB-CABLE recording endpoint (CABLE Output)"),
        ("--output", "render", "physical headphones"),
    ):
        choices = [
            device
            for device in devices
            if device["direction"] == direction
            and device["virtual_cable"] == (direction == "capture")
        ]
        if not choices:
            raise RuntimeError(f"No {label} found. Check VB-CABLE and your headphones.")
        print(f"Select {label}:")
        for number, device in enumerate(choices, 1):
            print(f"{number}. {device['name']}")
        while True:
            choice = input("Device number: ").strip()
            if choice in {str(i) for i in range(1, len(choices) + 1)}:
                sys.argv.extend([option, choices[int(choice) - 1]["uid"]])
                break
    print(
        "After startup, set playback to CABLE Input. Restore headphones BEFORE closing Ear Tuner."
    )


def launch() -> int:
    if sys.argv[1:] == ["--smoke"]:
        return smoke()
    if sys.platform == "win32" and len(sys.argv) == 1:
        try:
            choose_windows_devices()
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
            print(error, file=sys.stderr)
            input("Press Enter to exit.")
            return 1
    if sys.platform in ("darwin", "win32"):
        sys.argv.append("--native-window")
    result = main()
    if result and sys.platform == "win32" and sys.stdin.isatty():
        input(
            "Ear Tuner could not keep running. If playback is set to CABLE Input, "
            "switch back to your headphones. Check the desktop log. Press Enter to exit."
        )
    if result and sys.platform == "darwin":
        subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                'display alert "Ear Tuner could not start or stopped unexpectedly" message "Check system audio capture permission and ~/Library/Logs/Ear Tuner/desktop.log."',
            ],
            check=True,
        )
    return result


if __name__ == "__main__":
    raise SystemExit(launch())
