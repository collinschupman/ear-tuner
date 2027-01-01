"""Compare recovery and gain movement with a fixed Voices crossover."""

import argparse
import csv
import sys
from pathlib import Path

import numpy as np
from voices_study import RATE, WINDOW, amplitude, db, paired_render, render

DESIGNS = ("current", "fast", "adaptive")


def background_rise(probe, design):
    t = np.arange(4 * RATE) / RATE
    mask = (np.arange(len(t)) // (RATE // 10) % 2 == 0) & (t >= 1) & (t < 3)
    quiet = 0.01 * np.sin(2 * np.pi * 1800 * t)
    loud = 10 ** (-12 / 20) * np.sin(2 * np.pi * 2000 * t) * mask
    wet = paired_render(probe, loud, quiet, 3, design=design)
    gain = db(amplitude(wet, 1800, WINDOW) / 0.01)
    if not np.isfinite(gain).all():
        raise ValueError("Invalid background gain")
    return np.mean([gain[i + 9] - gain[i + 1] for i in (230, 250, 270)])


def trial(probe, design, strength, hz, loud_ms, repeats, peak_db):
    width = loud_ms // 10
    starts = 100 + np.arange(repeats) * (width + 10)
    end = starts[-1] + width
    t = np.arange((end + 100) * WINDOW) / RATE
    signal = 0.01 * np.sin(2 * np.pi * hz * t)
    for start in starts:
        signal[start * WINDOW : (start + width) * WINDOW] *= 10 ** ((peak_db + 40) / 20)
    wet = render(probe, signal, strength, design=design)
    gain = db(amplitude(wet, hz, WINDOW) / amplitude(signal, hz, WINDOW))
    if not np.isfinite(gain).all() or (strength == 0 and abs(gain).max() > 0.001):
        raise ValueError("Non-finite gain or failed unity control")
    baseline = gain[90:100].mean()
    loss = baseline - gain[end:]
    outside = np.flatnonzero(abs(loss) > 0.1)
    if outside.size and outside[-1] == len(loss) - 1:
        raise ValueError("Recovery window too short")
    recovery = 10 * (outside[-1] + 1) if outside.size else 0
    # Skip the first 10 ms after each step to exclude crossover ringing.
    rises = [gain[i + 9] - gain[i + 1] for i in starts[-4:-1] + width]
    return baseline, recovery, loss[5], np.mean(rises) if rises else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    args = parser.parse_args()
    for design in DESIGNS:
        rise = background_rise(args.probe.resolve(), design)
        print(f"{design}: 1.8 kHz background rise {rise:.3f} dB", file=sys.stderr)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(
        (
            "strength",
            "hz",
            "peak_dbfs",
            "burst_ms",
            "count",
            "design",
            "quiet_gain_db",
            "recovery_ms",
            "loss_55ms_db",
            "gap_rise_db",
        )
    )
    for level in range(4):
        for hz in (1000, 2000, 4000):
            for peak in (-16, -12):
                for duration, count in ((20, 1), (200, 1), (1000, 1), (100, 10)):
                    reference = None
                    for design in DESIGNS:
                        metrics = trial(
                            args.probe.resolve(),
                            design,
                            level,
                            hz,
                            duration,
                            count,
                            peak,
                        )
                        if reference is None:
                            reference = metrics[0]
                        # Different float smoothing rates leave slightly different
                        # rounding residuals at steady state.
                        if abs(metrics[0] - reference) > 0.002:
                            raise ValueError("Mismatched quiet reference gain")
                        writer.writerow(
                            [level, hz, peak, duration, count, design]
                            + [
                                round(float(x), 4) if x is not None else ""
                                for x in metrics
                            ]
                        )


if __name__ == "__main__":
    main()
