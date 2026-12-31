# Architecture

Ear Tuner separates reusable audio processing from application behavior,
platform audio backends, and user interfaces. This repository contains the
shared core, Linux/PipeWire backend, and experimental macOS and Windows desktop
hosts. The separate
[Decky plugin repository](https://github.com/collinschupman/decky-ear-tuner-plugin)
owns Steam Deck integration and releases.

## Source modules

```text
src/dsp/
  Reusable DSP algorithms, policies, and DSP-focused tests.

src/native/core/ear_tuner/
  Platform-independent Ear Tuner behavior, control state, and DSP composition.

src/native/core/http/
  Platform-independent parsing of the versioned control request.

src/native/platform/posix/http/
  POSIX socket transport for the native control API.

src/native/platform/linux/pipewire/
  PipeWire smart-filter streams and real-time audio transfer.

src/native/platform/linux/main.cpp
  Linux/PipeWire runtime startup and shutdown.

src/native/platform/macos/
  Core Audio process tap and output adapter.

src/native/platform/windows/
  WASAPI audio bridge and desktop runtime.

src/ear_tuner/
  Python settings validation, application coordination, and platform services.

main.py
  Root Decky entrypoint, Python import setup, lifecycle, and RPC.

service.sh
  Native runtime lifecycle and readiness checks.

src/frontend/decky/
  Production Decky UI shipped with the plugin.

src/frontend/test-web/
  Browser adapters for the shared production UI.
```

The intended dependency direction is:

```text
dsp
  ^
  |
ear_tuner_core
  ^
  |
native platform adapter and runtime
  ^
  |
Python application coordinator and host lifecycle
```

The `src/dsp/` and `src/native/core/` modules must remain independent of
PipeWire, POSIX sockets, Decky APIs, filesystem state, and plugin persistence.
Platform adapters compose the portable core with each host's audio and transport
APIs.

## Linux and Decky runtime flow

1. The Decky UI calls `main.py` through `@decky/api`.
2. `main.py` persists settings and starts or stops `service.sh`.
3. `service.sh` launches the native PipeWire runtime without changing the
   default sink or moving application streams.
4. The native runtime publishes a paired WirePlumber smart filter: an
   application-facing `Audio/Sink` stream and an automatically scheduled
   `Stream/Output/Audio` stream. A lock-free stereo buffer carries processed
   audio between them.
5. WirePlumber owns both external routes, so applications pass through Ear Tuner
   while the selected physical output remains visible and follows normal system
   policy. The plugin watches the effective default sink and restarts the filter
   when that output changes, then reapplies the persisted DSP state. The native
   runtime exposes the versioned local HTTP control API.
6. Disabling Ear Tuner ramps to the dry signal while keeping the smart filter
   active. Disabling or reloading the Decky plugin, explicit stop, and uninstall
   stop the backend, which removes its filter nodes without changing the
   selected physical output.

## Shared settings

The [settings controller](../src/frontend/decky/settings.ts) outlives the
controls panel. Opening the controls, returning from the Guide, reopening Quick
Access, and refocusing the window read settings without applying them. A late
read cannot replace an edit made while it was pending. Local storage is a
fallback when the coordinator cannot be reached, not a source of automatic
writes.

Only user edits schedule writes. Enable, Disable, and focus mode changes skip
the 150 ms delay used to group strength and separate-ear changes. Leaving the
panel flushes pending edits. One write runs at a time; edits made during it
remain visible across panel remounts.

Both Decky RPC and desktop `POST /api/ear-tuner` send the proposed profile with
an `expected` field containing the previous six settings. The coordinator
compares that snapshot with the saved profile under the same lock used for
applying and persisting changes. It rejects a mismatch before touching audio or
storage. The snapshot is never stored or sent to the native engine. Older
callers that omit `expected` retain their unconditional write behavior.

After an unconfirmed write the UI reads back the profile. An exact match with
the proposed profile confirms the write, so queued edits such as Disable still
run. If another controller saved a different profile, the UI displays that
profile and an alert instead of replaying stale edits. Otherwise it rolls back
rejected changes without undoing newer edits. The coordinator serializes updates
with recovery, stop, and uninstall; the desktop server dispatches calls from all
HTTP threads to one event loop. Stop and uninstall prevent later health polls
from restarting the service.

## Desktop runtime flows

The experimental desktop hosts serve the browser UI through a Python service.
They own their native audio processes and do not use the Decky entrypoint. Linux
reuses only the service script's output probes, with a timeout.

Audio startup applies the profile without changing it if startup fails. After a
backend restart, a failed settings apply is retried on the next health check
without restarting a healthy backend. A confirmed edit, including Disable,
supersedes the retry. The [desktop monitor](../src/ear_tuner/desktop_audio.py)
checks every two seconds. A gap of five seconds or more across that sleep
triggers revalidation and a fresh settings apply without replacing a healthy
route. Losing and regaining a known output also triggers recovery, even when the
ID is unchanged. A login launch can wait visibly for unavailable devices; manual
startup still reports a failure. The native Mac window always starts with
capture off. Power is session-only: the host saves tuning while off, starts Core
Audio only on a confirmed off-to-on request, and releases the tap on disable.
The monitor cannot restart capture while off. If a combined tuning and power
change cannot be saved, the host stops any capture it just started, but never
undoes a successful Disable. A replacement window refreshes its profile when the
settled audio status disagrees with the displayed power state.

In native window mode, a successful settings read marks the window ready. A
nonzero exit after that point allows one replacement window on the same server
and audio session. Each window has 30 seconds to load settings. Close quits
unless background operation is enabled and the user has a way back to the
window. Quit, startup failure, timeout, or a second failure shuts down the host.
Offline smoke tests never retry. Closing a browser tab does not stop a
standalone browser server.

The native [menu](../experiments/eacp/desktop.cpp) sends bounded, asynchronous
requests to the host. Only the current window receives the per-launch menu
token. The web page cannot register login items; the Linux page can request a
native menu, not select a command. Menu power changes use the same guarded
profile updates as the UI. A status or tray failure reopens hidden controls. On
Mac, background mode uses the accessory activation policy while the status item
is available. Losing the item or disabling background mode restores the Dock
icon.

[Desktop options](../src/ear_tuner/desktop_options.py) are separate from the
six-field profile. Close-to-background defaults on for the native Mac window and
off elsewhere. Launch at login is independently opt-in. Login registers the
packaged host with `--login`, never the WebView child: a per-user,
run-once-at-load LaunchAgent on macOS, a current-user Run entry on Windows, or
XDG autostart using the original AppImage on Linux. These are not
restart-on-exit services.

- **Linux:** the desktop host owns a PipeWire filter with a private control
  socket. The filter exits when the host's lifetime pipe closes. Decky starts
  the same backend without `--watch-host` and manages its own lifetime. See the
  [EACP guide](../experiments/eacp/README.md#linux-desktop-with-pipewire).
- **macOS:** a private Core Audio process tap captures audio sent to the default
  output. The native runtime processes it and plays it through that same output.
  The desktop service restarts the backend when the default output changes. See
  [MACOS.md](MACOS.md) for routing and validation.
- **Windows:** applications play to VB-CABLE; the WASAPI bridge captures its
  output, processes it, and renders to the selected physical output. The user
  selects and restores the Windows playback route. An output switch checks the
  previous selection under the lifecycle lock and commits the new pair only
  after successful audio startup and settings apply. Failure restores the last
  confirmed target. See [WINDOWS.md](WINDOWS.md) for routing and validation.

## Build targets

- `ear_tuner_dsp`: header-only CMake interface target for reusable DSP.
- `test_dsp`: tests owned by the DSP module under `src/dsp/`.
- `ear_tuner_core`: portable Ear Tuner control and DSP composition library.
- `test_core`: platform-agnostic control, parsing, and DSP composition tests.
- `ear_tuner_posix_http`: POSIX socket HTTP control transport.
- `ear_tuner_linux_pipewire`: Linux PipeWire smart-filter adapter.
- `decky_ear_tuner_backend`: Linux/PipeWire runtime executable.
- `ear_tuner_macos`: macOS Core Audio runtime executable.
- `ear_tuner_windows`: Windows WASAPI runtime executable.

The portable DSP/core targets and tests do not require PipeWire. The POSIX HTTP
transport is separate from the core, and the Linux runtime is only enabled when
the PipeWire development package is available. The macOS and Windows runtime
targets are enabled on their respective platforms.

## Decky packaging boundary

The Decky UI and compiled native runtime ship with the plugin. A release backend
is tracked at `native/build/decky_ear_tuner_backend` because the Deckbrew
builder does not provide PipeWire development libraries; all other native build
output remains ignored. The Python application package ships with the plugin;
frontend source, C++ source, tests, and development tooling do not ship in the
production archive.

A production archive contains:

```text
LICENSE
package.json
plugin.json
main.py
bin/service.sh
py_modules/ear_tuner/
dist/index.js
dist/assets/
bin/decky_ear_tuner_backend
```

Decky reads `package.json` to classify `dist/index.js` as an ES module. Omitting
that file makes Loader evaluate the bundle as a legacy script.

C++ source, tests, and development tooling remain repository-only. Build a
production archive with `pnpm run package:decky`. Packaging requires the Linux
backend target to build successfully before it can use an executable; an
existing tracked binary is not a fallback for missing PipeWire build
dependencies.

The standard frontend/store build stages `src/ear_tuner/` Python modules in
`py_modules/ear_tuner/`, and the service and executable in `bin/`, which the
Decky CLI includes in its archive. Archive packaging uses that staged package;
cached bytecode and runtime credentials are not staged. The root Python
entrypoint supports both layouts. The service prefers the development executable
under `native/build-current/` when present and otherwise uses the packaged or
release executable.

Decky settings travel through public Decky RPC methods, not direct browser
requests to the native service. The Linux Python coordinator and service script
authenticate native requests over a Unix socket in a private per-login runtime
directory. The macOS and Windows desktop hosts currently use an unauthenticated
loopback native control API instead; do not expose their desktop services to a
network. See the native guide for Linux credential permissions and authenticated
diagnostic commands.

See [DEVELOPERS.md](DEVELOPERS.md) for setup and checks, and the
[native backend guide](../native/README.md) for the control API and DSP details.
