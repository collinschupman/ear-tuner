"""Render a local stereo loop for the Mac filter-test window, without capture."""

import argparse
import json
import math
import subprocess
import wave
from pathlib import Path

import numpy as np

RATE = 48000


def loudness(samples):
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-f",
            "f32le",
            "-ar",
            str(RATE),
            "-ac",
            "2",
            "-i",
            "pipe:0",
            "-af",
            "loudnorm=print_format=json",
            "-f",
            "null",
            "-",
        ],
        input=samples.astype("<f4").tobytes(),
        stderr=subprocess.PIPE,
    )
    log = result.stderr.decode()
    if result.returncode:
        raise RuntimeError(log)
    value, _ = json.JSONDecoder().raw_decode(log[log.rindex("{") :])
    level = float(value["input_i"])
    if not math.isfinite(level):
        raise ValueError("Choose a clip with measurable audio")
    return level


def render(probe, source, start, output):
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-ss",
            str(start),
            "-i",
            source,
            "-t",
            "12",
            "-vn",
            "-ac",
            "2",
            "-ar",
            str(RATE),
            "-f",
            "f32le",
            "pipe:1",
        ]
    )
    stereo = np.frombuffer(raw, "<f4").reshape(-1, 2)
    if len(stereo) < RATE or not np.isfinite(stereo).all():
        raise ValueError("Choose at least one second of finite stereo audio")
    clips = {}
    for name in ("current", "bilinear"):
        channels = []
        for channel in stereo.T:
            wet = subprocess.check_output(
                [probe, "--listen-" + name], input=channel.tobytes()
            )
            channels.append(np.frombuffer(wet, "<f4"))
        clip = np.column_stack(channels)
        if clip.shape != stereo.shape or not np.isfinite(clip).all():
            raise ValueError(f"Invalid {name} render")
        fade = np.linspace(0, 1, RATE // 50)[:, None]
        clip[: len(fade)] *= fade
        clip[-len(fade) :] *= fade[::-1]
        clips[name] = clip
    levels = {name: loudness(clip) for name, clip in clips.items()}
    target = min(-26, min(levels.values()) - 6)
    output.mkdir(parents=True, exist_ok=True)
    for name, clip in clips.items():
        pcm = np.rint(clip * 10 ** ((target - levels[name]) / 20) * 32767).astype("<i2")
        measured = loudness(pcm / 32768)
        if abs(measured - target) > 0.05:
            raise ValueError(
                f"{name} loudness {measured} LUFS differs from {target} LUFS"
            )
        with wave.open(str(output / f"{name}.wav"), "wb") as wav:
            wav.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
            wav.writeframes(pcm.tobytes())
        print(f"{name}: {len(pcm)} frames, {measured:.2f} LUFS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", type=float, default=0)
    args = parser.parse_args()
    render(args.probe.resolve(), args.source.resolve(), args.start, args.output)
