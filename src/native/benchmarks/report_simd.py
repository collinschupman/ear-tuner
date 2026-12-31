"""Summarize paired Catch2 [simd] XML trials as a Markdown table."""

import argparse
import math
from pathlib import Path
from statistics import median
from xml.etree import ElementTree


def read_trial(path: Path) -> dict[str, float]:
    timings = {}
    for result in ElementTree.parse(path).iter("BenchmarkResults"):
        name = result.attrib["name"]
        mean = result.find("mean")
        if mean is None or name in timings:
            raise ValueError(f"{path}: missing mean or duplicate benchmark: {name}")
        microseconds = float(mean.attrib["value"]) / 1000
        if not math.isfinite(microseconds) or microseconds <= 0:
            raise ValueError(f"{path}: invalid timing for {name}")
        timings[name] = microseconds
    return timings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    trials = [read_trial(path) for path in args.reports]
    kernels = {name.partition(" ")[0] for name in trials[0]} - {"Scalar"}
    if kernels not in ({"NEON"}, {"AVX2"}):
        parser.error("expected scalar and one native SIMD implementation")
    kernel = kernels.pop()
    workloads = [
        name.removeprefix("Scalar ") for name in trials[0] if name.startswith("Scalar ")
    ]
    expected = {f"{impl} {work}" for impl in ("Scalar", kernel) for work in workloads}
    for path, trial in zip(args.reports, trials):
        if trial.keys() != expected:
            parser.error(
                f"{path}: mismatched benchmark pairs: {trial.keys() ^ expected}"
            )

    print(f"\nMedian block times across {len(trials)} trials at 48 kHz.\n")
    print(f"| Stereo workload | Scalar (us) | {kernel} (us) | Speedup | Trial range |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for work in workloads:
        scalar = [trial[f"Scalar {work}"] for trial in trials]
        native = [trial[f"{kernel} {work}"] for trial in trials]
        ratios = [a / b for a, b in zip(scalar, native)]
        a, b = median(scalar), median(native)
        print(
            f"| {work} | {a:.3f} | {b:.3f} | {a / b:.2f}x "
            f"| {min(ratios):.2f}-{max(ratios):.2f}x |"
        )


if __name__ == "__main__":
    main()
