"""Compare the shipping sample limiter and delayed, oversampled candidates."""

import argparse
from pathlib import Path

import numpy as np
import spatial_lab
from lab_common import fade_edges, native, rms, save
from matplotlib.figure import Figure
from scipy.signal import firwin, resample_poly
from spatial_lab import db, loudness

RATES = (44100, 48000, 96000)
DELAYS = {"sample": 0, "lookahead": 64, "adaptive": 64, "adaptive20": 20}
PROBE_MS = (20, 50, 100, 200, 500)
# An independent Kaiser reconstruction filter, not the native detector.
REFERENCE = firwin(513, 1 / 8, window=("kaiser", 9))


def peak8(audio: np.ndarray) -> float:
    return db(
        max(
            float(np.max(np.abs(resample_poly(x, 8, 1, window=REFERENCE))))
            for x in audio.T
        )
    )


def render(
    probe: Path,
    audio: np.ndarray,
    rate: int,
    block: int,
    policy: str,
    source: str = "direct",
) -> tuple[np.ndarray, float]:
    if audio.ndim != 2 or audio.shape[1] != 2 or not len(audio):
        raise ValueError("expected stereo limiter input")
    delay = DELAYS[policy]
    padded = np.pad(audio, ((0, delay), (0, 0)))
    samples, ns = native(probe, padded, "peaks", rate, block, source, policy)
    output = samples.reshape(padded.shape)
    if np.any(output[:delay]) or np.max(np.abs(output)) > 10 ** (-1 / 20) + 1e-6:
        raise ValueError(f"{policy}: invalid startup or sample ceiling")
    return output[delay:], ns


def tone(rate: int, hz: float, phase: float, seconds: float = 0.6) -> np.ndarray:
    t = np.arange(round(seconds * rate)) / rate
    audio = np.repeat((1.18 * np.sin(2 * np.pi * hz * t + phase))[:, None], 2, axis=1)
    fade_edges(audio, rate)
    return audio


def broadband(rate: int) -> np.ndarray:
    noise = 0.6 * np.random.default_rng(91).standard_normal((2 * rate, 2))
    noise[:, 0] = np.sign(noise[:, 0])
    return noise


def measure(
    probe: Path,
    audio: np.ndarray,
    rate: int,
    block: int,
    case: str,
    seed: int | None = None,
) -> list[dict]:
    rows = []
    for policy, delay in DELAYS.items():
        y, ns = render(
            probe, audio, rate, block, policy, "direct" if seed is None else "quiet"
        )
        _, peak = loudness(y, rate)
        rows.append(
            dict(
                case=case,
                seed=seed,
                rate=rate,
                block=block,
                policy=policy,
                delay_frames=delay,
                delay_ms=delay * 1000 / rate,
                ns_per_frame=ns,
                sample_dbfs=db(np.max(np.abs(y))),
                peak_4x_dbfs=db(
                    np.max(np.abs(resample_poly(y.astype(float), 4, 1, axis=0)))
                ),
                peak_8x_dbfs=peak8(y),
                ebu_dbtp=peak,
            )
        )
    return rows


