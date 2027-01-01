# Documentation

## For users

Ear Tuner started as a Decky plugin. Connect **stereo headphones** and start at
low volume. No development environment or source checkout is needed for Decky.

### Steam Deck and Steam Machine

The plugin is still in beta. Follow the
[Decky installation steps](https://github.com/collinschupman/decky-ear-tuner-plugin#install-in-decky)
to install the ZIP manually with Decky Loader. In Game Mode, open Ear Tuner from
Quick Access. Keep your headphones selected in SteamOS, not `ear-tuner`.

### Desktop app

The desktop apps for macOS, Windows, and Linux are experimental and aren't ready
for everyday use. Only the Mac app has had hands-on desktop testing. Developers
are welcome to [build and test the apps](DEVELOPERS.md#platform-development).

#### Desktop Preview 1

These experimental standalone builds passed
[build and UI checks](https://github.com/collinschupman/ear-tuner/actions/runs/51621916225)
on all three platforms. Those checks did not test audio playback. These builds
predate the latest shared audio-engine changes. The
[release notes](https://github.com/collinschupman/ear-tuner/releases/tag/desktop-preview.1)
include SHA-256 checksums. Download only the archive for your platform.

#### macOS

[Download for Apple silicon](https://github.com/collinschupman/ear-tuner/releases/download/desktop-preview.1/Ear-Tuner-macOS.zip)
on macOS 14.2 or later. Choose your headphones in Sound settings. Extract the
ZIP in Finder and open **Ear Tuner.app**. Allow system audio capture if
prompted. The app is ad-hoc signed, not notarized. If Gatekeeper blocks it,
leave your security settings in place and skip this build.

Preview 1 starts the audio service at launch. **Enable Ear Tuner** switches
processing on and off. **Stop Audio** releases capture; **Start Audio** starts
the service again. If startup fails, check your stereo output and the app's
permission under **System Settings > Privacy & Security > Screen & System Audio
Recording** before reopening it.

#### Windows

The
[Windows x64 app](https://github.com/collinschupman/ear-tuner/releases/download/desktop-preview.1/Ear-Tuner-Windows-x64.zip)
is unsigned and is not currently supported. It requires WebView2, the Visual C++
x64 runtime, and [VB-CABLE](https://vb-audio.com/Cable/).

1. Leave playback on your physical headphones. Extract the ZIP and run **Ear
   Tuner.exe**.
2. In Ear Tuner, select **CABLE Output** as the input and your **headphones** as
   the output. Don't route the processed sound into the cable.
3. Only after Ear Tuner starts, switch Windows playback to **CABLE Input**.
4. **Before closing Ear Tuner or unplugging your headphones**, restore Windows
   playback to your physical headphones. Turning off processing doesn't change
   the Windows playback device.

#### Linux

The
[Linux x86-64 app](https://github.com/collinschupman/ear-tuner/releases/download/desktop-preview.1/Ear-Tuner-Linux-x86_64.tar.gz)
targets Ubuntu 24.04 or equivalent. It needs PipeWire, WirePlumber, `pactl`,
`pw-cli`, WebKitGTK 4.1, and X11 or XWayland. Extract the archive and run the
AppImage. Without FUSE, use `--appimage-extract-and-run`. Don't run this app
alongside the Decky plugin.

### Check your sound

Desktop Preview 1 starts a new profile on **Voices / Medium**. Lower your
headphone volume before enabling processing, then select **Weak**. Play a
familiar passage or use **Listening Sample**. Switch processing off and on to
compare. To check one side, turn on **Adjust Ears Separately**, leave one ear on
**None** and change the other. Turn processing off before changing outputs.

If you lose sound, select your headphones in the system and game audio settings
first. On Windows, check that playback is no longer going to **CABLE Input**.
Stop the app or disable the plugin and confirm normal playback before trying
again. Turn processing off before switching to speakers.

### Help and feedback

- **Decky:**
  [Ask a question](https://github.com/collinschupman/decky-ear-tuner-plugin/discussions/new?category=q-a),
  [report a problem](https://github.com/collinschupman/decky-ear-tuner-plugin/issues/new?template=bug_report.yml),
  or
  [suggest an idea](https://github.com/collinschupman/decky-ear-tuner-plugin/discussions/new?category=ideas).
- **Desktop:**
  [Report a problem](https://github.com/collinschupman/ear-tuner/issues/new?template=bug_report.yml)
  or
  [suggest an idea](https://github.com/collinschupman/ear-tuner/issues/new?template=feature_request.yml).
  Use these links instead of the guide in Desktop Preview 1, which points to
  Decky.

Include the version, platform, headphones, settings, and what you heard. Leave
out recordings and personal information.

## For contributors

- [Developer guide](DEVELOPERS.md): source setup, desktop builds, and browser
  preview.
- [Contributing guide](../.github/CONTRIBUTING.md): branches, pull requests, and
  required checks.
- [Architecture](ARCHITECTURE.md): module boundaries and runtime flow.
- [Native backend guide](../native/README.md): DSP, diagnostics, and advanced
  native testing.
- [Third-party notices](THIRD_PARTY_NOTICES.md): bundled library and sample
  attributions.
- [Security policy](../SECURITY.md): supported versions and private reporting.

## Maintainer release documents

These are operational checklists and templates, not evidence that the current
`main` branch is release-ready:

- [Release checklist](RELEASE_CHECKLIST.md)
- [Decky submission guide](DECKY_SUBMISSION.md)
