"""Generate and meter the lossless, offline stimuli for the blinded listening lab."""

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path

import dialogue_lab as dialogue
import numpy as np
import peak_lab
import soundfile as sf
import spatial_lab as spatial
from lab_common import fade_edges, game_bed, rms, save
from scipy.signal import lfilter

RATE = 48000
# The highest crest factor is about 24 dB. Leave headroom without limiting the dry comparisons.
TARGET_LUFS = -28.0
WORDS = {
    "1272-135031-0007": ("sleeps", "keeps", "speaks", "sweeps"),
    "1462-170138-0009": ("london", "dublin", "boston", "lisbon"),
    "174-168635-0009": ("meet", "leave", "greet", "reach"),
    "1919-142785-0029": ("lemon", "apple", "orange", "lime"),
    "1988-147956-0010": ("eyes", "ears", "hair", "hands"),
    "1993-147149-0014": ("silence", "balance", "promise", "distance"),
    "2035-147960-0001": ("change", "chance", "chase", "charge"),
    "2078-142845-0002": ("bread", "cake", "soup", "jam"),
    "2277-149874-0004": ("house", "town", "shop", "farm"),
}
DIRECTIONS = ("Left", "Center", "Right")
SPATIAL = {
    "independent": ("fixed", 0),
    "linked": ("fixed", 0.8),
    "bounded": ("bound", 0.5),
}


def matched(
    item: str, rate: int, versions: dict[str, np.ndarray], rows: list[dict]
) -> list[dict]:
    if len({x.shape for x in versions.values()}) != 1:
        raise ValueError(f"mismatched lengths: {item}")
    tracks = []
    for mode, audio in versions.items():
        level, _ = spatial.loudness(audio, rate)
        pcm = np.rint(audio * 10 ** ((TARGET_LUFS - level) / 20) * 32767)
        if np.max(np.abs(pcm)) > 32767:
            raise ValueError(f"{item}/{mode}: listening copy would clip")
        data = io.BytesIO()
        sf.write(data, pcm.astype(np.int16), rate, format="FLAC", subtype="PCM_16")
        data.seek(0)
        decoded, actual_rate = sf.read(data, dtype="int16")
        if actual_rate != rate or not np.array_equal(decoded, pcm):
            raise ValueError(f"{item}/{mode}: FLAC round-trip mismatch")
        level, peak = spatial.loudness(decoded / 32768, rate)
        peak8 = peak_lab.peak8(decoded / 32768)
        if abs(level - TARGET_LUFS) > 0.1001 or max(peak, peak8) > -3:
            raise ValueError(
                f"{item}/{mode}: {level} LUFS, {peak} dBTP, 8x {peak8} dBFS"
            )
        blob = data.getvalue()
        rows.append(
            dict(
                item=item,
                mode=mode,
                rate=rate,
                frames=len(decoded),
                lufs=level,
                ebu_dbtp=peak,
                peak_8x_dbfs=peak8,
                sha256=hashlib.sha256(blob).hexdigest(),
            )
        )
        tracks.append(
            dict(
                mode=mode,
                src="data:audio/flac;base64," + base64.b64encode(blob).decode("ascii"),
            )
        )
    return tracks


def channel_check(rows: list[dict]) -> list[str]:
    t = np.arange(RATE) / RATE
    pulse = np.sin(2 * np.pi * 520 * t) + 0.45 * np.sin(2 * np.pi * 780 * t)
    pulse *= np.exp(-4 * t)
    left = np.column_stack((pulse, np.zeros_like(pulse)))
    fade_edges(left, RATE)
    checks = matched("check", RATE, {"left": left, "right": left[:, ::-1]}, rows)
    return [track["src"] for track in checks]


