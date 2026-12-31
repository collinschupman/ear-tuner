# Documentation

## For users

Connect **stereo headphones** and start at low volume. Choose one version below.
You don't need a development environment or GitHub's source archive.

### Steam Deck and Steam Machine

The
[Decky plugin beta](https://github.com/collinschupman/decky-ear-tuner-plugin) is
for testing in Game Mode. Its packaged ZIP was tested on a Steam Machine; the
same ZIP has not had equivalent testing on a Steam Deck. The
[store submission](https://github.com/SteamDeckHomebrew/decky-plugin-database/pull/1175)
hasn't been approved yet.

With Decky Loader installed, download `ear-tuner.zip` from
[beta 2](https://github.com/collinschupman/decky-ear-tuner-plugin/releases/tag/v0.1.0-beta.2)
and leave it zipped. In **Decky Settings > General**, enable **Developer mode**,
then choose **Developer > Install Plugin from ZIP File**. Open Ear Tuner in
Quick Access. Keep your headphones selected in SteamOS, not `ear-tuner`.

### Desktop Preview 1

These experimental standalone builds passed
[build and UI checks](https://github.com/collinschupman/ear-tuner/actions/runs/51621916225)
on all three platforms. Live audio routing and playback still need real-device
testing. They predate the latest shared audio-engine changes. The
[release notes](https://github.com/collinschupman/ear-tuner/releases/tag/desktop-preview.1)
include SHA-256 checksums. Download only the archive for your platform.

#### macOS

[Download for Apple silicon](https://github.com/collinschupman/ear-tuner/releases/download/desktop-preview.1/Ear-Tuner-macOS.zip)
on macOS 14.2 or later. Choose your headphones in Sound settings. Extract the
ZIP in Finder and open **Ear Tuner.app**. Allow system audio capture if
prompted. The app is ad-hoc signed, not notarized. Gatekeeper may block it.

#### Windows

The
[Windows x64 preview](https://github.com/collinschupman/ear-tuner/releases/download/desktop-preview.1/Ear-Tuner-Windows-x64.zip)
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
[Linux x86-64 preview](https://github.com/collinschupman/ear-tuner/releases/download/desktop-preview.1/Ear-Tuner-Linux-x86_64.tar.gz)
targets Ubuntu 24.04 or equivalent. It needs PipeWire, WirePlumber, `pactl`,
`pw-cli`, WebKitGTK 4.1, and X11 or XWayland. Extract the archive and run the
AppImage. Without FUSE, use `--appimage-extract-and-run`. Don't run this app
alongside the Decky plugin.

### Check your sound

Play a familiar passage or use **Listening Sample**. Start with **Weak**, then
switch processing off and on to compare.

If you lose sound, select your headphones in the system and game audio settings
first. On Windows, check that playback is no longer going to **CABLE Input**.
Stop the app or disable the plugin and confirm normal playback before trying
again. Turn processing off before switching to speakers.

For help,
[report a desktop issue](https://github.com/collinschupman/ear-tuner/issues/new?template=bug_report.yml)
or
[ask about Decky](https://github.com/collinschupman/decky-ear-tuner-plugin/discussions).
Include the version, platform, headphones, settings, and what you heard. Please
leave out recordings and personal information.

## For contributors

- [Developer guide](DEVELOPERS.md): browser preview, project map, and Steam Deck
  setup.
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
