"""Replay bounded causal evidence rules against the same frozen Lite scores."""

import argparse
from pathlib import Path

import dialogue_lab as lab
import numpy as np
import speech_lab as speech
from embedded_lab import gate, stream
from lab_common import save
from scipy.signal import lfilter


def evidence(scores):
    # Scores are logits relative to the trained cutoff, not probabilities.
    previous = np.r_[-np.inf, scores[:-1]]
    older = np.r_[-np.inf, previous[:-1]]
    second = np.median([scores, previous, older], axis=0)
    return {
        "two_votes": second,
        "one_vote": scores,
        "two_best_mean": (second + np.maximum.reduce([scores, previous, older])) / 2,
        "leaky": lfilter(
            np.array([0.5], np.float32),
            np.array([1, -0.5], np.float32),
            np.clip(scores, -4, 4),
            zi=np.array([-2.0], np.float32),
        )[0],
        "strong_or_two": np.maximum(scores - 2, second),
    }


def scenes(probe, clips, weights, split, first):
    for i, speaker in enumerate(lab.SPEAKERS[split]):
        rng = np.random.default_rng(first + i)
        clean, spans = lab.narration(clips, speaker, rng)
        bed = lab.soundtrack(rng, len(clean), lab.BEDS[i % 3])
        mixed, negative = lab.mix(clean, bed, speech.SNR_DB[(i // 3 + i % 3) % 3])

        def score(audio):
            mono = audio.astype(np.float32).mean(axis=1)
            return evidence(stream(probe, mono, weights, True)[:, 0])

        yield lab.labels_for(clean) == 1, spans, score(mixed), score(negative)


def measure(scenes, method, threshold):
    events, recall, openings, occupancy = [], [], [], []
    for active, spans, mixed, negative in scenes:
        control = gate(mixed[method] - threshold, 1, 1)
        background = gate(negative[method] - threshold, 1, 1) > 0
        events.extend(lab.control_onset(active[s], control[s]) for s in spans)
        recall.append((control[active] > 0).mean())
        openings.append(lab.switches(background))
        occupancy.append(background.mean())
    return dict(
        method=method,
        threshold=threshold,
        recall=np.mean(recall),
        false_per_min=np.mean(openings),
        occupancy=np.mean(occupancy),
        **lab.onset_summary(events),
    )


def calibrate(dev, method, *, occupancy=0.01, openings=1.5):
    for step in range(100):
        threshold = step / 10
        opened = [gate(negative[method] - threshold, 1, 1) > 0 for *_, negative in dev]
        if (
            np.mean(opened) <= occupancy
            and np.mean([lab.switches(x) for x in opened]) <= openings
        ):
            return threshold
    raise ValueError(f"No development threshold met both budgets for {method}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    weights, _ = lab.load_model(args.out / "lite-model.json", lite=True)
    clips = lab.recordings(
        args.corpus, set(lab.SPEAKERS["development"] + lab.SPEAKERS["test"])
    )
    dev = list(scenes(args.probe, clips, weights, "development", 7100))
    thresholds = {name: calibrate(dev, name) for name in dev[0][2]}
    test = list(scenes(args.probe, clips, weights, "test", 8100))
    # Same readers, fresh synthetic backgrounds and gaps. Never recalibrate.
    repeat = list(scenes(args.probe, clips, weights, "test", 9100))
    for split, data in (("development", dev), ("test", test), ("repeat", repeat)):
        rows = [
            measure(data, name, threshold) for name, threshold in thresholds.items()
        ]
        save(args.out / f"confirmation-{split}.csv", rows)


if __name__ == "__main__":
    main()
