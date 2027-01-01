"""Measure the recombined Voices output, not just individual band gains."""

import argparse
import subprocess
from pathlib import Path

import numpy as np
from matplotlib import pyplot as plt

RATE = 48000
WINDOW = RATE // 100
NAMES = ("Unity", "Weak", "Medium", "Strong")


def render(probe, signal, level, *, design="current"):
    result = subprocess.run(
        [probe, str(level)] + ([] if design == "current" else ["--" + design]),
        input=signal.astype("=f4").tobytes(),
        stdout=subprocess.PIPE,
        check=True,
    )
    return np.frombuffer(result.stdout, dtype="=f4").reshape(signal.shape).astype(float)


def amplitude(signal, hz, size):
    # Each analysis window contains an integer number of cycles.
    if hz * size % RATE:
        raise ValueError("Non-coherent frequency")
    reference = np.exp(-2j * np.pi * hz * np.arange(size) / RATE)
    return 2 * np.abs(signal.reshape(-1, size) @ reference) / size


def db(ratio):
    return 20 * np.log10(ratio)


def response(probe, axis, output):
    time = np.arange(RATE) / RATE
    frequencies = np.unique(
        np.r_[5 * np.round(np.geomspace(40, 16000, 49) / 5), 250, 1000, 2000, 4000]
    )
    rows = []
    for level in (-40, -16, -12):
        gain = []
        for hz in frequencies:
            peak = 10 ** (level / 20)
            signal = peak * np.sin(2 * np.pi * hz * time)
            wet = render(probe, signal, 3)
            value = db(amplitude(wet[-RATE // 5 :], hz, RATE // 5)[0] / peak)
            gain.append(value)
            rows.append((hz, level, value))
        axis.semilogx(frequencies, gain, label=f"{level} dBFS")
    for hz in (250, 1000, 4000):
        axis.axvline(hz, color="grey", linestyle=":", alpha=0.6)
    axis.set(
        title="Voices / Strong · settled gain",
        xlabel="Frequency (Hz)",
        ylabel="Gain (dB)",
    )
    np.savetxt(
        output / "response.csv",
        rows,
        delimiter=",",
        header="hz,input_dbfs,gain_db",
        comments="",
    )


def paired_render(probe, bass, quiet, level, *, design="current"):
    # Reverse only the probe tone. Cancel bass-only leakage, retain interactions.
    return (
        render(probe, bass + quiet, level, design=design)
        - render(probe, bass - quiet, level, design=design)
    ) / 2


def burst_trial():
    time = np.arange(2 * RATE) / RATE
    tone = np.sin(2 * np.pi * 2000 * time)
    quiet = 0.01 * tone
    # 200 ms burst starting at 1 s, including 10 ms raised-cosine edges.
    edge = np.clip(np.minimum(time - 1, 1.2 - time) / 0.01, 0, 1)
    burst = np.sin(np.pi * edge / 2) ** 2
    bass = 10 ** (-6 / 20) * burst * np.sin(2 * np.pi * 100 * time)
    return time, tone, quiet, bass


def dynamics(probe, axes, output):
    time, tone, quiet, bass = burst_trial()
    stepped = quiet.copy()
    stepped[RATE : RATE * 6 // 5] = 10 ** (-12 / 20) * tone[RATE : RATE * 6 // 5]
    centers = np.arange(200) * 10 - 995
    data = [centers]
    headers = ["window_center_ms"]
    for level, name in enumerate(NAMES):
        paired = paired_render(probe, bass, quiet, level)
        if level == 3:
            for phase in (np.pi / 4, np.pi / 2, 3 * np.pi / 4):
                shifted = 0.01 * np.sin(2 * np.pi * 2000 * time + phase)
                trial = paired_render(probe, bass, shifted, level)
                difference = db(
                    amplitude(trial, 2000, WINDOW) / amplitude(paired, 2000, WINDOW)
                )
                if np.max(np.abs(difference)) > 0.01:
                    raise ValueError(
                        "Strong interaction varies by over 0.01 dB with phase"
                    )
        step = render(probe, stepped, level)
        for axis, experiment, signal, dry in (
            (axes[0], "bass", paired, quiet),
            (axes[1], "step", step, stepped),
        ):
            gain = db(amplitude(signal, 2000, WINDOW) / amplitude(dry, 2000, WINDOW))
            change = gain - gain[90:100].mean()
            if not np.isfinite(change).all() or (
                level == 0 and np.max(np.abs(gain)) > 0.001
            ):
                raise ValueError("Invalid measurement or failed unity control")
            outside = np.flatnonzero(np.abs(change[120:]) > 0.1)
            if outside.size and outside[-1] == len(change[120:]) - 1:
                raise ValueError("Extend the recovery observation")
            recovery = 10 * (outside[-1] + 1) if outside.size else 0
            print(
                f"{experiment} {name}: baseline {gain[90:100].mean():.3f} dB, "
                f"max loss {-change[100:].min():.3f} dB, recovery {recovery} ms"
            )
            data.append(gain)
            headers.append(f"{experiment}_{name.lower()}_gain_db")
            if level:
                axis.plot(centers, change, label=name)
    for axis, title in zip(
        axes, ("100 Hz burst over quiet 2 kHz", "2 kHz alone: -40 to -12 to -40 dBFS")
    ):
        axis.axvspan(0, 200, alpha=0.1, color="grey")
        axis.set(
            title=title,
            xlabel="Time from onset (ms)",
            ylabel="Gain change (dB)",
            xlim=(-100, 850),
        )
    np.savetxt(
        output / "dynamics.csv",
        np.column_stack(data),
        delimiter=",",
        header=",".join(headers),
        comments="",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(3, 1, figsize=(8, 10), layout="constrained")
    dynamics(args.probe.resolve(), axes[1:], args.output)
    response(args.probe.resolve(), axes[0], args.output)
    for axis in axes:
        axis.legend(loc="lower right", ncol=3)
        axis.grid(alpha=0.2)
    fig.savefig(args.output / "voices.png", dpi=150)
