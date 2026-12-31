# Ear Tuner

[![CI](https://github.com/collinschupman/ear-tuner/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/collinschupman/ear-tuner/actions/workflows/ci.yml)
[![Windows desktop](https://github.com/collinschupman/ear-tuner/actions/workflows/windows.yml/badge.svg?branch=main)](https://github.com/collinschupman/ear-tuner/actions/workflows/windows.yml)

I'm building Ear Tuner to make audio personalization and accessibility open
source and easy to access across as many platforms as possible. Inspired by
features like Audio Focus and Call of Duty's Asymmetric Hearing Compensation, I
couldn't find an open-source PC alternative. Ear Tuner aims to bring together
efficient, modern DSP and intuitive interfaces across platforms.

Choose a frequency focus and strength for both ears, or adjust each ear
separately while listening to games or other audio. **Voices** affects the whole
mix in that frequency range; it does not isolate speech.

[**Desktop Preview 1**](https://github.com/collinschupman/ear-tuner/releases/tag/desktop-preview.1)
|
[**Decky beta 2**](https://github.com/collinschupman/decky-ear-tuner-plugin/releases/tag/v0.1.0-beta.2)
| [Setup guide](docs/README.md)

## What is available

- **Decky beta 2** is a manual install for testing in Game Mode. The packaged
  ZIP was tested on a Steam Machine with game audio and per-ear settings; it has
  not had equivalent testing on a Steam Deck. The
  [Decky Plugin Store submission](https://github.com/SteamDeckHomebrew/decky-plugin-database/pull/1175)
  is open and has not been accepted.
- **Desktop Preview 1** provides experimental macOS, Windows, and Linux builds.
  All three passed
  [build and UI checks](https://github.com/collinschupman/ear-tuner/actions/runs/51621916225),
  but those checks did not play audio. Routing, device changes, and extended
  playback still need real-device testing.

| Platform                                                                   | Availability                                                 |
| -------------------------------------------------------------------------- | ------------------------------------------------------------ |
| [Steam Deck or Steam Machine](docs/README.md#steam-deck-and-steam-machine) | Decky beta; manual ZIP install                               |
| [macOS](docs/README.md#macos)                                              | Experimental preview; Apple silicon, macOS 14.2 or newer     |
| [Windows](docs/README.md#windows)                                          | Unsupported experiment; x64 with VB-CABLE and manual routing |
| [Linux](docs/README.md#linux)                                              | Experimental x86-64 AppImage for PipeWire                    |

Use **stereo headphones**, start at low volume, and turn processing off before
switching to speakers. These are listening preferences, not clinical fittings;
Ear Tuner does not use an audiogram or calibrated sound levels.

## Try a setting

Play something familiar and start with **Weak**. Try **Voices** for the speech
frequency range, **Quiet Sounds** for softer sounds, or **Low Frequencies** and
**High Frequencies** for bass and treble. Switch processing off and on to
compare. Turn on **Adjust Ears Separately** to choose different settings for
each side.

## Source and releases

The current shared source includes independent-ear fades, non-finite sample
handling, and SIMD compression enabled by default in newly configured builds on
supported hardware. **These changes are not in Desktop Preview 1 or Decky
beta 2.** The Decky submission remains pinned to the older backend.

The four-band C++ engine splits each channel into frequency bands and applies
level-dependent gain. It is not speech detection or source separation. See the
[native DSP guide](native/README.md) for implementation and build details. The
[experimental DSP branch](https://github.com/collinschupman/ear-tuner/tree/feature/dsp-v2)
is separate from the merged engine and current releases.

## Development

- [Developer guide](docs/DEVELOPERS.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Native backend and DSP](native/README.md)
- [Contributing](.github/CONTRIBUTING.md)

Licensed under the [BSD 3-Clause License](LICENSE).
