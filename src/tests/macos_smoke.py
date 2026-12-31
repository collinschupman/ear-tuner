"""Mac desktop acceptance checks. Only --live uses playback or system audio."""

import argparse
import asyncio
import fcntl
import logging
import math
import os
import signal
import subprocess
import sys
import tempfile
import wave
from array import array
from pathlib import Path

from ear_tuner.desktop_options import DesktopOptions
from ear_tuner.desktop_server import _menu_action, desktop_root, run_desktop_server
from ear_tuner.macos_desktop import MacOSDesktopPlugin
from ear_tuner.macos_service import MacOSAudioService
from ear_tuner.settings import DEFAULT_EAR_TUNER, SettingsManager

LOGGER = logging.getLogger("macos-smoke")


async def check_host_exit(executable: Path) -> None:
    # Only the disposable host inherits the pipe writer. No device is opened.
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb") as reader, os.fdopen(write_fd, "wb") as writer:
        host = await asyncio.create_subprocess_exec(
            sys.executable,
            "-c",
            "import time; time.sleep(10)",
            pass_fds=(writer.fileno(),),
        )
        writer.close()
        try:
            helper = await asyncio.create_subprocess_exec(
                executable, "--check-host", stdin=reader, stdout=asyncio.subprocess.PIPE
            )
            try:
                if (
                    not helper.stdout
                    or await asyncio.wait_for(helper.stdout.readline(), 3)
                    != b"Watching desktop host\n"
                ):
                    raise RuntimeError("Native host watcher did not start")
                await asyncio.sleep(0.2)
                if helper.returncode is not None:
                    raise RuntimeError("Audio helper exited while host was alive")
                host.kill()
                await host.wait()
                output, _ = await asyncio.wait_for(helper.communicate(), 3)
                if helper.returncode != 0 or output != b"Desktop host exited\n":
                    raise RuntimeError("Audio helper did not exit on host loss")
            finally:
                if helper.returncode is None:
                    helper.kill()
                    await helper.wait()
        finally:
            if host.returncode is None:
                host.kill()
                await host.wait()
    print("PASS: native helper exited after a simulated desktop host crash")


def check_window(root: Path, work: Path, settings: SettingsManager) -> None:
    # Deliberately never give the offline test a runnable audio executable.
    audio = MacOSAudioService(work / "forbidden", work / "unexpected.log", LOGGER)
    options = DesktopOptions(work, background_by_default=True)
    options.executable = None
    run_desktop_server(
        str(root),
        lambda: MacOSDesktopPlugin(settings, audio, LOGGER, native_window=True),
        port=0,
        window_command=(str(root / "tmp/gui/desktop"), "--smoke"),
        options=options,
    )
    settings.read()
    if audio.log_path.exists() or not settings.getSetting("ear_tuner")["enabled"]:
        raise RuntimeError(
            "Cold launch tried to capture or overwrote the saved profile"
        )
    if DesktopOptions(work, background_by_default=True).background:
        raise RuntimeError("The menu did not persist quit-on-close")
    print("PASS: saved-on cold start stayed off; menu hide/reopen and close")


def make_tone(path: Path, seconds: int = 1) -> None:
    rate = 48000
    frames = rate * seconds
    samples = array("h")
    for i in range(frames):
        fade = min(i, frames - i - 1, 960) / 960
        sample = round(327 * fade * math.sin(2 * math.pi * 440 * i / rate))
        samples.extend((sample, sample))
    with wave.open(str(path), "wb") as output:
        output.setparams((2, 2, rate, 0, "NONE", ""))
        output.writeframes(samples.tobytes())


async def play(tone: Path) -> None:
    await asyncio.to_thread(
        subprocess.run, ["/usr/bin/afplay", tone], check=True, timeout=6
    )


async def start_transition_tone(tone: Path) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec("/usr/bin/afplay", str(tone))


async def transition_pause() -> None:
    await asyncio.sleep(2)


