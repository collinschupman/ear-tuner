"""Compare crossover magnitude, phase, switching and cost at 48 kHz."""

import argparse
import subprocess
from pathlib import Path

import numpy as np
from matplotlib import pyplot as plt
from voices_study import RATE, WINDOW, amplitude, burst_trial, db, paired_render, render


def expected_lr4(hz):
    # Bilinear-warped LR4 magnitude. With compensation all four bands share phase.
    low = [
        1 / (1 + (np.tan(np.pi * hz / RATE) / np.tan(np.pi * f / RATE)) ** 4)
        for f in (250, 1000, 4000)
    ]
    a, b, c = low
    return a + (1 - a) * (
        b * 10 ** (5.25 / 20) + (1 - b) * (c * 10 ** (10.5 / 20) + 1 - c)
    )


def expected_bilinear(hz, parallel):
    s = 1j * np.tan(np.pi * hz / RATE)
    a, b, c = [1 / (1 + s / np.tan(np.pi * f / RATE)) for f in (250, 1000, 4000)]
    mid = b - a if parallel else (1 - a) * b
    upper = c - b if parallel else (1 - a) * (1 - b) * c
    return 1 + mid * (10 ** (5.25 / 20) - 1) + upper * (10 ** (10.5 / 20) - 1)


def compare(probe, axes, design):
    name = design.upper() if design == "lr4" else design.title()
    impulse = np.zeros(RATE)
    impulse[0] = 0.005
    hz = np.arange(20, 20001)
    for level in (0, 3):
        wet = render(probe, impulse, level, design=design)
        h = np.fft.rfft(wet)[hz] / impulse[0]
        if level == 0:
            np.testing.assert_allclose(db(abs(h)), 0, atol=0.001)
            if design != "lr4":
                np.testing.assert_allclose(wet, impulse, atol=1e-8)
            midpoint = db(abs((1 + h) / 2))
            axes[1].semilogx(hz, midpoint, label=name)
            print(
                name,
                "unity midpoint minimum (dB)",
                midpoint.min(),
                "at",
                hz[midpoint.argmin()],
                "Hz",
            )
    gain = db(abs(h))
    if design == "lr4":
        np.testing.assert_allclose(gain, db(expected_lr4(hz)), atol=0.005)
    elif design != "current":
        np.testing.assert_allclose(
            h, expected_bilinear(hz, design == "parallel"), atol=0.001
        )
    phase = np.rad2deg(np.unwrap(np.angle(h)))
    print(
        name,
        "min/max phase",
        phase.min(),
        phase.max(),
        "minimum mid-fade gain",
        db(abs((1 + h) / 2)).min(),
    )
    axes[3].semilogx(hz, phase, label=name)
    axes[0].semilogx(hz, gain, label=name)
    for f in (1000, 2000, 4000, 16000):
        dry = 0.01 * np.sin(2 * np.pi * f * np.arange(RATE) / RATE)
        wet = render(probe, dry, 3, design=design)
        measured = db(amplitude(wet[-WINDOW:], f, WINDOW)[0] / 0.01)
        np.testing.assert_allclose(measured, gain[f - hz[0]], atol=0.005)
        print(name, f, "Hz", measured, "dB")
        if f == 1000:
            count = RATE // 50
            mix = np.arange(1, count + 1) / count
            references = {name: dry}
            if design == "lr4":
                references["LR4 · phase matched"] = render(probe, dry, 0, design=design)
            for label, reference in references.items():
                fade = reference[-count:] + mix * (wet[-count:] - reference[-count:])
                rms = np.sqrt(np.mean(fade.reshape(20, -1) ** 2, axis=1))
                change = db(rms / (0.01 / np.sqrt(2)))
                if reference is not dry and change.min() < -0.01:
                    raise ValueError("Unexpected dip with phase-matched reference")
                axes[2].plot(
                    np.arange(20) + 0.5,
                    change,
                    label=label,
                    linestyle="-" if reference is dry else "--",
                )
                print(label, "minimum 1 ms RMS during fade (dB)", change.min())
    _, _, quiet, bass = burst_trial()
    paired = paired_render(probe, bass, quiet, 3, design=design)
    levels = db(amplitude(paired, 2000, WINDOW) / 0.01)
    print(name, "bass loss (dB)", levels[90:100].mean() - levels[100:].min())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    probe = args.probe.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(4, 1, figsize=(9, 13), layout="constrained")
    for design in ("current", "bilinear", "parallel", "lr4"):
        compare(probe, axes, design)
    axes[3].set(
        title="Voices / Strong · unwrapped phase",
        ylabel="Phase (degrees)",
        xlabel="Frequency (Hz)",
    )
    axes[0].set(
        title="Voices / Strong · low-level gain",
        ylabel="Gain (dB)",
        xlabel="Frequency (Hz)",
    )
    axes[1].set(
        title="Equal dry and wet mix · all boosts zero",
        ylabel="Gain (dB)",
        xlabel="Frequency (Hz)",
    )
    axes[2].set(
        title="1 kHz · bypass to settled Voices / Strong",
        ylabel="Level vs dry (dB)",
        xlabel="Fade time (ms)",
    )
    for axis in axes:
        axis.grid(alpha=0.25)
        axis.legend(loc="best", ncol=2)
    fig.savefig(args.output / "crossovers.png", dpi=150)
    timings = subprocess.check_output([probe, "--bench"], text=True)
    (args.output / "timings.csv").write_text(
        "one_pole_us,bilinear_us,parallel_us,lr4_us\n" + timings
    )
    print(
        "Median us/stereo block (current, bilinear, parallel, LR4):",
        np.median(np.loadtxt(timings.splitlines(), delimiter=","), axis=0),
    )
