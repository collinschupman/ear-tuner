# Ear Tuner

[![CI](https://github.com/collinschupman/ear-tuner/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/collinschupman/ear-tuner/actions/workflows/ci.yml)
[![Windows desktop](https://github.com/collinschupman/ear-tuner/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/collinschupman/ear-tuner/actions/workflows/windows.yml)

Ear Tuner is a cross-platform audio processing project for making sounds easier
to hear in games, voice chat, and media. It supports independent left and right
settings, with focus modes for low frequencies, voices, high frequencies, and
quiet sounds.

Current platforms:

- **Linux desktop:**
  [PipeWire and WirePlumber](experiments/eacp/README.md#linux-desktop-with-pipewire).
- **Steam Deck:**
  [Decky plugin](https://github.com/collinschupman/decky-ear-tuner-plugin) using
  the same PipeWire backend.
- **macOS:** [Core Audio process taps](docs/MACOS.md).

The desktop hosts are source-built previews and still need real-device audio
validation.

**Windows is not currently supported.** The
[experimental Windows bridge](docs/WINDOWS.md) requires a separate VB-CABLE
installation and manual audio routing. It processes only audio sent through the
cable, not every Windows output.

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
