# EACP feasibility experiment

EACP remains optional. The offline probes do not open an audio device. The
window launchers below use real platform audio. The regular browser launcher,
Decky package and shared C++17 DSP do not require EACP.

## Build from source

Start with Ear Tuner's `main` branch and the
[developer setup](../../docs/DEVELOPERS.md#setup). Native windows require Git,
CMake 3.31+ and a C++20 compiler. From the Ear Tuner repository root, check out
the EACP revision used by [CI](../../.github/workflows/eacp.yml):

```sh
git clone https://github.com/eyalamirmusic/eacp.git tmp/eacp
git -C tmp/eacp checkout --detach fcac71bd390552fcd25fcd82cd09afbdf935d81d
```

Only the dependency uses a detached checkout. Keep Ear Tuner on `main`. The
first build downloads additional dependencies. Choose your platform:

- [macOS with Core Audio](#native-macos-window-with-core-audio)
- [Windows with WASAPI](#windows-window-with-wasapi)
- [Linux with PipeWire](#linux-desktop-with-pipewire)

The [offline probe](#reproduce) is optional. No Actions download is required.

## Testing a packaged build

If you already have a CI artifact, extract the outer ZIP first. These temporary
builds expire after 14 days. For the published desktop prerelease, follow the
[release-specific setup guide](../../docs/README.md#desktop-preview-1) instead.

Use stereo headphones at low volume, with other Ear Tuner instances stopped.

- **macOS 14.2+, Apple Silicon:** extract the inner ZIP in Finder and open Ear
  Tuner.app. It is ad-hoc signed, not notarized; Gatekeeper may block it. Only
  **Enable Ear Tuner** starts system audio capture. See
  [macOS notes](../../docs/MACOS.md).
- **Windows x64 (unsupported experiment):** install WebView2, the Visual C++ x64
  runtime and [VB-CABLE](https://vb-audio.com/Cable/) if needed. Extract the
  entire inner ZIP, run Ear Tuner.exe and choose CABLE Output and your physical
  headphones by number. Keep the console open. Switch playback to CABLE Input
  **after** startup; **restore headphones before quitting**. See
  [routing](../../docs/WINDOWS.md#route-audio).
- **Linux x86-64:** target Ubuntu 24.04 or equivalent, with PipeWire,
  WirePlumber, `pactl`, `pw-cli`, GNU `timeout`, GTK 3, WebKitGTK 4.1 and
  X11/XWayland. Do not run alongside Decky Ear Tuner. Extract with
  `tar -xzf Ear-Tuner-Linux-x86_64.tar.gz` and run
  `./Ear-Tuner-x86_64.AppImage`. If FUSE is unavailable, add
  `--appimage-extract-and-run`. This is not a SteamOS package.

The adjacent SHA-256 file checks the inner archive. The workflow unpacks each
build and runs `--smoke` against read-only audio settings and temporary desktop
options before upload. It checks rendering, native menu communication, hiding
and reopening when available, and closing with background operation off. It does
not capture audio, test drivers or register a login item.

Pull requests to `main` that change desktop or shared code run the desktop and
headless checks without publishing downloads.

## Closing and recovery

**Minimize** to keep listening. **Close** hides the controls by default on Mac
and quits by default on Windows and Linux. Open the equalizer icon in the macOS
menu bar or right-click the tray icon on Windows or Linux. The same controls are
available in the app menu on Mac and Windows and under **Desktop menu** on
Linux. The menu shows audio status and offers:

- On Mac, **Enable Ear Tuner** starts capture and **Disable Ear Tuner** releases
  it. On Windows and Linux **Enable processing** or **Bypass processing**
  changes the saved power setting without disconnecting the route.
- **Keep running on close** makes Close hide the controls and stop the listening
  sample. Choose **Show Ear Tuner** to reopen the same session. On Mac this
  option removes Ear Tuner from the Dock and Command-Tab; use the menu bar
  equalizer to reopen it or quit. On Linux this requires an XEmbed tray; without
  one Close quits. Losing tray access on Windows or Linux brings hidden controls
  back.
- **Launch at login** (off by default) starts the packaged app with its window
  visible at the next sign-in. This is independent of Close. Put the app in a
  stable location first. The option is unavailable for source builds, a
  translocated Mac app or a Linux executable outside its AppImage. Uncheck it
  before moving or deleting the app. OS login item settings can block launch.
- **Quit Ear Tuner** stops the host and releases audio, even when background
  operation is enabled. No always-running system service is installed.

After sleep or a device interruption the host checks the audio connection and
reapplies the last confirmed settings. Disabling Ear Tuner on Mac or choosing
**Stop Audio** on Linux cancels retries. If a window crashes after loading
settings, the host keeps audio running and reopens the controls once. If the
replacement fails, or a window never loads settings within 30 seconds, the host
reports the error and shuts down.

On Windows, login and reconnect use only the saved VB-CABLE and headphone IDs.
Use **Refresh** and **Switch output** to change headphones explicitly. If the
host stops while playback is routed to CABLE Input, switch playback back to
physical headphones. Ear Tuner cannot change that route.

## Reproduce

For the offline probe, complete the [EACP checkout](#build-from-source) first.
From the repository root, run the commands below. On Ubuntu 22.04 install
`libcurl4-openssl-dev` and `g++-12` and set `CC=gcc-12 CXX=g++-12` in the
environment. The runner's Clang 14 could not compile Miro's aggregate
construction. The experiment pins five dependencies that otherwise follow moving
branches.

```sh
cmake -S experiments/eacp -B tmp/probe -DEACP_SOURCE="$PWD/tmp/eacp" -DCMAKE_BUILD_TYPE=Release
cmake --build tmp/probe --config Release --parallel 4
ctest --test-dir tmp/probe -C Release --repeat until-fail:50 -V
```

Each run launches a fresh child, processes 4,000 synthetic stereo frames at 48
kHz with the
[existing processor](../../src/native/core/ear_tuner/ear_tuner_processor.h),
checks the left channel changes then fades back to dry while the right stays
unchanged, receives a fixed completion message and waits for a clean exit. CTest
bounds the entire probe to five seconds. That is not an application shutdown
deadline: the IPC read and process wait can block. The child exits voluntarily;
this does not reproduce a hung service.

### Native macOS window with Core Audio

Follow the [macOS prerequisites and audio safety notes](../../docs/MACOS.md).
After checking out EACP as above and installing the
[frontend dependencies](../../docs/DEVELOPERS.md), run:

```sh
pnpm run build:macos:window
pnpm run start:macos:window
```

After building, you can also double-click `Ear Tuner.command` in this folder.
This is a source prototype, not a signed app bundle. Start with stereo
headphones at low volume. The window opens on a dedicated loopback port with
your saved tuning and capture off, including at login. Choose **Enable Ear
Tuner** and allow system audio capture if macOS prompts. Do not run the browser
launcher alongside it. Use **Quit Ear Tuner** or Ctrl+C in the launcher to stop
the host. If startup fails, check the launcher terminal and
`~/Library/Logs/Ear Tuner/`.

### Windows window with WASAPI

Use the pinned EACP checkout above, `pnpm install --frozen-lockfile` and the
[Windows prerequisites](../../docs/WINDOWS.md), including VB-CABLE. Install the
Microsoft Edge WebView2 Runtime if it is missing. Run in PowerShell:

```powershell
pnpm run build:windows:window
pnpm run start:windows:window --list-devices
pnpm run start:windows:window --input '<CABLE Output UID>' --output '<headphone UID>'
```

Follow the [Windows routing steps](../../docs/WINDOWS.md#route-audio). **Restore
playback to physical headphones before quitting.** Closing the native window
quits unless background operation is enabled and the tray is available.
Disabling DSP leaves the bridge running. No driver is installed by the launcher.

### Linux desktop with PipeWire

Run as your regular desktop user, without Decky or another Ear Tuner instance
running. Use the pinned EACP checkout above, Python 3.10+, PipeWire,
WirePlumber, `pw-cli`, `pactl`, and a working X11 session or XWayland. The audio
process is native Linux; WebKitGTK uses X11, not pure Wayland. For Ubuntu 24.04
see the [CI package list](../../.github/workflows/eacp.yml) for development
headers. CI force-stops a disposable host on an isolated PipeWire daemon and
checks that its helper exits and removes the socket before relaunch. CI uses
`stalonetray` under Xvfb to test hiding and reopening the window; it is not a
runtime requirement. Use CMake 3.31 or newer, not Ubuntu 24.04's stock 3.28.
With headphones connected at low volume, run:

```sh
pnpm install --frozen-lockfile
pnpm run build:linux:window
pnpm run start:linux:window
```

The host starts its own PipeWire child and uses a private runtime directory for
the control socket. It does not install a system service. Settings live in
`$XDG_CONFIG_HOME/ear-tuner` (default `~/.config/ear-tuner`). Try **Stop Audio**
and **Start Audio**, switch outputs and confirm normal playback after quitting.
Check that closing without a tray quits and that losing the tray while hidden
reopens the controls. Test logout/login with and without launch at login. Do not
run the Decky installer or toggle the Decky plugin during this test.

Without WebKitGTK or XWayland, build only `decky_ear_tuner_backend` and
`pnpm run build:web`, then run `pnpm run start:linux:window --browser`. Open the
printed loopback URL and use Ctrl+C in the terminal to stop audio.

### Offline WebView test

On macOS, after [frontend setup](../../docs/DEVELOPERS.md), leave port 5173 free
and run:

```sh
cmake -S experiments/eacp -B tmp/gui -DEACP_SOURCE="$PWD/tmp/eacp" -DEACP_BUILD_GRAPHICS=ON -DCMAKE_BUILD_TYPE=Release
cmake --build tmp/gui --target desktop --parallel 4
pnpm run build:web
node experiments/eacp/smoke.mjs
```

The smoke test briefly opens a native window, serves the real React build on
loopback with read-only fixture settings, and checks both the settings request
and rendered controls. It does not write preferences or launch Python. For
manual use, run `tmp/gui/desktop` only when your own trusted desktop server is
already listening on `127.0.0.1:5173`. Closing this window does **not** stop
that server or its audio host.

## Decision

Prefer native windows with the shared React controls for now. EACP's
[widget layer](https://github.com/eyalamirmusic/eacp/tree/fcac71bd390552fcd25fcd82cd09afbdf935d81d/Lib/eacp/UI)
draws its own controls on a GPU surface, not an OS-native control hierarchy. It
supports keyboard focus, but screen-reader integration needs demonstration.
React keeps one implementation for focus settings, persistence and listening
samples. The desktop can have its own layout without copying Decky's panel.

Before choosing a toolkit, compare a toggle, a per-ear slider and a focus
selector with keyboard-only navigation, 200% scaling and VoiceOver, Narrator and
Orca. Measure launch time, resident memory and idle CPU including helper
processes. Test WebView media playback and device changes separately. If the
WebView fails accessibility or pure Wayland is required, compare platform
widgets or a native toolkit before rewriting the entire UI.

- **Desktop:** The React controls rendered on macOS, Windows and Linux. Keep the
  current control API until settings persistence, permission prompts, keyboard
  and screen-reader navigation, sample playback, tray/quit behavior and recovery
  from device changes work. Windows needs WebView2; Linux needs a compatible
  WebKit runtime. The headless test does not exercise those.
- **Decky:** Keep Decky's UI and the existing Python coordinator. EACP can
  supervise a child it owns, but adopting it here would require a native
  supervisor or moving ownership out of Python. A named IPC channel is not a
  replacement for authenticated control, process identity checks or recovery
  after a plugin reload. Do not ship this test protocol or run IPC on the audio
  thread. Check the actual packaged executable and dependency licenses before
  considering a new binary. Probe size is not incremental plugin size.
- **On-demand audio:** Test independently of EACP. The existing 20 ms ramp
  happens inside a running stream. It cannot mask a PipeWire graph disconnect.
  Compare warm bypass with delayed stop on SteamOS while playing continuous
  audio, measuring dropouts, idle use, re-enable latency and unload time. Keep
  disabled settings editable and prevent health checks from relaunching an
  intentionally stopped engine. Windows must continue forwarding audio while
  VB-CABLE is the playback endpoint. Keep Core Audio taps, WASAPI and PipeWire
  in their existing adapters.
