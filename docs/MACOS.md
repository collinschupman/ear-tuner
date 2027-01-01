# macOS desktop (experimental)

The native window and browser UI use the same Core Audio backend and shared C++
engine. Neither requires Decky, PipeWire, or third-party audio drivers.

## Prerequisites

- macOS 14.2 or later, Xcode Command Line Tools, CMake, and Python 3.10 or
  later.
- Node.js and pnpm matching the [developer guide](DEVELOPERS.md).
- Stereo headphones or another stereo output. Start at a low listening volume.

These instructions cover development builds, not Desktop Preview 1. Live
system-audio validation is required before release.

For the optional
[native EACP window](../experiments/eacp/README.md#native-macos-window-with-core-audio),
use its separate build and launch instructions instead of the browser steps
below. Both use the same audio backend, settings and single-instance lock.

## Native Mac app

For an Apple silicon disk image, quit any running copy, open the DMG, drag **Ear
Tuner** to **Applications**, eject the image and launch the app from
Applications. Replace the old copy when upgrading. No extra driver, Python
installation or system extension is needed. If macOS blocks a build, stop rather
than changing security settings. The public Desktop Preview 1 download is still
a [different, older ZIP](README.md#macos).

Open **Getting started on Mac** in the app for the first listening steps. Open
Ear Tuner and adjust your profile. It starts **off**, even at login or when an
earlier session used audio. Editing your profile needs no audio access. Turn on
**Enable Ear Tuner** in the window or equalizer menu to process the current
output. macOS may ask for system audio recording permission. Turning Ear Tuner
off releases capture and leaves the controls available.

The source build shows the output name reported by Core Audio when available.
For a comparison without restarting the listening sample, select **None** for
the ear you're tuning, then switch back. This bypasses the adjustment but keeps
capture active. Turn **Enable Ear Tuner** off to stop capture and the sample.

The first start allows up to 45 seconds for audio to become ready, including
time spent answering macOS. Quit interrupts that wait. If access is denied or
times out, resolve the permission in **System Settings > Privacy & Security >
Screen & System Audio Recording** and enable again. A failed first start does
not retry in the background. After a successful start, reconnect attempts have a
10-second readiness timeout.

If a Bluetooth call switches an active output to mono, Ear Tuner releases the
tap and waits for stereo. You can adjust your profile while paused. Turning off
cancels resumption. Trying to enable for the first time on mono leaves Ear Tuner
off until you explicitly retry on stereo. This is a format check, not headphone
detection.

Close hides the window by default. Choose **Show Ear Tuner** from the menu bar
equalizer to reopen it. **Quit Ear Tuner** stops processing and removes the
icon. See the
[native build instructions](../experiments/eacp/README.md#native-macos-window-with-core-audio).

### Package a local Mac build

On Apple silicon, complete the
[EACP checkout](../experiments/eacp/README.md#build-from-source) and activate
your Python virtual environment. From the repository root:

```sh
python3 -m pip install pyinstaller==6.16.0
pnpm run package:macos
cd tmp/packages
shasum -a 256 -c Ear-Tuner-macOS.zip.sha256 Ear-Tuner-macOS.dmg.sha256
```

The command rebuilds the app, checks the launcher and native helpers against the
macOS 14.2 deployment target, and smoke-tests the unpacked ZIP without capturing
audio. It also creates and verifies a disk image with the same app, an
Applications shortcut and `Start Here.txt`. The app is ad-hoc signed, not
notarized. If macOS blocks it, leave security settings in place. Neither archive
is published by this command.

The packaging check also mounts the DMG read-only, copies the app to a temporary
Applications folder, ejects the image, verifies the copied signature and
launches the offline smoke test from that copy. It does not install into
`/Applications`.

### Local filter comparison

After native window setup, build the experimental helper separately:

```sh
pnpm run build:macos:window
cmake -S native -B tmp/live -DCMAKE_BUILD_TYPE=Release -DCMAKE_OSX_DEPLOYMENT_TARGET=14.2 \
  -DEAR_TUNER_MAC_FILTER_TEST=ON -DEAR_TUNER_ENABLE_SIMD=OFF
cmake --build tmp/live --target ear_tuner_macos
python3 experiments/eacp/package.py --mac-filter-test
```

Quit other Ear Tuner instances and open `tmp/live-test/Ear Tuner.app`. Start at
low volume, play any Mac audio and enable Ear Tuner. Choose a non-None focus and
switch between **Current** and **Bilinear**. Both scalar compressor paths stay
warm and crossfade over 20 ms before the shared limiter. Settings are identical,
not loudness matched. Nothing records or saves the audio. Turn off Ear Tuner to
stop monitoring. The test uses a separate tuning profile and starts with Current
on each launch. The normal helper has no filter switch.

### Prepare a signed Mac distribution

Use a clean Apple silicon release checkout with the same build prerequisites.
Install a **Developer ID Application** certificate with its private key in
Keychain. Use `xcrun notarytool store-credentials` interactively to create a
Keychain profile. Do not put credentials in the repository or command line.

```sh
export EAR_TUNER_SIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
export EAR_TUNER_NOTARY_PROFILE="ear-tuner-notary"
export EAR_TUNER_MAC_VERSION="1.0.0" # example; use the intended release version
pnpm run package:macos:distribution
```

This opt-in command sends the signed app archive and disk image to Apple for
notarization. It requires a valid identity, signs the native helpers and bundle
with hardened runtime, staples and validates both tickets, and checks
Gatekeeper. Only the DMG and SHA-256 file go to
`tmp/packages/distribution/<version>/`. Never distribute the local test archives
in `tmp/packages/` as signed builds. No GitHub release is created.

Before linking a public download, follow the
[release checklist](RELEASE_CHECKLIST.md) on a different Mac using a browser
download so Gatekeeper and first-launch permissions are tested. Check macOS 14.2
as well as the current OS. Verify an upgrade keeps tuning, capture starts off,
and uninstalling after turning off Launch at login and quitting leaves normal
playback intact. Keep the experimental label until these checks and live
playback testing pass.

## Browser build and launch

Install the project's normal development dependencies, then:

```bash
pnpm run build:macos
pnpm run start:macos --list-devices
pnpm run start:macos
```

The device list reports names, persistent UIDs, channel counts, and sample
rates. Ear Tuner captures audio sent to the current macOS default output and
plays the processed result through that same output. Use macOS Sound settings to
choose the output you want to listen through; Ear Tuner does not change it. Open
<http://127.0.0.1:5173/> and enable Ear Tuner. A different browser port can be
passed with `--port 5174`.

The equivalent launcher without pnpm is:

```bash
cd src && PYTHONPATH=. python3 -m ear_tuner.macos_desktop
```

Approve macOS's system-audio capture prompt for the launching application (for
example, Terminal). The Core Audio process tap is device-specific: audio routed
to a different per-app output is not included.

## Routing and lifecycle

```text
Applications -> current default output's Core Audio process tap
             -> shared Ear Tuner DSP -> that same output
Browser UI -> Python desktop service -> localhost native control API
```

The backend creates a process-private aggregate device with a tap on the current
default output and that output as its clock source. While the tap is active,
Core Audio mutes the original tapped output to avoid mixing dry and processed
audio. The processed signal is sent to the same endpoint. Ear Tuner never
changes the system default output, application routing, or the output device's
sample rate.

When the macOS default output changes, the backend exits and the desktop health
monitor restarts it against the new endpoint. Disconnecting the output, changing
its sample rate or losing callbacks can interrupt the tap. The desktop host
retries the current macOS default and restores the saved profile. It never
changes the system default. Stop with Ctrl+C or **Quit Ear Tuner**. The private
tap and aggregate are removed, and normal audio resumes.

- The separate **browser launcher** starts capture on launch. Disable there for
  dry passthrough, or use **Stop Audio** to release the tap and **Start Audio**
  to resume. The native Mac app uses just one power switch instead.
- To capture app audio routed somewhere other than the macOS default output,
  change that app's output route back to the default output.
- Only one desktop instance per user is allowed. Startup checks that native
  diagnostics match its child PID and random session before applying settings.
  The audio helper watches a pipe owned by the host and exits if the host dies.
  Hiding the window or replacing a crashed window does not close this pipe.
- In the native window, **Keep running on close** is on by default when the menu
  bar is available. Turn it off to restore the Dock icon and quit on close.
  **Launch at login** is a separate opt-in for a packaged app in a stable
  location. It adds
  `~/Library/LaunchAgents/com.collinschupman.EarTuner.preview.login.plist`
  without `KeepAlive`; uncheck it to remove the entry.

Settings are stored in `~/Library/Application Support/Ear Tuner/settings.json`.
Logs are in `~/Library/Logs/Ear Tuner/desktop.log` and `native.log`. Missing
devices, unsupported output formats, permissions, and control-port conflicts are
startup failures, not simulated audio success.

If enabling fails, the window stays available. Check the selected stereo output
and system audio recording permission, then turn Ear Tuner on again. The browser
launcher reports startup failures in the terminal.

## Validation

### Automated desktop checks

With the
[native window prerequisites](../experiments/eacp/README.md#native-macos-window-with-core-audio)
in place, run `pnpm run test:macos` from a signed-in Mac desktop. This builds
the app, checks the Core Audio callback against synthetic buffers and exercises
the desktop host with simulated devices, including an output handoff, a
stereo-to-mono call, permission delay/denial and a silent stream. It force-stops
a disposable test host and checks that the native helper exits in its audio-free
`--check-host` mode. It opens, hides, reopens and closes the native window using
a temporary saved-on profile. It cannot launch the audio backend, play tones or
request recording access.

### Optional live check

After the offline build, quit Ear Tuner, pause other audio and set a low
listening volume. **Only run this when ready to process system audio.** The
source launcher may need its own macOS system audio recording permission,
separate from the packaged app. Choose one command:

```bash
pnpm run test:macos:live
# Or, with a 30-second window to manually switch the default stereo output:
pnpm run test:macos:live --switch-output
```

The test plays one-second, -40 dBFS stereo tones. It compares a dry callback
(both modes Off) with Strong Quiet Sounds, checks the new output if requested,
simulates wake while on and off, and checks disable, re-enable and quit. The
live probe counts non-silent stereo frames that pass unchanged or increase by
more than 25% in both channels. Each measurement requires at least a quarter
second of matching frames from the same owned process. No captured samples are
saved. The test uses temporary settings, never changes the default output, and
prints native startup and cleanup diagnostics on exit.

Core Audio diagnostics expose `maximum_nanoseconds` and `deadline_misses` per
native process. Each successful callback is timed against its own frame count
divided by the sample rate. The live probe reports the session maximum and fails
if the overrun count rises during a tone. These are processing durations, not
scheduling delays, end-to-end latency or audible dropout counts.

These checks measure the callback, not what reached your ears. Listen for
silence, doubled audio or dropouts, and confirm the off references sound the
same. Physical sleep/wake, actual device changes and packaged-app permission
prompts still need a person.

For packaged testing, wait more than 10 seconds before approving the first
system audio prompt. Separately check denial and retry where permissions allow.
During a headset call, confirm that speech remains audible when stereo is
unavailable, that tuning resumes when stereo returns, and that switching off
during a second call prevents resumption. These checks require real devices; the
offline helper cannot verify what plays through a headset.

### Individual development checks

```bash
cmake -S native -B native/build-current -DCMAKE_BUILD_TYPE=Release
cmake --build native/build-current
ctest --test-dir native/build-current --output-on-failure
(cd src && PYTHONPATH=. ../.venv/bin/python -m unittest tests.test_macos_service tests.test_desktop_server -v)
pnpm run typecheck
pnpm test
```

Native tests cover planar/interleaved stereo, channel isolation, invalid
buffers, partial frames, arithmetic-overflow layouts, latched errors, and shared
DSP/control behavior. The deterministic stress matrix compares callback output
with the portable processor across four sample rates and block sizes from one
frame through the 16,384-frame limit. Concurrent control updates are checked for
stereo isolation.

Python tests cover owned-process readiness, startup failure, cancellation,
shutdown, and desktop HTTP lifecycle. Controlled helper processes and real
localhost HTTP requests additionally exercise concurrent starts/stops, readiness
deadlines, forced termination, crash/restart recovery with saved controls, and
malformed/foreign diagnostics. These helper processes simulate the native
protocol; they do not exercise audio devices.

For sanitizer runs, see the [native guide](../native/README.md).
AddressSanitizer/UndefinedBehaviorSanitizer can exercise the callback tests;
ThreadSanitizer checks the concurrent control case, and RealtimeSanitizer checks
that callbacks avoid prohibited real-time operations. RealtimeSanitizer requires
a supporting Clang distribution; Apple's compiler may not provide its runtime.
Select that same compiler for both `CMAKE_CXX_COMPILER` and
`CMAKE_OBJCXX_COMPILER` when configuring an instrumented macOS build.

For real-device acceptance, test the listening sample and another application,
per-ear settings, dry passthrough, extended playback without dropouts, default
output changes, device disconnect/reconnect, permission denial, duplicate
launches, and Ctrl+C/SIGTERM cleanup. Sleep and wake while playing and while
explicitly stopped. Test menu power, close/reopen, Quit and both login settings
across sign-in. Confirm that no private aggregate remains and that normal output
resumes when Ear Tuner stops.
