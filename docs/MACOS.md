# macOS desktop (experimental)

This branch adds a standalone browser UI backed by the same settings,
application coordinator, control API, and C++ DSP as the Decky plugin. Decky,
PipeWire, and third-party audio drivers are not required.

## Prerequisites

- macOS 14.2 or later, Xcode Command Line Tools, CMake, and Python 3.10 or
  later.
- Node.js and pnpm matching the [developer guide](DEVELOPERS.md).
- Stereo headphones or another stereo output. Start at a low listening volume.

This is a source-checkout desktop host, not a signed/notarized application or
installer. Live system-audio validation is required before release.

For the optional
[native EACP window](../experiments/eacp/README.md#native-macos-window-with-core-audio),
use its separate build and launch instructions instead of the browser steps
below. Both use the same audio backend, settings and single-instance lock.

## Native Mac app

Open Ear Tuner and adjust your profile. It starts **off**, even at login or when
an earlier session used audio. Editing your profile needs no audio access. Turn
on **Enable Ear Tuner** in the window or equalizer menu to process the current
output. macOS may ask for system audio recording permission. Turning Ear Tuner
off releases capture and leaves the controls available.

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

### Comparing spatial playback

For a source-build listening experiment, build the two backends from the
repository root. Both use SIMD; only the second enables the 64-frame spatial
limiter.

```bash
MACOSX_DEPLOYMENT_TARGET=14.2 cmake -S native -B native/build-current/compare-standard \
  -DCMAKE_BUILD_TYPE=Release -DEAR_TUNER_ENABLE_SIMD=ON \
  -DEAR_TUNER_ENABLE_SPATIAL_LIMITER=OFF
MACOSX_DEPLOYMENT_TARGET=14.2 cmake -S native -B native/build-current/compare-spatial64 \
  -DCMAKE_BUILD_TYPE=Release -DEAR_TUNER_ENABLE_SIMD=ON \
  -DEAR_TUNER_ENABLE_SPATIAL_LIMITER=ON -DEAR_TUNER_SPATIAL_DELAY_FRAMES=64
cmake --build native/build-current/compare-standard --target ear_tuner_macos
cmake --build native/build-current/compare-spatial64 --target ear_tuner_macos
```

Quit Ear Tuner completely, then start the normal native window launcher:

```bash
bash 'experiments/eacp/Ear Tuner.command'
```

When both builds are present, **Experimental > Spatial limiter** switches
between them. It starts off for each app launch, keeps your saved profile, and
restarts capture if Ear Tuner is enabled, which may briefly interrupt sound.
Compare the same passage at the same low volume. Comfort and stereo linking
start off in both Mac backends. The spatial build's 64-frame lookahead adds
about 1.33 ms at 48 kHz to both ears, not total system latency. The limiter is
experimental and is not a hearing-safety guarantee.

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
# Or, listen to a continuous tone through enable and disable:
pnpm run test:macos:live --transition
```

The standard test plays one-second, -40 dBFS stereo tones. It compares a dry
callback (both modes Off) with Strong Quiet Sounds, checks the new output if
requested, simulates wake while on and off, and checks disable, re-enable and
quit. The live probe counts non-silent stereo frames that pass unchanged or
increase by more than 25% in both channels. With the experimental spatial
limiter, the probe aligns the reference with the 20- or 64-frame playback delay
before comparing samples. Each measurement requires at least a quarter second of
matching frames from the same owned process. No captured samples are saved. The
test uses temporary settings, never changes the default output, and prints
native startup and cleanup diagnostics on exit.

The transition check plays a continuous -40 dBFS tone while enabling and
disabling capture twice. Listen for interruptions at the logged transitions. The
reported times measure control requests, not the duration of any audio dropout.
The test stops the tone and releases capture on exit, uses temporary settings,
and does not record audio.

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
