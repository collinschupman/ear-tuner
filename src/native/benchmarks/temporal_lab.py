"""Offline comparison of causal band normalization and small recurrent speech models."""

import argparse
from pathlib import Path

import confirmation_lab as confirm
import dialogue_lab as lab
import numpy as np
import speech_lab as speech
from lab_common import save
from scipy.signal import lfilter
from threadpoolctl import threadpool_limits


def features(rows, normalized, recurrent):
    # Preserve the current spectrum and add contrast against each band's recent
    # share of total power. These are relative powers, not absolute PCEN inputs.
    x = np.delete(rows[..., :-1], speech.FEATURES.index("periodicity"), axis=-1)
    if normalized:
        power = np.maximum(np.exp(x[..., 1:8]) - 1e-6, 0)
        smooth, _ = lfilter(
            [0.05], [1, -0.95], power, axis=-2, zi=0.95 * power[..., :1, :]
        )
        contrast = np.sqrt(1 + power / (smooth + 1e-5)) - 1
        x = np.concatenate((x, contrast), axis=-1)
    if not recurrent:
        index = np.arange(x.shape[-2])
        x = np.concatenate(
            [x[..., np.maximum(0, index - lag), :] for lag in speech.LAGS], axis=-1
        )
    return x.astype(np.float32)


def train(examples, normalized, recurrent, seed):
    import torch
    from torch import nn

    torch.manual_seed(seed)
    parts = []
    labels = []
    for rows, truth in examples:
        x = features(rows, normalized, recurrent)
        parts.append(x.reshape(-1, speech.HOPS, x.shape[-1]))
        labels.append(truth.reshape(-1, speech.HOPS))
    x = torch.from_numpy(np.concatenate(parts))
    y = torch.from_numpy(np.concatenate(labels)).float()
    mean, scale = x.mean((0, 1)), x.std((0, 1)).clamp_min(1e-5)
    x = (x - mean) / scale
    # One second training sequences. At evaluation state persists for the entire minute.
    width = x.shape[-1]
    hidden = 8 if recurrent else 16
    encoder = (
        nn.GRU(width, hidden, batch_first=True)
        if recurrent
        else nn.Sequential(nn.Linear(width, hidden), nn.ReLU())
    )
    head = nn.Linear(hidden, 1)
    params = [*encoder.parameters(), *head.parameters()]
    optimizer = torch.optim.Adam(params, lr=0.006)
    loss = nn.BCEWithLogitsLoss(pos_weight=(y == 0).sum() / (y == 1).sum())

    def logits(batch):
        encoded = encoder(batch)
        return head(encoded[0] if recurrent else encoded).squeeze(-1)

    for _ in range(20):
        for idx in torch.randperm(len(y)).split(128):
            target = y[idx]
            valid = target >= 0
            cost = loss(logits(x[idx])[valid], target[valid])
            optimizer.zero_grad()
            cost.backward()
            nn.utils.clip_grad_norm_(params, 1.0, error_if_nonfinite=True)
            optimizer.step()

    @torch.no_grad()
    def score(rows):
        a = torch.from_numpy(features(rows, normalized, recurrent))
        result = logits((a - mean) / scale).numpy()
        if not np.isfinite(result).all():
            raise ValueError("non-finite detector score")
        return result

    state = {
        name: value.numpy()
        for name, value in nn.Sequential(encoder, head).state_dict().items()
    }
    return (
        score,
        sum(p.numel() for p in params),
        dict(mean=mean.numpy(), scale=scale.numpy(), **state),
    )


def mixtures(clips, first):
    for i, speaker in enumerate(lab.SPEAKERS["test"]):
        rng = np.random.default_rng(first + i)
        clean, spans = lab.narration(clips, speaker, rng)
        bed = lab.soundtrack(rng, len(clean), lab.BEDS[i % 3])
        pair = lab.mix(clean, bed, speech.SNR_DB[(i // 3 + i % 3) % 3])
        yield lab.labels_for(clean) == 1, spans, pair


def evaluation(probe, clips, first):
    empty = np.zeros(speech.PARAMETERS, np.float32)
    for active, spans, pair in mixtures(clips, first):
        yield active, spans, np.stack([lab.process(probe, x, empty).rows for x in pair])


def decisions(scores):
    return {"leaky": confirm.evidence(scores)["leaky"], "direct": scores}


def run(args):
    import torch

    torch.set_num_threads(1)
    clips = lab.recordings(
        args.corpus,
        set(lab.TRAIN_SPEAKERS + lab.SPEAKERS["development"] + lab.SPEAKERS["test"]),
    )
    short, long, dev, negatives = lab.training_examples(
        args.probe, args.commands, clips
    )
    examples = [
        (short.rows, short.labels),
        (long.rows, long.labels),
        (negatives, np.zeros(negatives.shape[:-1])),
    ]
    candidates = []
    args.out.mkdir(parents=True, exist_ok=True)
    for seed in (41, 42, 43):
        for normalized in (False, True):
            for recurrent in (False, True):
                name = ("gru" if recurrent else "mlp") + (
                    "_contrast" if normalized else ""
                )
                score, count, state = train(examples, normalized, recurrent, seed)
                calibration = np.stack([score(pair) for pair in dev.rows])
                np.testing.assert_allclose(
                    score(dev.rows[0, :, :50]), calibration[0, :, :50], atol=1e-5
                )
                bias = speech.threshold(calibration, lab.FRAME_BUDGET)
                backgrounds = [
                    (None, None, None, decisions(pair[1] - bias))
                    for pair in calibration
                ]
                thresholds = {"leaky": confirm.calibrate(backgrounds, "leaky")}
                if name == "gru":
                    for method in ("leaky", "direct"):
                        thresholds[method + "_strict"] = confirm.calibrate(
                            backgrounds, method, occupancy=0.005, openings=0.75
                        )
                np.savez(
                    args.out / f"{name}-{seed}.npz", **state, bias=bias, **thresholds
                )
                candidates.append((name, seed, count, score, bias, thresholds))
                print(name, seed, count, thresholds, flush=True)
    for split, first in (("test", 8100), ("repeat", 9100)):
        data = list(evaluation(args.probe, clips, first))
        results = []
        for name, seed, count, score, bias, thresholds in candidates:
            scenes = []
            for active, spans, rows in data:
                mixed, bed = score(rows) - bias
                scenes.append((active, spans, decisions(mixed), decisions(bed)))
            for policy, threshold in thresholds.items():
                metrics = confirm.measure(
                    scenes, policy.removesuffix("_strict"), threshold
                )
                results.append(
                    dict(
                        model=name,
                        seed=seed,
                        parameters=count,
                        bias=bias,
                        policy=policy,
                        **metrics,
                    )
                )
        save(args.out / f"temporal-{split}.csv", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("probe", "corpus", "commands", "out"):
        parser.add_argument(key, type=Path)
    with threadpool_limits(limits=1):
        run(parser.parse_args())
