# EACP feasibility experiment

EACP remains optional. The offline probes do not open an audio device. The macOS
window launcher below uses the real Core Audio host. The regular browser
launcher, Decky package and shared C++17 DSP do not require EACP.

## Reproduce

From the repository root, use CMake 3.31+, a C++20 compiler and Git. First
configuration downloads dependencies. On Ubuntu 22.04 install
`libcurl4-openssl-dev` and `g++-12` and set `CC=gcc-12 CXX=g++-12` in the
environment. The runner's Clang 14 could not compile Miro's aggregate
construction. The experiment pins five dependencies that otherwise follow moving
branches.

```sh
git clone https://github.com/eyalamirmusic/eacp.git tmp/eacp
git -C tmp/eacp checkout --detach fcac71bd390552fcd25fcd82cd09afbdf935d81d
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
headphones at low volume. Allow system audio capture if macOS prompts. The
launcher restores the existing desktop settings, starts the Core Audio host,
then opens the window on a dedicated loopback port. Do not run the browser
launcher alongside it. Use **Stop Audio** to release the tap and **Start Audio**
to resume. Disabling processing alone keeps dry passthrough. Close the window or
press Ctrl+C in the launcher to stop the host. If startup fails, check the
launcher terminal and `~/Library/Logs/Ear Tuner/`.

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

- **Desktop:** Prototype the window first. The macOS smoke test passed. Keep the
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
