"""Measure continuous dialogue control against fixed Voices and the original mix."""

import argparse
import hashlib
import io
import json
import tarfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
import speech_lab as speech
from lab_common import native, rms, save
from pystoi import stoi
from scipy.signal import lfilter
from threadpoolctl import threadpool_limits

LIBRISPEECH_SHA256 = "76f87d090650617fca0cac8f88b9416e0ebf80350acb97b343a85fa903728ab3"
RATE = speech.RATE
HOP = RATE // speech.HOPS
HOP_MS = 1000 // speech.HOPS
ONSET_MS = 200
BEDS = ("music", "effects", "combined")
TRAIN_SPEAKERS = "652 777 7850 7976 8297 84 8842".split()
FRAME_BUDGET = 0.01
SPEAKERS = {
    "development": "1673 2086 2412 2428 251 2803".split(),
    "test": "2902 3000 3081 3170 3536 3576 3752 3853 422 5338 5536 5694 5895 6241 6295 6313 6319 6345".split(),
}


def load_model(path: Path, *, lite: bool = False) -> tuple[np.ndarray, float]:
    spec = json.loads(path.read_text())
    expected = dict(
        rate=RATE,
        frame_samples=HOP,
        features=[
            "zero" if lite and f == "periodicity" else f for f in speech.FEATURES
        ],
        lags=list(speech.LAGS),
        hidden_relu=speech.HIDDEN,
        dataset_sha256=speech.ARCHIVE_SHA256,
    )
    if any(spec.get(k) != v for k, v in expected.items()) or (
        "librispeech_sha256" in spec
        and spec["librispeech_sha256"] != LIBRISPEECH_SHA256
    ):
        raise ValueError("not a matching speech_lab model")
    weights = np.asarray(spec["weights"], dtype=np.float32)
    if weights.shape != (speech.PARAMETERS,) or not np.isfinite(weights).all():
        raise ValueError("invalid speech_lab weights")
    threshold = float(spec["band_threshold"])
    if not 0 <= threshold <= 1:
        raise ValueError("invalid voice-band threshold")
    return weights, threshold


def recordings(
    path: Path, ids: set[str], prompts: dict[str, tuple[str, ...]] | None = None
) -> dict[str, np.ndarray]:
    """Read selected speaker or utterance IDs without extracting the archive."""
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != LIBRISPEECH_SHA256:
            raise ValueError("expected the documented LibriSpeech dev-clean.tar.gz")
    clips = {}
    lengths: dict[str, int] = {}
    unchecked = dict(prompts or {})
    with tarfile.open(path, "r|gz") as archive:
        for member in archive:
            if not member.isfile():
                continue
            if unchecked and member.name.endswith(".trans.txt"):
                transcript = archive.extractfile(member)
                if transcript is None:
                    raise ValueError(f"unreadable transcript: {member.name}")
                for line in transcript.read().decode().splitlines():
                    key, *words = line.lower().split()
                    if key in unchecked:
                        target, *others = unchecked.pop(key)
                        if target not in words or set(others).intersection(words):
                            raise ValueError(f"ambiguous listening prompt: {key}")
            if not member.name.endswith(".flac"):
                continue
            key = Path(member.name).stem
            speaker = key.partition("-")[0]
            if key not in ids and (
                speaker not in ids or lengths.get(speaker, 0) >= 65 * RATE
            ):
                continue
            stream = archive.extractfile(member)
            if stream is None:
                raise ValueError(f"unreadable LibriSpeech member: {key}")
            clip, rate = sf.read(io.BytesIO(stream.read()), dtype="float32")
            if rate != RATE or clip.ndim != 1 or not np.isfinite(clip).all():
                raise ValueError(f"unexpected LibriSpeech recording: {key}")
            if key in ids or 2 * RATE <= len(clip) <= 12 * RATE:
                clips[key] = clip
                lengths[speaker] = lengths.get(speaker, 0) + len(clip)
    missing = (ids - lengths.keys() - clips.keys()) | unchecked.keys()
    if missing:
        raise ValueError(f"missing LibriSpeech IDs: {sorted(missing)}")
    return clips


