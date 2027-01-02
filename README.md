# Ear Tuner

[![CI](https://github.com/collinschupman/ear-tuner/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/collinschupman/ear-tuner/actions/workflows/ci.yml)

**Ear Tuner is an open-source tool for personalizing headphone audio.** Choose
what to emphasize and by how much, for both ears together or each ear
separately. Focus on bass, speech frequencies, treble, or quiet sounds.

**[Install on Decky](https://github.com/collinschupman/decky-ear-tuner-plugin#install-in-decky)**
· [Explore the engine](https://collinschupman.com/ear-tuner/engineering) ·
[Read the research](https://collinschupman.com/ear-tuner/research)

PlayStation's Audio Focus and Call of Duty's Asymmetric Hearing Compensation
inspired Ear Tuner. The goal is to give players that control across games and
platforms.

## Try Ear Tuner on Decky

Ear Tuner started as a Decky plugin, tested on **Steam Deck and Steam Machine**.
The plugin is still in beta and isn't in the Decky Plugin Store yet. Use Decky
Loader to install the plugin ZIP, not this repository's source ZIP.

<img src="assets/usage-strength.jpg" alt="Decky’s separate ear controls, with Quiet Sounds set to Medium for the left ear and the right ear section below" width="340">

With stereo headphones at low volume, open Ear Tuner in Quick Access. If
dialogue is harder to hear on your left, try this:

1. Turn on **Adjust Ears Separately**.
2. Set the left ear to **Voices** at **Weak** and the right to **None**.
3. Toggle processing off and on to compare the same scene.

**Voices** emphasizes speech frequencies across the mix, not just dialogue. Turn
processing off before switching to speakers. Ear Tuner is for listening
preferences, not clinical hearing correction.

## Desktop roadmap

The
[desktop apps for macOS, Windows, and Linux](https://collinschupman.com/ear-tuner#get)
are experimental. Only the Mac app has had hands-on testing. None are ready for
everyday use.

Developers are welcome to
[build from source](docs/DEVELOPERS.md#platform-development), test playback and
device changes, and [contribute fixes](.github/CONTRIBUTING.md). Check the
[platform requirements](docs/README.md#desktop-app) first.

[Get help or share feedback](docs/README.md#help-and-feedback)

## Inside the audio engine

The engine adjusts gain independently in four frequency bands per ear. Unlike a
fixed EQ, it applies less gain as sounds get louder.

The [engineering notes](https://collinschupman.com/ear-tuner/engineering) cover
independent per-ear fades and SIMD compression. Both are in the shared source,
but neither is in the Decky plugin download or Desktop Preview 1.

## Where the code lives

This repository contains the shared C++ engine and experimental desktop apps.
The [Decky repository](https://github.com/collinschupman/decky-ear-tuner-plugin)
handles plugin integration, packaging, and releases. Each release
[pins a specific revision](https://github.com/collinschupman/decky-ear-tuner-plugin/blob/main/docs/SHARED_CODE.md)
of the shared code.

- [DSP algorithms](src/dsp/) split the signal into bands, compress each band,
  and limit peaks.
- [Audio engine](src/native/core/ear_tuner/) combines those algorithms and
  handles changes to each ear's settings.
- [Platform backends](src/native/platform/) connect the engine to PipeWire, Core
  Audio, and WASAPI.

The
[speech detection experiments](https://github.com/collinschupman/ear-tuner/blob/feature/voices-detection/docs/RESEARCH.md#embedded-speech-detection)
and
[filter and compressor studies](https://github.com/collinschupman/ear-tuner/blob/research/voices-compression/docs/VOICES.md)
live on separate research branches. These experiments aren't in the downloads.

[![Windows desktop build checks](https://github.com/collinschupman/ear-tuner/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/collinschupman/ear-tuner/actions/workflows/windows.yml)

- [Developer guide](docs/DEVELOPERS.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Native backend and DSP](native/README.md)

Licensed under the [BSD 3-Clause License](LICENSE).