def recovery(probe: Path, rate: int, burst_ms: int) -> list[dict]:
    end = round(rate * burst_ms / 1000)
    bass = 1.65 * np.sin(2 * np.pi * 80 * np.arange(end) / rate)
    cue = 0.01 * np.sin(2 * np.pi * 1000 * np.arange(rate) / rate)
    pair = np.repeat(np.concatenate((bass, cue))[:, None], 2, axis=1)
    rows = []
    for policy in DELAYS:
        y, _ = render(probe, pair, rate, 257, policy)
        # Ten-ms probe windows contain whole cycles at all three sample rates.
        width = rate // 100
        levels = np.array(
            [db(rms(frame) / rms(cue)) for frame in y[end:, 0].reshape(-1, width)]
        )
        recovered = np.flatnonzero(levels >= -0.5)
        if not len(recovered):
            raise ValueError(f"{policy}: gain did not recover within one second")
        start = end - min(end // 2, rate // 4)
        region = bass[start:]
        valid = np.abs(region) > 0.01
        gain = y[start:end, 0][valid] / region[valid]
        low, high = np.percentile(20 * np.log10(gain), [5, 95])
        rows.append(
            dict(
                policy=policy,
                rate=rate,
                burst_ms=burst_ms,
                **{f"gain_{t}ms_db": levels[t // 10] for t in PROBE_MS},
                recovery_ms=int(recovered[0]) * 10,
                ripple_db=high - low,
                peak_8x_dbfs=peak8(y),
                ebu_dbtp=loudness(y, rate)[1],
            )
        )
    return rows


def distortion(probe: Path, rate: int, hz: int) -> list[dict]:
    audio = tone(rate, hz, 0, 2.1)
    oscillator = np.exp(2j * np.pi * hz * np.arange(rate) / rate)
    rows = []
    for policy in DELAYS:
        y, _ = render(probe, audio, rate, 257, policy)
        # One coherent second after settling. Residual includes all harmonics and noise.
        steady = y[rate : 2 * rate, 0].astype(np.float64)
        fundamental = (2 * np.mean(steady * oscillator.conj()) * oscillator).real
        rows.append(
            dict(
                policy=policy,
                rate=rate,
                hz=hz,
                thdn_db=db(rms(steady - fundamental) / rms(fundamental)),
            )
        )
    return rows


def plot_recovery(path: Path, bursts: list[dict]) -> None:
    fig = Figure(figsize=(8.6, 4.3), layout="constrained")
    axes = fig.subplots(1, 2, sharey=True)
    for ax, ms in zip(axes, (50, 750)):
        rows = {
            r["policy"]: r for r in bursts if r["rate"] == 48000 and r["burst_ms"] == ms
        }
        for mode, color, style, label in (
            ("sample", "#5c6474", "s--", "Sample peak"),
            ("lookahead", "#106598", "o-", "True peak / fixed"),
            ("adaptive", "#ae4621", "^-", "Adaptive / 64 frames"),
            ("adaptive20", "#287846", "d-", "Adaptive / 20 frames"),
        ):
            ax.plot(
                PROBE_MS,
                [rows[mode][f"gain_{t}ms_db"] for t in PROBE_MS],
                style,
                color=color,
                label=label,
            )
        ax.set(
            xscale="log", xlabel="Time after burst (ms)", title=f"{ms} ms bass burst"
        )
        ax.set_xticks(PROBE_MS, labels=list(map(str, PROBE_MS)))
        ax.minorticks_off()
        ax.grid(alpha=0.2)
    axes[0].set_ylabel("Quiet tone gain (dB, 0 = recovered)")
    axes[0].legend(loc="lower right")
    fig.savefig(path, dpi=160)


def playback_delay(probe: Path) -> int:
    impulse = np.zeros((128, 2))
    impulse[0, 0] = 0.01
    samples, _ = native(probe, impulse, "playback", 48000, 64)
    active = np.flatnonzero(samples.reshape(impulse.shape)[:, 0])
    if not len(active) or active[0] not in (0, 20, 64):
        raise ValueError(f"{probe}: unexpected playback impulse response")
    return int(active[0])


def playback(
    probe: Path, stems: np.ndarray, rate: int, block: int, delay: int
) -> np.ndarray:
    stems = stems.astype(np.float32)
    mix = stems[:, :2] + stems[:, 2:]
    padded = np.pad(mix, ((0, delay), (0, 0)))
    samples, _ = native(probe, padded, "playback", rate, block)
    audio = samples.reshape(padded.shape)
    if np.any(audio[:delay]):
        raise ValueError(f"{probe}: expected {delay} frames of startup silence")
    return audio[delay:]


def compare_playback(standard: Path, spatial: Path, out: Path) -> None:
    """Measure the two native playback builds, not the isolated limiter kernels."""
    rows = []
    spatial_delay = playback_delay(spatial)
    if playback_delay(standard) != 0 or spatial_delay == 0:
        raise ValueError(
            "expected standard then spatial playback; check the build flags"
        )
    for name, probe, delay in (
        ("standard", standard, 0),
        ("spatial", spatial, spatial_delay),
    ):
        stems = spatial_lab.centered_cue()
        cue = playback(probe, stems, 48000, 257, delay)[3360:4320]
        error = abs(spatial_lab.ild(cue))
        gain = db(rms(cue) / rms(stems[3360:4320, :2]))
        print(
            f"{name} ({delay} frames): center error {error:.3f} dB, cue gain {gain:+.3f} dB"
        )
        for rate in RATES:
            for i, seed in enumerate(range(100, 118)):
                block = (64, 257, 1024)[i % 3]
                audio = playback(
                    probe, spatial_lab.scene(seed, rate)[0], rate, block, delay
                )
                rows.append(
                    dict(
                        build=name,
                        rate=rate,
                        seed=seed,
                        block=block,
                        delay_frames=delay,
                        peak_8x_dbfs=peak8(audio),
                        ebu_dbtp=loudness(audio, rate)[1],
                    )
                )
        scenes = [r for r in rows if r["build"] == name]
        for meter in ("peak_8x_dbfs", "ebu_dbtp"):
            values = [r[meter] for r in scenes]
            print(
                f"{name}: {meter} max {max(values):.3f}, {sum(v > -1 for v in values)}/{len(values)} above -1 dB"
            )
    save(out / "playback.csv", rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--compare-playback",
        type=Path,
        metavar="SPATIAL_PROBE",
        help="compare standard and opt-in playback builds instead of isolated limiters",
    )
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.compare_playback:
        compare_playback(args.probe, args.compare_playback, args.out)
        return
    peaks, bursts, tones = [], [], []
    for rate in RATES:
        for i, seed in enumerate(range(100, 118)):
            stems = spatial_lab.scene(seed, rate)[0].astype(np.float32)
            block = (64, 257, 1024)[i % 3]
            peaks.extend(
                measure(
                    args.probe, stems[:, :2] + stems[:, 2:], rate, block, "scene", seed
                )
            )
        for fraction, phase in (
            (0.25, 0),
            (0.25, 22.5),
            (0.25, 45),
            (0.375, 22.5),
            (0.45, 9),
        ):
            x = tone(rate, fraction * rate, np.deg2rad(phase))
            peaks.extend(measure(args.probe, x, rate, 257, f"{fraction}fs_{phase}deg"))
        peaks.extend(measure(args.probe, broadband(rate), rate, 257, "broadband"))
        for ms in (50, 750):
            bursts.extend(recovery(args.probe, rate, ms))
        for hz in (40, 80, 1000):
            tones.extend(distortion(args.probe, rate, hz))
    save(args.out / "peaks.csv", peaks)
    save(args.out / "recovery.csv", bursts)
    save(args.out / "distortion.csv", tones)
    plot_recovery(args.out / "recovery.png", bursts)
    for policy in DELAYS:
        rows = [r for r in peaks + bursts if r["policy"] == policy]
        print(
            policy,
            "worst 8x / EBU peaks:",
            max(r["peak_8x_dbfs"] for r in rows),
            max(r["ebu_dbtp"] for r in rows),
        )


if __name__ == "__main__":
    main()