async def check_transition(
    audio: MacOSAudioService, settings: SettingsManager, tone: Path
) -> None:
    plugin = MacOSDesktopPlugin(settings, audio, LOGGER, native_window=True)
    options = DesktopOptions(tone.parent, background_by_default=True)
    options.executable = None
    player = None
    try:
        await plugin.restore()
        if (await plugin.get_ear_tuner())["enabled"] or audio._process is not None:
            raise RuntimeError(
                "Capture was not off at the start of the transition test"
            )
        player = await start_transition_tone(tone)
        LOGGER.info("Listen to the continuous tone; transitions begin in two seconds.")
        for action, expected in (
            ("enable", "enabled"),
            ("bypass", "stopped"),
            ("enable", "enabled"),
            ("bypass", "stopped"),
        ):
            await transition_pause()
            if player.returncode is not None:
                raise RuntimeError("The test tone ended before all transitions")
            LOGGER.info("%s requested", "Disable" if action == "bypass" else "Enable")
            started = asyncio.get_running_loop().time()
            state = await _menu_action(plugin, options, action)
            elapsed = (asyncio.get_running_loop().time() - started) * 1000
            if state["audio"] != expected:
                raise RuntimeError(f"Expected {expected}, got {state['audio']}")
            if (audio._process is not None) != (expected == "enabled"):
                raise RuntimeError(f"Capture process does not match {expected}")
            if player.returncode is not None:
                raise RuntimeError("The test tone ended during a transition")
            LOGGER.info("%s confirmed in %.0f ms", expected.capitalize(), elapsed)
        await transition_pause()
        if player.returncode is not None:
            raise RuntimeError(
                "The test tone ended before the final listening interval"
            )
        LOGGER.info(
            "Transitions complete. Timing is control latency, not measured audio dropout."
        )
    finally:
        try:
            if player is not None:
                if player.returncode is None:
                    try:
                        player.terminate()
                    except ProcessLookupError:
                        pass
                try:
                    await asyncio.wait_for(player.wait(), timeout=5)
                except asyncio.TimeoutError:
                    try:
                        player.kill()
                    except ProcessLookupError:
                        pass
                    await player.wait()
                    raise RuntimeError("The test tone did not stop after termination")
        finally:
            if not await plugin.stop():
                raise RuntimeError("Quit failed to stop the owned child")


def request_switch() -> None:
    LOGGER.info("Switch the Mac default stereo output now (30 seconds).")


async def measure(audio: MacOSAudioService, tone: Path, counter: str) -> None:
    child = audio._process
    if child is None or not await audio.output_ready():
        raise RuntimeError("No ready Core Audio child")
    before = await asyncio.to_thread(audio._read_diagnostics)
    await play(tone)
    after = await asyncio.to_thread(audio._read_diagnostics)
    counts = []
    for snapshot in (before, after):
        if (
            snapshot.get("pid") != child.pid
            or snapshot.get("session") != audio._session
            or snapshot.get("audio_ready") is not True
            or snapshot.get("output_uid") != before.get("output_uid")
        ):
            raise RuntimeError("Audio session changed or stalled during the tone")
        count = snapshot.get(counter)
        if not isinstance(count, int):
            raise RuntimeError(
                "Missing live probe counters; run pnpm run test:macos first"
            )
        counts.append(count)
    frames = counts[1] - counts[0]
    rate = after.get("sample_rate")
    if not isinstance(rate, (int, float)) or not 8000 <= rate <= 192000:
        raise RuntimeError("Invalid Core Audio sample rate")
    if frames < rate / 4:
        raise RuntimeError(f"Insufficient {counter}: {frames} at {rate} Hz")
    LOGGER.info("PASS: %d %s at %s Hz", frames, counter, rate)


