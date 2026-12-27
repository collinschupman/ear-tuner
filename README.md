# Ear Tuner

[![CI](https://github.com/collinschupman/ear-tuner/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/collinschupman/ear-tuner/actions/workflows/ci.yml)
[![Windows desktop](https://github.com/collinschupman/ear-tuner/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/collinschupman/ear-tuner/actions/workflows/windows.yml)

Ear Tuner is a cross-platform audio processing project for making sounds easier
to hear in games, voice chat, and media. It supports independent left and right
settings, with focus modes for low frequencies, voices, high frequencies, and
quiet sounds.

This repository contains the shared C++ DSP, application logic, and platform
audio backends:

- **Linux:** PipeWire backend used by the Decky plugin.
- **macOS:** experimental desktop host using Core Audio process taps.
- **Windows:** experimental desktop host using WASAPI and VB-CABLE.

The desktop hosts are source-built previews and still need real-device audio
validation. See the [macOS](docs/MACOS.md) and [Windows](docs/WINDOWS.md) guides
for setup and limitations.

For Steam Deck installation and releases, see the separate
[Decky plugin repository](https://github.com/collinschupman/decky-ear-tuner-plugin).

**Ear Tuner is intended for use only with stereo headphones.** Its settings are
user-controlled starting points, not clinical fittings; it does not use an
audiogram or calibrated sound levels.

## Development

- [Developer guide](docs/DEVELOPERS.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Native backend and DSP](native/README.md)
- [Opt-in SIMD compression: NEON and AVX2 vs. scalar](native/README.md#opt-in-simd-compression)
- [Contributing](.github/CONTRIBUTING.md)

Licensed under the [BSD 3-Clause License](LICENSE).
