"""Compare quiet-cue gain and spatial error with the actual scalar DSP stages."""

import argparse
import re
import subprocess
from pathlib import Path

import numpy as np
from lab_common import game_bed, native, rms, save
from matplotlib.figure import Figure
from scipy.io import wavfile
from scipy.signal import correlate, resample_poly

POLICIES = [
    ("dry", 0),
    *(("fixed", x) for x in (0, 0.25, 0.5, 0.75, 0.8, 0.85, 0.9, 0.95, 1)),
    *(("bound", x) for x in (0.25, 0.5, 0.75, 1, 1.5, 2, 4)),
]
ERROR_BUDGET_DB = 1.0


def db(ratio: float) -> float:
    if ratio <= 0 or not np.isfinite(ratio):
        raise ValueError("a measured window has no usable signal")
    return float(20 * np.log10(ratio))


def ild(pair: np.ndarray) -> float:
    return db(rms(pair[:, 0]) / rms(pair[:, 1]))


def lag(pair: np.ndarray, rate: int) -> int:
    center = len(pair) - 1
    radius = round(0.001 * rate)
    correlation = correlate(pair[:, 0], pair[:, 1], method="fft")
    return int(np.argmax(correlation[center - radius : center + radius + 1])) - radius


def render(
    probe: Path, stems: np.ndarray, policy: tuple[str, float], rate: int, block: int
) -> tuple[np.ndarray, float, float]:
    if stems.ndim != 2 or stems.shape[1] != 4 or not len(stems):
        raise ValueError("expected two stereo stems")
    if policy[0] == "dry":
        return np.column_stack((stems[:, :2] + stems[:, 2:], stems)), 0.0, 0.0
    samples, ns = native(probe, stems, "spatial", rate, block, *policy)
    y = samples.reshape(len(stems), 6).astype(np.float64)
    residual = float(np.max(np.abs(y[:, :2] - y[:, 2:4] - y[:, 4:])))
    if residual > 2e-6 or np.max(np.abs(y[:, :2])) > 10 ** (-1 / 20) + 1e-6:
        raise ValueError(f"{policy}: invalid shadow reconstruction or sample ceiling")
    return y, ns, residual


def centered_cue() -> np.ndarray:
    rate = 48000
    cue = np.zeros((round(0.62 * rate), 4))
    t = np.arange(len(cue)) / rate
    burst = np.sin(2 * np.pi * 100 * t[:2400]) * 10 ** (-2 / 20)
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(240) / 240)
    burst[:240] *= ramp
    burst[-240:] *= ramp[::-1]
    cue[:2400, 2] = burst
    cue[3360:, :2] = 0.01 * np.sin(2 * np.pi * 2000 * t[: len(cue) - 3360, None])
    return cue


def stress(probe: Path) -> list[dict]:
    rate = 48000
    t = np.arange(round(1.25 * rate)) / rate
    pan = np.zeros((len(t), 4))
    pan[:, :2] = np.outer(
        np.sin(2 * np.pi * 2000 * t), 10 ** (np.array([-1, -13]) / 20)
    )
    cue = centered_cue()
    rows = []
    for policy in POLICIES:
        tone, _, _ = render(probe, pan, policy, rate, 256)
        recovery, _, _ = render(probe, cue, policy, rate, 256)
        rows.append(
            dict(
                policy=policy[0],
                setting=policy[1],
                pan_db=ild(tone[-12000:, :2]),
                center_error_db=abs(ild(recovery[3360:4320, :2])),
            )
        )
    return rows