async def check_audio(
    audio: MacOSAudioService, settings: SettingsManager, tone: Path, switch_output: bool
) -> None:
    plugin = MacOSDesktopPlugin(settings, audio, LOGGER, native_window=True)
    options = DesktopOptions(tone.parent, background_by_default=True)
    options.executable = None
    try:
        await plugin.restore()
        off = await plugin.get_ear_tuner()
        dry = {**off, "left_mode": 0, "right_mode": 0}
        if off["enabled"] or not await plugin.set_ear_tuner({**dry, "expected": off}):
            raise RuntimeError("Cannot edit the profile while off")
        if audio._process is not None:
            raise RuntimeError("Offline tuning started capture")
        LOGGER.info(
            "Off: playing reference. Allow system audio access if prompted next."
        )
        await play(tone)
        await _menu_action(plugin, options, "enable")
        await measure(audio, tone, "dry_frames")
        on = await plugin.get_ear_tuner()
        strong = {**on, "left_mode": 4, "left_level": 3, "separate_channels": False}
        if not await plugin.set_ear_tuner({**strong, "expected": on}):
            raise RuntimeError("Could not apply Strong Quiet Sounds")
        await measure(audio, tone, "boosted_frames")
        if switch_output:
            original = await audio.current_output()
            if not original:
                raise RuntimeError("No initial output")
            request_switch()
            deadline = asyncio.get_running_loop().time() + 30
            while asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.25)
                current = await audio.current_output()
                if (
                    current
                    and current != original
                    and await plugin.audio_state() == "enabled"
                ):
                    break
            else:
                raise RuntimeError("No confirmed handoff to a different output")
            await measure(audio, tone, "boosted_frames")
        await plugin.health_check(resumed=True)
        await measure(audio, tone, "boosted_frames")
        child = audio._process
        if child is None or not await plugin.set_ear_tuner(
            {**strong, "enabled": False, "expected": strong}
        ):
            raise RuntimeError("Could not release capture")
        await plugin.health_check(resumed=True)
        if child.returncode != 0 or audio._process is not None:
            raise RuntimeError("Disable or simulated wake left capture running")
        LOGGER.info("Off again: playing reference.")
        await play(tone)
        await _menu_action(plugin, options, "enable")
        await measure(audio, tone, "boosted_frames")
        child = audio._process
    finally:
        if not await plugin.stop():
            raise RuntimeError("Quit failed to stop the owned child")
    if child is None or child.returncode != 0 or audio._process is not None:
        raise RuntimeError("Quit did not release the active backend cleanly")
    if "failed (Core Audio status" in audio.log_path.read_text():
        raise RuntimeError("Core Audio reported a cleanup failure")
    LOGGER.info("PASS: disable, simulated wake, re-enable with saved tuning and quit")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--live",
        action="store_true",
        help="Capture system audio and play quiet test tones",
    )
    parser.add_argument(
        "--switch-output",
        action="store_true",
        help="Wait for a manual default output change",
    )
    parser.add_argument(
        "--transition",
        action="store_true",
        help="Play a continuous tone across enable and disable for listening",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if sys.platform != "darwin" or (
        (args.switch_output or args.transition) and not args.live
    ):
        parser.error("Requires macOS; --switch-output and --transition require --live")
    if args.switch_output and args.transition:
        parser.error("--switch-output and --transition are separate checks")
    root = desktop_root()
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        settings = SettingsManager("settings", directory)
        settings.setSetting("ear_tuner", {**DEFAULT_EAR_TUNER, "enabled": True})
        if not args.live:
            asyncio.run(check_host_exit(root / "native/build-current/ear_tuner_macos"))
            check_window(root, work, settings)
            return
        data = Path.home() / "Library/Application Support/Ear Tuner"
        data.mkdir(parents=True, exist_ok=True)
        with (data / "desktop.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                parser.error("Quit Ear Tuner before running the live check")
            audio = MacOSAudioService(
                root / "native/build-current/ear_tuner_macos",
                work / "native.log",
                LOGGER,
            )
            tone = work / "reference.wav"
            make_tone(tone, seconds=90 if args.transition else 1)
            os.environ["EAR_TUNER_MACOS_PROBE"] = "1"
            signal.signal(signal.SIGTERM, signal.default_int_handler)
            try:
                if args.transition:
                    asyncio.run(check_transition(audio, settings, tone))
                else:
                    asyncio.run(check_audio(audio, settings, tone, args.switch_output))
            finally:
                if audio.log_path.exists():
                    print(audio.log_path.read_text(), file=sys.stderr)


if __name__ == "__main__":
    main()
