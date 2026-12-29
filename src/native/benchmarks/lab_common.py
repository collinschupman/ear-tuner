"""Shared inputs and float32 transport for the optional offline DSP studies."""

import csv
import subprocess
from pathlib import Path

import numpy as np
from scipy.signal import lfilter


def native(probe: Path, samples: np.ndarray, *args: object) -> tuple[np.ndarray, float]:
    result = subprocess.run(
        [str(probe.resolve()), *map(str, args)],
        input=np.ascontiguousarray(samples, dtype=np.float32).tobytes(),
        capture_output=True,
    )
    if result.returncode:
        raise RuntimeError(f"native probe failed: {result.stderr.decode().strip()}")
    values = np.frombuffer(result.stdout, dtype=np.float32)
    ns = float(result.stderr)
    if not np.isfinite(values).all() or not np.isfinite(ns) or ns <= 0:
        raise ValueError("invalid samples or timing from the native probe")
    return values, ns


def save(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))


def fade_edges(stereo: np.ndarray, rate: int) -> None:
    n = round(0.01 * rate)
    fade = np.hanning(2 * n)[:n, None]
    stereo[:n] *= fade
    stereo[-n:] *= fade[::-1]


def game_bed(rng: np.random.Generator, rate: int, seconds: float) -> np.ndarray:
    """Original stereo ambience, pitched chords and short UI-like transients."""
    t = np.arange(round(rate * seconds)) / rate
    noise = rng.standard_normal((len(t), 2))
    wind = lfilter(
        [1], [1, -np.exp(-2 * np.pi * rng.uniform(80, 900) / rate)], noise, axis=0
    )
    bed = wind / rms(wind)
    pitch = rng.uniform(70, 220)
    for ratio in (1, 1.5, 2, 2.5, 3):
        phase = 2 * np.pi * pitch * ratio * t + rng.uniform(0, 2 * np.pi)
        pulse = 0.5 + 0.5 * np.cos(2 * np.pi * rng.uniform(1, 5) * t)
        bed += np.outer(np.sin(phase) * pulse, rng.uniform(0.1, 1.8, 2))
    for _ in range(rng.integers(1, 5)):
        start = int(rng.uniform(0, seconds - 0.12) * rate)
        local = t[: round(0.12 * rate)]
        ping = np.sin(2 * np.pi * rng.uniform(500, 4500) * local)
        strike = (ping + 0.3 * rng.standard_normal(len(local))) * np.exp(-45 * local)
        bed[start : start + len(local)] += np.outer(strike, rng.uniform(1, 7, 2))
    return bed / rms(bed)