def scene(seed: int, rate: int) -> tuple[np.ndarray, list[int]]:
    rng = np.random.default_rng(seed)
    bed = game_bed(rng, rate, 2.4) * 10 ** (rng.uniform(-46, -34) / 20)
    target = np.zeros_like(bed)
    positions = np.linspace(-1, 1, 4) * rng.choice([-1, 1]) * rng.uniform(0.6, 1)
    positions[rng.integers(1, 3)] = 0
    delays = rng.permutation([0.02, 0.05, 0.1, 0.2])
    starts = []
    for i, pan in enumerate(positions):
        start = round((0.38 + 0.56 * i) * rate)
        starts.append(start)
        # A loud, mostly one-sided impact before the quieter moving footfall.
        t = np.arange(round(rate * 0.08)) / rate
        hit = np.sin(2 * np.pi * rng.uniform(65, 140) * t) + 0.18 * rng.standard_normal(
            len(t)
        )
        hit *= np.hanning(len(t)) * np.exp(-18 * t)
        hit *= 10 ** (rng.uniform(-7, -1) / 20) / np.max(np.abs(hit))
        end = start - round(delays[i] * rate)
        bed[end - len(t) : end] += np.outer(hit, rng.permutation([1.0, 0.06]))

        t = np.arange(round(0.15 * rate)) / rate
        step = np.sin(2 * np.pi * rng.uniform(120, 230) * t) * np.exp(-27 * t)
        step += rng.standard_normal(len(t)) * np.exp(-55 * t)
        step *= np.minimum(1, t * 800)
        step *= 10 ** (rng.uniform(-40, -26) / 20) / np.max(np.abs(step))
        for ear, direction in enumerate((pan, -pan)):
            far = max(0, direction)
            offset = start + round(far * 0.0006 * rate)
            target[offset : offset + len(t), ear] += step * 10 ** (-12 * far / 20)
            if seed % 2:
                echo = start + round(rng.uniform(0.009, 0.035) * rate)
                target[echo : echo + len(t), ear] += 0.18 * step
    fade = np.linspace(0, 1, round(0.02 * rate))[:, None]
    bed[: len(fade)] *= fade
    bed[-len(fade) :] *= fade[::-1]
    return np.column_stack((target, bed)), starts


def measure(probe: Path, split: str, seeds: range) -> tuple[list[dict], list[dict]]:
    rows = []
    for i, seed in enumerate(seeds):
        rate = (44100, 48000, 96000)[i % 3]
        block = (64, 257, 1024)[i // 3 % 3]
        stems, starts = scene(seed, rate)
        for policy in POLICIES:
            y, ns, residual = render(probe, stems, policy, rate, block)
            peak = db(float(np.max(np.abs(y[:, :2]))))
            peak4 = db(float(np.max(np.abs(resample_poly(y[:, :2], 4, 1, axis=0)))))
            for start in starts:
                window = slice(start, start + round(0.06 * rate))
                x = stems[window, :2]
                cue = y[window, 2:4]
                gain = db(rms(cue) / rms(x))
                rows.append(
                    dict(
                        split=split,
                        seed=seed,
                        rate=rate,
                        block=block,
                        onset=start,
                        policy=policy[0],
                        setting=policy[1],
                        gain_db=gain,
                        contrast_db=gain
                        - db(rms(y[window, 4:]) / rms(stems[window, 2:])),
                        ild_error_db=abs(ild(cue) - ild(x)),
                        lag_error_us=abs(lag(cue, rate) - lag(x, rate)) * 1e6 / rate,
                        sample_dbfs=peak,
                        peak_4x_dbfs=peak4,
                        residual=residual,
                        ns_per_frame=ns,
                    )
                )
    summary = []
    for name, setting in POLICIES:
        group = [r for r in rows if (r["policy"], r["setting"]) == (name, setting)]

        def values(key: str) -> list[float]:
            return [r[key] for r in group]

        summary.append(
            dict(
                split=split,
                policy=name,
                setting=setting,
                gain_db=np.mean(values("gain_db")),
                contrast_db=np.mean(values("contrast_db")),
                p95_db=np.percentile(values("ild_error_db"), 95),
                worst_db=max(values("ild_error_db")),
                max_lag_us=max(values("lag_error_us")),
                sample_dbfs=max(values("sample_dbfs")),
                peak_4x_dbfs=max(values("peak_4x_dbfs")),
                residual=max(values("residual")),
                median_ns=np.median(values("ns_per_frame")),
            )
        )
    return rows, summary


def select(summary: list[dict], family: str) -> dict:
    feasible = [
        r for r in summary if r["policy"] == family and r["p95_db"] <= ERROR_BUDGET_DB
    ]
    if not feasible:
        raise ValueError(f"no feasible {family} policy on development scenes")
    return max(feasible, key=lambda r: r["gain_db"])


def paired(test: list[dict], chosen: list[tuple[str, float]]) -> list[dict]:
    # Resample whole scenes, not correlated footsteps or individual samples.
    seeds = sorted({r["seed"] for r in test})
    sample = np.random.default_rng(243).integers(len(seeds), size=(5000, len(seeds)))
    comparisons = []
    for key in ("gain_db", "contrast_db", "ild_error_db"):
        fixed, bound = (
            np.array(
                [
                    [
                        r[key]
                        for r in test
                        if r["seed"] == seed and (r["policy"], r["setting"]) == policy
                    ]
                    for seed in seeds
                ]
            )
            for policy in chosen
        )
        if key == "ild_error_db":
            delta = np.percentile(bound[sample], 95, axis=(1, 2)) - np.percentile(
                fixed[sample], 95, axis=(1, 2)
            )
        else:
            delta = (bound - fixed)[sample].mean(axis=(1, 2))
        low, high = np.percentile(delta, [2.5, 97.5])
        comparisons.append(
            dict(
                metric=key,
                low_db=low,
                high_db=high,
                events_lower=int((bound < fixed).sum()),
                events_higher=int((bound > fixed).sum()),
            )
        )
    return comparisons


def plot(path: Path, summary: list[dict], chosen: list[tuple[str, float]]) -> None:
    fig = Figure(figsize=(8, 4.4), layout="constrained")
    ax = fig.subplots()
    for family, color, label in (
        ("fixed", "#106598", "Fixed link"),
        ("bound", "#ae4621", "Gain bound"),
    ):
        group = sorted(
            (r for r in summary if r["policy"] == family), key=lambda r: r["p95_db"]
        )
        ax.plot(
            [r["p95_db"] for r in group],
            [r["gain_db"] for r in group],
            "o-" if family == "fixed" else "^-",
            color=color,
            label=label,
        )
        for r in group:
            if (family, r["setting"]) in chosen:
                ax.scatter(
                    r["p95_db"],
                    r["gain_db"],
                    s=160,
                    facecolors="none",
                    edgecolors=color,
                    linewidth=2,
                )
    ax.axvline(ERROR_BUDGET_DB, ls="--", color="#536471", label="Development budget")
    ax.set(
        xlabel="95th percentile absolute left/right level error (dB, lower is better)",
        ylabel="Mean quiet cue gain (dB)",
        title="Held-out footsteps  /  Rings mark development choices",
    )
    ax.grid(alpha=0.2)
    ax.legend()
    fig.savefig(path, dpi=160)


def loudness(audio: np.ndarray, rate: int = 48000) -> tuple[float, float]:
    result = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-f",
            "f32le",
            "-ar",
            str(rate),
            "-ac",
            "2",
            "-i",
            "pipe:0",
            "-af",
            "ebur128=peak=true:framelog=verbose",
            "-f",
            "null",
            "-",
        ],
        input=audio.astype("<f4").tobytes(),
        capture_output=True,
        check=True,
    )
    summary = result.stderr.decode().split("Summary:")[-1]
    levels = re.search(r"\bI:\s+([-\d.]+) LUFS.*Peak:\s+([-\d.]+) dBFS", summary, re.S)
    if not levels:
        raise ValueError(f"missing loudness or true peak: {summary}")
    return float(levels[1]), float(levels[2])


