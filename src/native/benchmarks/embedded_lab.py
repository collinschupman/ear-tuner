"""Compare detector-only 1 ms callbacks and causal gate deadlines on held-out readers."""

import argparse
from pathlib import Path

import dialogue_lab as lab
import numpy as np
import speech_lab as speech
from lab_common import native, save
from threadpoolctl import threadpool_limits


def stream(probe, mono, weights, lite, margin=0):
    args = "embedded-lite" if lite else "embedded"
    payload = (weights, [margin], mono) if lite else (weights, mono)
    values, _ = native(probe, np.concatenate(payload), args)
    return values.reshape(len(mono) // lab.HOP, 23)


def gate(scores, hits, window):
    # Preserve the original next-hop rule, hold and fade. Only confirmation varies.
    confirmed = (
        np.convolve((scores >= 0).astype(int), np.ones(window, int))[: len(scores)]
        >= hits
    )
    index = np.arange(len(scores))
    last = np.maximum.accumulate(np.where(confirmed, index, -100))
    return np.clip((18 - (index - np.r_[-100, last[:-1]])) / 8, 0, 1)


def calibrate(probe, clips, weights):
    # First score offset meeting both development budgets, never tuned on test speakers.
    negatives = []
    for i, speaker in enumerate(lab.SPEAKERS["development"]):
        rng = np.random.default_rng(7100 + i)
        clean, _ = lab.narration(clips, speaker, rng)
        bed = lab.soundtrack(rng, len(clean), lab.BEDS[i % 3])
        _, negative = lab.mix(clean, bed, speech.SNR_DB[(i // 3 + i % 3) % 3])
        negatives.append(
            stream(probe, negative.astype(np.float32).mean(axis=1), weights, True)[:, 0]
        )
    for step in range(100):
        offset = step / 10
        opened = [gate(scores - np.float32(offset), 2, 3) > 0 for scores in negatives]
        if (
            np.mean(opened) <= 0.01
            and np.mean([lab.switches(x) for x in opened]) <= 1.5
        ):
            return float(offset)
    raise ValueError("no development threshold met the false-trigger limits")


def evaluate(probe, clips, models, out):
    results = []
    offset = calibrate(probe, clips, models["lite"])
    print("Lite 2/3 development offset", offset)
    callbacks = {name: [] for name in models}
    for i, speaker in enumerate(lab.SPEAKERS["test"]):
        rng = np.random.default_rng(8100 + i)
        clean, spans = lab.narration(clips, speaker, rng)
        active = lab.labels_for(clean) == 1
        bed = lab.soundtrack(rng, len(clean), lab.BEDS[i % 3])
        pair = lab.mix(clean, bed, speech.SNR_DB[(i // 3 + i % 3) % 3])
        for name in models if i % 2 == 0 else reversed(models):
            weights = models[name]
            runs = []
            for audio in pair:
                mono = audio.astype(np.float32).mean(axis=1)
                lite = name == "lite"
                run = stream(probe, mono, weights, lite, offset)
                expected = (
                    gate(run[:, 0] - np.float32(offset), 2, 3)
                    if lite
                    else gate(run[:, 0], 4, 6)
                )
                np.testing.assert_array_equal(run[:, 1], expected)
                callbacks[name].append(run[:, 2:])
                runs.append(run[:, 0])
            policies = [(4, 6, 0), (2, 3, 0)]
            if name == "lite":
                policies.append((2, 3, offset))
            for hits, window, margin in policies:
                control, negative = (
                    gate(scores - np.float32(margin), hits, window) for scores in runs
                )
                events = [lab.control_onset(active[s], control[s]) for s in spans]
                results.append(
                    dict(
                        model=name,
                        gate=f"{hits}/{window}",
                        margin=margin,
                        speaker=speaker,
                        recall=float((control[active] > 0).mean()),
                        false_per_min=lab.switches(negative > 0),
                        occupancy=float((negative > 0).mean()),
                        events=events,
                    )
                )
    summaries = []
    for name, blocks in callbacks.items():
        data = np.concatenate(blocks)
        timings = data[:, 1:] / 1000
        policies = {(r["gate"], r["margin"]) for r in results if r["model"] == name}
        for policy, margin in sorted(policies, reverse=True):
            group = [
                r
                for r in results
                if r["model"] == name and r["gate"] == policy and r["margin"] == margin
            ]
            row = dict(
                model=name,
                gate=policy,
                margin=margin,
                state_bytes=int(data[0, 0]),
                mean_hop_us=float(timings.sum(axis=1).mean()),
                p99_end_us=float(np.percentile(timings[:, -1], 99)),
                over_1ms=int(np.count_nonzero(timings > 1000)),
                max_block_us=float(timings.max()),
                **{
                    k: float(np.mean([r[k] for r in group]))
                    for k in ("recall", "false_per_min", "occupancy")
                },
                **lab.onset_summary([event for r in group for event in r["events"]]),
            )
            summaries.append(row)
            print(
                {k: round(v, 4) if isinstance(v, float) else v for k, v in row.items()}
            )
    save(out / "embedded.csv", summaries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--train", type=Path, metavar="COMMANDS_ZIP")
    args = parser.parse_args()
    ids = set(lab.SPEAKERS["test"] + lab.SPEAKERS["development"])
    if args.train:
        ids.update(lab.TRAIN_SPEAKERS)
    clips = lab.recordings(args.corpus, ids)
    args.out.mkdir(parents=True, exist_ok=True)
    models = {}
    with threadpool_limits(limits=1):
        for name in ("continuous", "lite"):
            if args.train:
                lab.train_continuous(
                    args.probe, args.train, clips, args.out, lite=name == "lite"
                )
            models[name], _ = lab.load_model(
                args.out / f"{name}-model.json", lite=name == "lite"
            )
        evaluate(args.probe, clips, models, args.out)


if __name__ == "__main__":
    main()