def words(
    probe: Path, corpus: Path, weights: np.ndarray, rows: list[dict]
) -> list[dict]:
    readers = {key.split("-")[0] for key in WORDS}
    other = set(dialogue.TRAIN_SPEAKERS).union(*dialogue.SPEAKERS.values())
    if readers & other or len(readers) != len(WORDS):
        raise ValueError("listening readers must be unique and held out")
    clips = dialogue.recordings(corpus, set(WORDS), WORDS)
    prompts = []
    for i, (key, options) in enumerate(WORDS.items()):
        rng = np.random.default_rng(9100 + i)
        hop = dialogue.HOP
        clean = np.pad(clips[key], (24 * hop, 19 * hop + (-len(clips[key]) % hop)))
        bed = dialogue.soundtrack(rng, len(clean), dialogue.BEDS[i // 3])
        mix, _ = dialogue.mix(clean, bed, (-6, -3, 0)[i % 3])
        fade_edges(mix, dialogue.RATE)
        result = dialogue.process(probe, mix, weights)
        tracks = matched(
            key,
            dialogue.RATE,
            {"dry": mix, "voices": result.fixed, "guided": result.adaptive},
            rows,
        )
        choices = [word.capitalize() for word in options]
        prompts.append(dict(id=key, answer=choices[0], choices=choices, clips=tracks))
    return prompts


def impact(rng: np.random.Generator, seconds: float, sustained: bool) -> np.ndarray:
    t = np.arange(round(RATE * seconds)) / RATE
    phase = 80 * t if sustained else 125 * t - 210 * t**2
    crack = lfilter([0.45], [1, -0.55], rng.standard_normal(len(t)))
    wave = np.sin(2 * np.pi * phase) + 0.6 * crack * np.exp(-30 * t)
    if not sustained:
        wave *= np.exp(-15 * t)
    wave *= np.minimum(1, 300 * t) * np.minimum(1, 100 * (seconds - t))
    return wave / np.max(np.abs(wave))


def footstep(i: int) -> tuple[np.ndarray, str]:
    # Copy exactly one footfall. A fresh bed and a single impact make the
    # gap independent of the answer and remove the other three footsteps.
    original, onsets = spatial.scene(1100 + i * 2, RATE)
    width = round(0.18 * RATE)
    steps = [original[o : o + width, :2] for o in onsets]
    levels = np.array([spatial.ild(pair) for pair in steps])
    index = (levels.argmax(), np.abs(levels).argmin(), levels.argmin())[i // 3]
    step = steps[index]
    level = levels[index]
    if abs(level) < 0.01:
        answer = "Center"
    elif abs(level) >= 6:
        answer = "Left" if level > 0 else "Right"
    else:
        raise ValueError("ambiguous footstep position")
    rng = np.random.default_rng(9200 + i)
    bed = 0.008 * game_bed(rng, RATE, 1.3)
    hit = impact(rng, 0.16, False)
    end = round(RATE * 0.62)
    bed[end - len(hit) : end] += np.outer(hit, (0.69, 0.05) if i % 2 else (0.05, 0.69))
    start = end + round(RATE * (0.02, 0.08, 0.2)[i % 3])
    target = np.zeros_like(bed)
    target[start : start + width] = step * (0.012 / rms(step[: round(0.06 * RATE)]))
    fade_edges(bed, RATE)
    return np.column_stack((target, bed)), answer


def direction(probe: Path, i: int, rows: list[dict]) -> dict:
    stems, answer = footstep(i)
    key = f"step-{i + 1}"
    versions = {
        mode: spatial.render(probe, stems, policy, RATE, 257)[0][:, :2]
        for mode, policy in SPATIAL.items()
    }
    return dict(
        id=key,
        answer=answer,
        choices=DIRECTIONS,
        clips=matched(key, RATE, versions, rows),
    )


def comfort(probe: Path, i: int, rows: list[dict]) -> dict:
    rng = np.random.default_rng(9300 + i)
    sustained = bool(i % 2)
    audio = 0.065 * game_bed(rng, RATE, 3.6)
    for start in (round(RATE * 0.48), round(RATE * 1.98)):
        hit = impact(rng, 0.75 if sustained else 0.07, sustained)
        end = start + len(hit)
        audio[start:end] += np.outer(hit, (2.1, 2.1))
        t = np.arange(round(RATE * 0.28)) / RATE
        chime = np.sin(2 * np.pi * rng.uniform(850, 1350) * t)
        chime *= np.minimum(1, 300 * t) * np.exp(-12 * t)
        cue = end + round(RATE * 0.04)
        audio[cue : cue + len(t)] += 0.11 * chime[:, None]
    fade_edges(audio, RATE)
    key = f"pair-{i + 1}"
    reference = "sample" if i < 2 else "lookahead"
    versions = {
        mode: peak_lab.render(probe, audio, RATE, 257, mode)[0]
        for mode in (reference, "adaptive")
    }
    return dict(
        id=key,
        question="pumping" if sustained else "comfort",
        clips=matched(key, RATE, versions, rows),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    weights, _ = dialogue.load_model(args.model)
    rows: list[dict] = []
    bank = dict(
        version=1,
        check=channel_check(rows),
        words=words(args.probe, args.corpus, weights, rows),
        steps=[direction(args.probe, i, rows) for i in range(9)],
        pairs=[comfort(args.probe, i, rows) for i in range(4)],
    )
    args.out.mkdir(parents=True, exist_ok=True)
    save(args.out / "listening.csv", rows)
    (args.out / "stimuli.json").write_text(json.dumps(bank, allow_nan=False))
    print(
        f"{len(rows)} clips, {min(r['lufs'] for r in rows)} to {max(r['lufs'] for r in rows)} LUFS, "
        f"max {max(r['ebu_dbtp'] for r in rows)} dBTP"
    )


if __name__ == "__main__":
    main()