@dataclass
class Playback:
    fixed: np.ndarray
    adaptive: np.ndarray
    amount: np.ndarray
    rows: np.ndarray


def process(probe: Path, pair: np.ndarray, weights: np.ndarray) -> Playback:
    if pair.ndim != 2 or pair.shape[1] != 2 or len(pair) % HOP or not len(pair):
        raise ValueError("expected stereo playback in complete 20 ms hops")
    if weights.shape != (speech.PARAMETERS,):
        raise ValueError("expected a complete speech model")
    raw, _ = native(probe, np.concatenate((weights, pair.ravel())), "dialogue")
    width = 4 * HOP
    rows = raw.reshape(len(pair) // HOP, width + 2 + len(speech.FEATURES))
    audio = rows[:, :width].reshape(-1, 4)
    return Playback(audio[:, :2], audio[:, 2:], rows[:, width], rows[:, width + 1 :])


def music(rng: np.random.Generator, length: int) -> np.ndarray:
    """Original changing chords, syncopated plucks and a moving stereo echo."""
    y = np.zeros((length, 2))
    beat = round(RATE * rng.uniform(0.34, 0.58))
    key = rng.integers(40, 52)
    progression = rng.permutation([0, 5, 7, 9])
    for step, start in enumerate(range(0, length, beat // 2)):
        root = key + progression[step // 8 % 4]
        t = np.arange(min(length - start, 2 * beat)) / RATE
        chord = [0, 3, 7] if step % 8 == 0 else [rng.choice([7, 12, 15, 19, 24])]
        for interval in chord:
            phase = 2 * np.pi * 440 * 2 ** ((root + interval - 69) / 12) * t
            pluck = (
                np.sin(phase) + 0.45 * np.sin(2.01 * phase) + 0.22 * np.sin(4 * phase)
            )
            pluck *= np.minimum(1, t * 180) * np.exp(-t * (6 if step % 8 else 3))
            y[start : start + len(t)] += np.outer(pluck, rng.uniform(0.25, 1, 2))
    delay = beat * 3 // 4
    y[delay:] += 0.24 * y[:-delay, ::-1]
    return y / rms(y)


def effects(rng: np.random.Generator, length: int) -> np.ndarray:
    wind = lfilter([1], [1, -0.987], rng.standard_normal((length, 2)), axis=0)
    y = 0.045 * wind / rms(wind)
    start = RATE // 8
    while start < length:
        t = np.arange(min(length - start, RATE // 2)) / RATE
        noise = rng.standard_normal(len(t))
        kind = rng.integers(3)
        if kind == 0:
            # Low impact with a falling pitch and a short broadband attack.
            event = np.sin(2 * np.pi * (75 * t - 38 * t**2)) + 0.36 * noise
        elif kind == 1:
            event = 0.38 * np.sin(2 * np.pi * (rng.uniform(360, 2000) * t + 620 * t**2))
        else:
            event = 0.3 * lfilter([0.5], [1, -0.8], noise)
        event *= np.minimum(1, t * 300) * np.exp(-rng.uniform(9, 24) * t)
        y[start : start + len(t)] += np.outer(
            event, rng.permutation([1.0, rng.uniform(0.08, 0.8)])
        )
        start += round(rng.uniform(0.16, 0.86) * RATE)
    return y / rms(y)


def soundtrack(rng: np.random.Generator, length: int, bed: str) -> np.ndarray:
    if bed == "music":
        return music(rng, length)
    if bed == "effects":
        return effects(rng, length)
    if bed == "combined":
        return music(rng, length) + effects(rng, length)
    raise ValueError(f"unknown soundtrack: {bed}")


def labels_for(clean: np.ndarray) -> np.ndarray:
    levels = np.sqrt(np.mean(clean.reshape(-1, HOP) ** 2, axis=1))
    if levels.max() <= 0:
        raise ValueError("missing speech reference")
    return np.where(
        levels >= 0.1 * levels.max(), 1, np.where(levels <= 0.01 * levels.max(), 0, -1)
    )


def mix(clean: np.ndarray, bed: np.ndarray, snr: int) -> tuple[np.ndarray, np.ndarray]:
    active = (labels_for(clean) == 1).repeat(HOP)
    voice = clean * (rms(bed[active]) * 10 ** (snr / 20) / rms(clean[active]))
    pair = bed + voice[:, None]
    scale = 0.75 / max(abs(pair).max(), abs(bed).max())
    return pair * scale, bed * scale


def narration(
    clips: dict[str, np.ndarray], speaker: str, rng: np.random.Generator
) -> tuple[np.ndarray, list[slice]]:
    clean = np.zeros(60 * RATE)
    spans = []
    start = speech.HOPS
    for key in sorted(clips):
        if not key.startswith(speaker + "-"):
            continue
        clip = clips[key]
        end = start + (len(clip) + HOP - 1) // HOP
        if end * HOP > len(clean):
            continue
        clean[start * HOP : start * HOP + len(clip)] = clip / rms(clip)
        spans.append(slice(start, end))
        start = end + int(rng.integers(65, 155))
    if len(spans) < 3:
        raise ValueError(f"not enough phrases for speaker {speaker}")
    return clean, spans


def switches(state: np.ndarray) -> int:
    return int(np.count_nonzero(state & ~np.r_[False, state[:-1]]))


def control_onset(active: np.ndarray, amount: np.ndarray) -> dict:
    """Both arrays are sliced to one utterance, with continuous gate history."""
    frames = np.flatnonzero(active)
    if not frames.size:
        raise ValueError("utterance has no active reference frames")
    offsets = (frames - frames[0]) * HOP_MS
    covered = amount[frames] > 0
    early = covered[offsets < ONSET_MS]
    # Amount at hop start uses only earlier scores, even for a release tail.
    pre_open = bool(covered[0])
    return dict(
        status="pre_open" if pre_open else "detected" if covered.any() else "miss",
        latency_ms=int(offsets[covered][0]) if not pre_open and covered.any() else None,
        first_200ms_active_coverage=float(early.mean()),
    )


def onset_summary(events: list[dict]) -> dict:
    closed = [e for e in events if e["status"] != "pre_open"]
    delays = [e["latency_ms"] for e in closed if e["latency_ms"] is not None]
    return dict(
        phrases=len(events),
        pre_open=len(events) - len(closed),
        closed=len(closed),
        misses=len(closed) - len(delays),
        within_100ms=sum(d <= 100 for d in delays),
        within_200ms=sum(d <= ONSET_MS for d in delays),
        p50_ms=float(np.median(delays)) if delays else None,
        p90_ms=float(np.percentile(delays, 90)) if delays else None,
        first_200ms_active_coverage=float(
            np.mean([e["first_200ms_active_coverage"] for e in events])
        ),
    )


def streams(
    probe: Path, clips: dict[str, np.ndarray], ids: list[str], first: int
) -> speech.Examples:
    rows, labels, levels = [], [], []
    empty = np.zeros(speech.PARAMETERS, np.float32)
    for i, speaker in enumerate(ids):
        rng = np.random.default_rng(first + i)
        clean, _ = narration(clips, speaker, rng)
        truth = labels_for(clean)
        labels.append(np.stack((truth, np.zeros_like(truth))))
        levels.append(speech.SNR_DB[(i // 3 + i % 3) % 3])
        pair = mix(clean, soundtrack(rng, len(clean), BEDS[i % 3]), levels[-1])
        rows.append(np.stack([process(probe, x, empty).rows.copy() for x in pair]))
    return speech.Examples(np.stack(rows), np.stack(labels), np.asarray(levels), 0.0)


def training_examples(
    probe: Path,
    commands: Path,
    clips: dict[str, np.ndarray],
) -> tuple[speech.Examples, speech.Examples, speech.Examples, np.ndarray]:
    empty = np.zeros(speech.PARAMETERS, np.float32)
    with speech.commands(commands) as archive:
        short = speech.collect(
            probe, archive, speech.partition(archive)["train"], 41, empty
        )
    # Each reader appears twice against each kind of game bed, with new seeds.
    long = streams(probe, clips, TRAIN_SPEAKERS * 6, 6100)
    dev = streams(probe, clips, SPEAKERS["development"], 7100)
    negatives, _ = speech.infer(probe, speech.distractors(3000, 64), empty)
    return short, long, dev, negatives


def train_continuous(
    probe: Path,
    commands: Path,
    clips: dict[str, np.ndarray],
    out: Path,
    *,
    lite: bool = False,
) -> tuple[np.ndarray, float]:
    short, long, dev, negatives = training_examples(probe, commands, clips)
    if lite:
        negatives = negatives.copy()
        for rows in (short.rows, long.rows, dev.rows, negatives):
            rows[..., speech.FEATURES.index("periodicity")] = 0
    weights, baseline = speech.train([short, long], dev, negatives, FRAME_BUDGET)
    spec = speech.model_spec(weights, baseline)
    if lite:
        spec["features"] = [
            "zero" if f == "periodicity" else f for f in speech.FEATURES
        ]
    spec.update(librispeech_sha256=LIBRISPEECH_SHA256, frame_budget=FRAME_BUDGET)
    path = out / ("lite-model.json" if lite else "continuous-model.json")
    path.write_text(json.dumps(spec, indent=2, allow_nan=False) + "\n")
    return load_model(path, lite=lite)


def measure(
    probe: Path,
    weights: np.ndarray,
    threshold: float,
    clips: dict[str, np.ndarray],
    speaker: str,
    seed: int,
    bed: str,
    snr: int,
) -> tuple[dict, list[dict]]:
    rng = np.random.default_rng(seed)
    clean, spans = narration(clips, speaker, rng)
    labels = labels_for(clean)
    active = labels == 1
    mixed, negative = mix(clean, soundtrack(rng, len(clean), bed), snr)
    result = process(probe, mixed, weights)
    background = process(probe, negative, weights)
    scene = dict(speaker=speaker, seed=seed, bed=bed, snr_db=snr)
    onsets = [
        dict(
            **scene,
            phrase=phrase,
            **control_onset(active[span], result.amount[span]),
        )
        for phrase, span in enumerate(spans, 1)
    ]
    row = dict(**scene, phrases=len(spans))
    rows = np.stack([result.rows, background.rows])
    reference = speech.score(rows, weights)
    error = np.max(np.abs(reference - rows[..., -1]))
    if not np.isfinite(error) or error > 1e-4:
        raise ValueError(f"continuous logit mismatch: {error}")
    row["max_score_error"] = float(error)
    row["decision_mismatches"] = int(
        np.count_nonzero((reference >= 0) != (rows[..., -1] >= 0))
    )
    for name, hits, false in (
        ("band", result.rows[:, 0] >= threshold, background.rows[:, 0] >= threshold),
        ("raw", result.rows[:, -1] >= 0, background.rows[:, -1] >= 0),
        ("control", result.amount > 0, background.amount > 0),
    ):
        delays = []
        for span in spans:
            truth = active[span]
            found = truth & hits[span]
            if found.any():
                # Scores arrive at the end of a hop, applied gain at its start.
                delays.append(
                    20 * (found.argmax() - truth.argmax() + (name != "control"))
                )
        tp = int(hits[active].sum())
        fp = int(hits[labels == 0].sum() + false.sum())
        row[f"{name}_recall"] = tp / int(active.sum())
        row[f"{name}_precision"] = tp / (tp + fp) if tp + fp else None
        row[f"{name}_false_per_min"] = switches(false)
        row[f"{name}_occupancy"] = float(false.mean())
        row[f"{name}_misses"] = len(spans) - len(delays)
        row[f"{name}_median_ms"] = float(np.median(delays)) if delays else None
    tails = []
    censored = 0
    for i, span in enumerate(spans):
        end = span.start + np.flatnonzero(active[span])[-1]
        if result.amount[end] > 0:
            # A later phrase can reopen or extend the gate. Only observe the intervening gap.
            stop = spans[i + 1].start if i + 1 < len(spans) else len(active)
            off = np.flatnonzero(result.amount[end + 1 : stop] == 0)
            if off.size:
                tails.append(20 * off[0])
            else:
                censored += 1
    row["tails_observed"] = len(tails)
    row["tails_censored"] = censored
    row["median_tail_ms"] = float(np.median(tails)) if tails else None
    for name, audio in (
        ("dry", mixed),
        ("fixed", result.fixed),
        ("adaptive", result.adaptive),
    ):
        for metric in ("stoi", "estoi"):
            score = np.mean(
                [
                    stoi(clean, channel, RATE, extended=metric == "estoi")
                    for channel in audio.T
                ]
            )
            if not np.isfinite(score):
                raise ValueError(f"invalid {metric} for {speaker} / {name}")
            row[f"{name}_{metric}"] = float(score)
    for name, audio in (("fixed", background.fixed), ("adaptive", background.adaptive)):
        row[f"{name}_bed_db"] = 20 * np.log10(rms(audio) / rms(negative))
    return row, onsets


def paired(rows: list[dict]) -> list[dict]:
    # Each row contains one reader. Keep all versions of their minute together.
    draws = np.random.default_rng(243).integers(len(rows), size=(5000, len(rows)))
    summaries = []
    for metric in ("stoi", "estoi"):
        for candidate, reference in (
            ("fixed", "dry"),
            ("adaptive", "dry"),
            ("adaptive", "fixed"),
        ):
            delta = np.array(
                [r[f"{candidate}_{metric}"] - r[f"{reference}_{metric}"] for r in rows]
            )
            low, high = np.percentile(delta[draws].mean(axis=1), [2.5, 97.5])
            summaries.append(
                dict(
                    metric=metric,
                    candidate=candidate,
                    reference=reference,
                    mean=delta.mean(),
                    low=low,
                    high=high,
                    higher=int((delta > 0).sum()),
                    readers=len(rows),
                )
            )
    return summaries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--model", type=Path, help="Score a frozen speech_lab or continuous model"
    )
    mode.add_argument(
        "--train",
        type=Path,
        metavar="COMMANDS_ZIP",
        help="Augment the original training split with continuous scenes",
    )
    parser.add_argument("--split", choices=SPEAKERS, default="test")
    args = parser.parse_args()
    ids = SPEAKERS[args.split]
    required = set(ids)
    if args.train:
        required.update(TRAIN_SPEAKERS, SPEAKERS["development"])
    clips = recordings(args.corpus, required)
    args.out.mkdir(parents=True, exist_ok=True)
    first = 7100 if args.split == "development" else 8100
    with threadpool_limits(limits=1):
        weights, threshold = (
            train_continuous(args.probe, args.train, clips, args.out)
            if args.train
            else load_model(args.model)
        )
        # pystoi uses the legacy NumPy RNG for epsilon-scale ESTOI normalization noise.
        np.random.seed(first)
        results = [
            measure(
                args.probe,
                weights,
                threshold,
                clips,
                speaker,
                first + i,
                BEDS[i % 3],
                speech.SNR_DB[(i // 3 + i % 3) % 3],
            )
            for i, speaker in enumerate(ids)
        ]
    rows = [row for row, _ in results]
    onsets = [event for _, events in results for event in events]
    save(args.out / f"dialogue-{args.split}.csv", rows)
    save(args.out / f"dialogue-onsets-{args.split}.csv", onsets)
    print("control onsets", onset_summary(onsets))
    if args.split == "test":
        save(args.out / "dialogue-paired.csv", paired(rows))
    for category in (*BEDS, "all"):
        group = [r for r in rows if category in (r["bed"], "all")]
        print(
            category,
            {
                key: round(float(np.mean([r[key] for r in group])), 4)
                for key in rows[0]
                if key.endswith(
                    ("_recall", "_per_min", "_occupancy", "_stoi", "_estoi", "_bed_db")
                )
            },
        )


if __name__ == "__main__":
    main()
