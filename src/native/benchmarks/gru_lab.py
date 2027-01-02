"""Verify frozen GRUs against PyTorch and time only the native detector callbacks."""

import argparse
from pathlib import Path

import dialogue_lab as lab
import embedded_lab as embedded
import numpy as np
import speech_lab as speech
import temporal_lab as temporal
from lab_common import native, save
from threadpoolctl import threadpool_limits


def pack(model):
    # Fold standardization into the input affine, then interleave gates by unit.
    w = model["0.weight_ih_l0"].astype(np.float64) / model["scale"]
    b = model["0.bias_ih_l0"] - w @ model["mean"]
    gates = np.column_stack((b, w, model["0.bias_hh_l0"], model["0.weight_hh_l0"]))
    return np.concatenate(
        (
            gates.reshape(3, 8, 22).transpose(1, 0, 2).ravel(),
            model["1.weight"].ravel(),
            model["1.bias"],
        )
    ).astype(np.float32)


def stream(probe, mono, weights, margin):
    data, _ = native(probe, np.concatenate((weights, [margin], mono)), "embedded-gru")
    return data.reshape(len(mono) // lab.HOP, 23)


def run(args):
    import torch
    from torch import nn

    torch.set_num_threads(1)
    clips = lab.recordings(args.corpus, set(lab.SPEAKERS["test"]))
    lite, _ = lab.load_model(args.out / "lite-model.json", lite=True)
    models = {}
    for seed in (41, 42, 43):
        with np.load(args.out / f"gru-{seed}.npz") as archive:
            model = dict(archive)
        encoder, head = nn.GRU(12, 8, batch_first=True), nn.Linear(8, 1)
        net = nn.Sequential(encoder, head)
        net.load_state_dict({k: torch.from_numpy(model[k]) for k in net.state_dict()})
        models[f"gru-{seed}"] = (model, pack(model), encoder, head)

    timings = {name: [] for name in ["lite", *models]}
    errors = dict.fromkeys(models, 0.0)
    empty = np.zeros(speech.PARAMETERS, np.float32)
    for first in (8100, 9100):
        for i, (_, _, pair) in enumerate(temporal.mixtures(clips, first)):
            for audio in pair:
                mono = audio.astype(np.float32).mean(axis=1)
                rows = lab.process(args.probe, audio, empty).rows
                x = temporal.features(rows, False, True)
                for name in timings if i % 2 == 0 else reversed(timings):
                    if name == "lite":
                        result = embedded.stream(args.probe, mono, lite, True, 0.6)
                    else:
                        m, weights, encoder, head = models[name]
                        margin = m["bias"] + m["direct_strict"]
                        result = stream(args.probe, mono, weights, margin)
                        with torch.inference_mode():
                            inputs = torch.from_numpy((x - m["mean"]) / m["scale"])
                            ref = head(encoder(inputs)[0]).numpy().ravel()
                        errors[name] = max(
                            errors[name], float(np.max(abs(result[:, 0] - ref)))
                        )
                        np.testing.assert_allclose(result[:, 0], ref, atol=1e-4, rtol=0)
                        adjusted = ref - float(m["bias"]) - float(m["direct_strict"])
                        np.testing.assert_array_equal(
                            result[:, 0] >= np.float32(margin), adjusted >= 0
                        )
                        np.testing.assert_array_equal(
                            result[:, 1], embedded.gate(adjusted, 1, 1)
                        )
                    timings[name].append(result[:, 2:])

    summaries = []
    for name, runs in timings.items():
        data = np.concatenate(runs)
        us = data[:, 1:].astype(np.float64) / 1000
        row = dict(
            model=name,
            weights_bytes=lite.nbytes if name == "lite" else models[name][1].nbytes,
            state_bytes=int(data[0, 0]),
            calls=us.size,
            mean_hop_us=us.sum(axis=1).mean(),
            decision_p99_us=np.percentile(us[:, -1], 99),
            max_us=us.max(),
            over_1ms=int((us > 1000).sum()),
            max_logit_error=errors.get(name),
        )
        print(row)
        summaries.append(row)
    save(args.out / "native-gru.csv", summaries)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("probe", "corpus", "out"):
        parser.add_argument(key, type=Path)
    with threadpool_limits(limits=1):
        run(parser.parse_args())
