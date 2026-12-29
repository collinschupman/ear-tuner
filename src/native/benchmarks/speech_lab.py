"""Train and evaluate a causal speech-presence detector on mixed playback."""

import argparse
import hashlib
import io
import json
import wave
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

import numpy as np
from lab_common import game_bed, native, rms, save
from scipy.special import expit
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.utils.class_weight import compute_sample_weight
from spatial_lab import scene
from threadpoolctl import threadpool_limits

ARCHIVE_SHA256 = "49650f2341b26d886b46b3f4fb8fed59e30300b17550f1ee4a768b3106cf93a0"
RATE = 16000
HOPS = 50
FEATURES = (
    "voice_band_fraction",
    *(f"log_band_{i}" for i in range(7)),
    "spectral_flux",
    "crossing_rate",
    "crest_factor",
    "periodicity",
    "energy_change",
)
SNR_DB = (-6, 0, 6)
FALSE_POSITIVE_BUDGET = 0.05
LAGS = (0, 2, 6)
HIDDEN = 16
INPUTS = len(FEATURES) * len(LAGS)
PARAMETERS = HIDDEN * (INPUTS + 2) + 1
DISTRACTORS = ("silence", "tone", "noise", "impacts_and_steps")


def commands(path: Path) -> ZipFile:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != ARCHIVE_SHA256:
            raise ValueError("not the documented mini_speech_commands.zip file")
    return ZipFile(path)


def partition(archive: ZipFile) -> dict[str, list[PurePosixPath]]:
    splits: dict[str, list[PurePosixPath]] = {"train": [], "dev": [], "test": []}
    for name in sorted(archive.namelist()):
        if not name.startswith("mini_speech_commands/") or not name.endswith(".wav"):
            continue
        path = PurePosixPath(name)
        speaker = path.stem.split("_nohash_")[0]
        bucket = int(speaker, 16) % 5
        word = path.parent.name
        if bucket == 0 and word in ("go", "stop"):
            splits["test"].append(path)
        elif bucket == 1 and word in ("left", "right"):
            splits["dev"].append(path)
        elif bucket >= 2 and word in ("down", "up", "yes", "no"):
            splits["train"].append(path)
    if not all(splits.values()):
        raise ValueError(
            "expected the mini Speech Commands archive with all three splits"
        )
    return splits


def mixture(
    raw: bytes, rng: np.random.Generator, snr: int
) -> tuple[np.ndarray, np.ndarray]:
    with wave.open(io.BytesIO(raw)) as wav:
        if wav.getparams()[:3] != (1, 2, RATE) or wav.getnframes() > RATE:
            raise ValueError("expected at most one second of 16 kHz mono PCM16")
        clean = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    speech = np.pad(clean.astype(np.float64), (0, RATE - len(clean))).reshape(HOPS, -1)
    levels = np.sqrt(np.mean(speech**2, axis=1))
    if levels.max() == 0:
        raise ValueError("silent speech example")
    # Reference labels come only from the clean recording. Ignore uncertain
    # tails between -40 and -20 dB relative to its strongest frame.
    active = levels >= 0.1 * levels.max()
    quiet = levels <= 0.01 * levels.max()
    labels = np.stack(
        [np.where(active, 1, np.where(quiet, 0, -1)), np.zeros(HOPS, int)]
    )
    bed = game_bed(rng, RATE, 1).mean(axis=1).reshape(HOPS, -1)
    speech *= 10 ** (snr / 20) * rms(bed[active]) / rms(speech[active])
    pair = np.stack([speech + bed, bed])
    pair *= rng.uniform(0.15, 0.9) / np.max(np.abs(pair))
    return pair.astype(np.float32), labels