def demo(probe: Path, out: Path, chosen: list[tuple[str, float]]) -> None:
    stems = np.concatenate([scene(seed, 48000)[0] for seed in (900, 901)])
    sections = []
    for policy in [("dry", 0), ("fixed", 0), *chosen]:
        y, _, _ = render(probe, stems, policy, 48000, 256)
        audio = np.pad(y[:, :2], ((0, 9600), (0, 0)))
        sections.append((audio, *loudness(audio)))
    target = min(-25.0, *(level - peak - 3.2 for _, level, peak in sections))
    matched = []
    for audio, level, _ in sections:
        pcm = np.rint(audio * 10 ** ((target - level) / 20) * 32767)
        if np.max(np.abs(pcm)) > 32767:
            raise ValueError("listening copy would clip")
        level, peak = loudness(pcm / 32768)
        if abs(target - level) > 0.2 or peak > -3:
            raise ValueError(f"unmatched listening section: {level} LUFS, {peak} dBTP")
        matched.append(pcm.astype(np.int16))
        print(f"Section {len(matched)}: {level:.1f} LUFS, {peak:.1f} dBTP")
    wavfile.write(out / "footsteps.wav", 48000, np.concatenate(matched))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    save(args.out / "stress.csv", stress(args.probe))
    dev, dev_summary = measure(args.probe, "development", range(9))
    chosen = [
        (family, select(dev_summary, family)["setting"])
        for family in ("fixed", "bound")
    ]
    test, summary = measure(args.probe, "test", range(100, 118))
    for row in dev_summary + summary:
        row["selected"] = (row["policy"], row["setting"]) in chosen
        if row["selected"]:
            print(
                f"{row['split']} {row['policy']} {row['setting']}: "
                f"{row['gain_db']:.3f} dB gain, {row['p95_db']:.3f} dB p95 error"
            )
    save(args.out / "events.csv", dev + test)
    save(args.out / "spatial.csv", dev_summary + summary)
    save(args.out / "paired.csv", paired(test, chosen))
    plot(args.out / "spatial.png", summary, chosen)
    demo(args.probe, args.out, chosen)


if __name__ == "__main__":
    main()