def infer(
    probe: Path, clips: np.ndarray, weights: np.ndarray
) -> tuple[np.ndarray, float]:
    width = len(FEATURES) + 1
    if weights.shape != (PARAMETERS,) or clips.size % RATE:
        raise ValueError("expected a complete model and one-second clips")
    values, ns = native(probe, np.concatenate((weights, clips.ravel())), "speech")
    return values.reshape(clips.size // RATE, HOPS, width), ns


def distractors(seed: int, count: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(RATE) / RATE
    clips = []
    for i in range(count):
        tone = np.sin(2 * np.pi * rng.uniform(60, 3500) * t + rng.random())
        noise = rng.standard_normal(RATE)
        effects = scene(seed + i, RATE)[0][:RATE].sum(axis=1) / 2
        clips.extend(
            (
                np.zeros(RATE),
                tone * rng.uniform(0.01, 0.4),
                noise * rng.uniform(0.005, 0.2),
                effects,
            )
        )
    return np.stack(clips)


@dataclass
class Examples:
    rows: np.ndarray
    labels: np.ndarray
    snr: np.ndarray
    ns_per_hop: float


def collect(
    probe: Path,
    archive: ZipFile,
    files: list[PurePosixPath],
    seed: int,
    weights: np.ndarray,
) -> Examples:
    rng = np.random.default_rng(seed)
    snr = rng.permutation(np.resize(SNR_DB, len(files)))
    rows, labels = [], []
    elapsed = 0.0
    for start in range(0, len(files), 32):
        batch = []
        for i, path in enumerate(files[start : start + 32], start):
            pair, truth = mixture(archive.read(str(path)), rng, int(snr[i]))
            batch.append(pair)
            labels.append(truth)
        result, ns = infer(probe, np.stack(batch), weights)
        rows.append(result.reshape(len(batch), 2, HOPS, -1))
        elapsed += ns * len(batch)
    return Examples(np.concatenate(rows), np.stack(labels), snr, elapsed / len(files))


def threshold(scores: np.ndarray, budget: float) -> float:
    # Set each operating point on the same held-out *game-only* validation audio.
    edge = np.quantile(scores[:, 1], 1 - budget, method="higher")
    return float(np.nextafter(np.float32(edge), np.float32(np.inf)))


def context(rows: np.ndarray) -> np.ndarray:
    # Repeat the first frame at startup, independently for each clip.
    return np.concatenate(
        [
            rows[..., np.maximum(0, np.arange(rows.shape[-2]) - lag), :-1]
            for lag in LAGS
        ],
        axis=-1,
    ).astype(np.float64)


def train(
    training: list[Examples],
    dev: Examples,
    negatives: np.ndarray,
    budget: float = FALSE_POSITIVE_BUDGET,
) -> tuple[np.ndarray, float]:
    extra = context(negatives).reshape(-1, INPUTS)
    x = np.vstack([context(t.rows)[t.labels >= 0] for t in training] + [extra])
    y = np.concatenate(
        [t.labels[t.labels >= 0] for t in training] + [np.zeros(len(extra), dtype=int)]
    )
    scaler = StandardScaler().fit(x)
    model = MLPClassifier(
        hidden_layer_sizes=(HIDDEN,),
        activation="relu",
        early_stopping=True,
        random_state=41,
        batch_size=512,
        max_iter=80,
        n_iter_no_change=6,
        tol=0.0005,
    )
    model.fit(
        scaler.transform(x), y, sample_weight=compute_sample_weight("balanced", y)
    )
    if model.n_iter_ >= model.max_iter:
        raise ValueError("speech model did not converge")
    inputs = model.coefs_[0] / scaler.scale_[:, None]
    bias = model.intercepts_[0] - scaler.mean_ @ inputs
    output = model.coefs_[1][:, 0]
    features = context(dev.rows)
    logits = np.maximum(features @ inputs + bias, 0) @ output + model.intercepts_[1][0]
    np.testing.assert_allclose(
        expit(logits.ravel()),
        model.predict_proba(scaler.transform(features.reshape(-1, INPUTS)))[:, 1],
        atol=1e-8,
    )
    neurons = np.column_stack((bias, inputs.T, output))
    weights = np.append(neurons, model.intercepts_[1][0] - threshold(logits, budget))
    return weights.astype(np.float32), threshold(dev.rows[..., 0], budget)


def model_spec(weights: np.ndarray, baseline: float) -> dict:
    return dict(
        features=FEATURES,
        lags=LAGS,
        hidden_relu=HIDDEN,
        weights=weights.tolist(),
        band_threshold=baseline,
        rate=RATE,
        frame_samples=RATE // HOPS,
        dataset_sha256=ARCHIVE_SHA256,
    )


def score(rows: np.ndarray, weights: np.ndarray) -> np.ndarray:
    neurons = weights[:-1].reshape(HIDDEN, INPUTS + 2)
    hidden = context(rows) @ neurons[:, 1:-1].T + neurons[:, 0]
    return np.maximum(hidden, 0) @ neurons[:, -1] + weights[-1]


def metrics(labels: np.ndarray, detected: np.ndarray) -> dict:
    active = labels == 1
    hit = detected & active
    tp = int(hit.sum())
    fp = int((detected & (labels == 0)).sum())
    fn = int(active.sum()) - tp
    located = hit[:, 0].any(axis=1)
    # Delay ends at the *end* of the first correctly detected active frame.
    delay = (hit[:, 0].argmax(axis=1) - active[:, 0].argmax(axis=1) + 1) * 20
    return dict(
        clips=len(labels),
        tp=tp,
        fp=fp,
        fn=fn,
        recall=tp / (tp + fn),
        precision=tp / (tp + fp) if tp + fp else None,
        f1=2 * tp / (2 * tp + fp + fn),
        game_only_fpr=float(detected[:, 1].mean()),
        false_trigger_clips=int(detected[:, 1].any(axis=1).sum()),
        missed_clips=int((~located).sum()),
        median_delay_ms=float(np.median(delay[located])) if located.any() else None,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("archive", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    with commands(args.archive) as archive:
        splits = partition(archive)
        for split, paths in splits.items():
            speakers = {p.stem.split("_nohash_")[0] for p in paths}
            print(f"{split}: {len(paths)} commands, {len(speakers)} speakers")
        empty = np.zeros(PARAMETERS, dtype=np.float32)
        training = collect(args.probe, archive, splits["train"], 41, empty)
        dev = collect(args.probe, archive, splits["dev"], 42, empty)
        extra, _ = infer(args.probe, distractors(3000, 64), empty)
        with threadpool_limits(limits=1):
            weights, baseline = train([training], dev, extra)
        test = collect(args.probe, archive, splits["test"], 43, weights)

    native_scores = test.rows[..., -1]
    reference = score(test.rows, weights)
    error = np.max(np.abs(reference - native_scores))
    if not np.isfinite(error) or error > 1e-4:
        raise ValueError(f"native logit mismatch: {error}")
    fired = native_scores >= 0
    confirmed = np.zeros_like(fired)
    confirmed[..., 2:] = fired[..., :-2] & fired[..., 1:-1] & fired[..., 2:]
    print(
        f"{weights.nbytes} bytes; max score error {error:.3g}; "
        f"{np.count_nonzero(fired != (reference >= 0))} differing decisions; "
        f"{test.ns_per_hop / 1000:.2f} us/20 ms hop"
    )
    rows = []
    for name, detected in (
        ("band", test.rows[..., 0] >= baseline),
        ("trained", fired),
        ("three_consecutive", confirmed),
    ):
        for level in ("all", *SNR_DB):
            keep = np.ones(len(test.snr), bool) if level == "all" else test.snr == level
            rows.append(
                dict(
                    detector=name,
                    snr_db=level,
                    **metrics(test.labels[keep], detected[keep]),
                )
            )
            if level == "all":
                print(rows[-1])
    challenge, _ = infer(args.probe, distractors(5000, 64), weights)
    stress = []
    for i, sound in enumerate(DISTRACTORS):
        subset = challenge[i :: len(DISTRACTORS)]
        stress.append(
            dict(
                sound=sound,
                band_fpr=np.mean(subset[..., 0] >= baseline),
                trained_fpr=np.mean(subset[..., -1] >= 0),
            )
        )
    args.out.mkdir(parents=True, exist_ok=True)
    save(args.out / "speech.csv", rows)
    save(args.out / "speech-stress.csv", stress)
    export = model_spec(weights, baseline)
    (args.out / "speech-model.json").write_text(
        json.dumps(export, indent=2, allow_nan=False) + "\n"
    )


if __name__ == "__main__":
    main()
