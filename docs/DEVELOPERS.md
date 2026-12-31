# Developer guide

This repository contains shared audio processing, application logic, and Linux,
macOS, and Windows hosts. Desktop development does not replace testing audio on
the target device.

## Setup

The frontend needs Node.js 22.22.2 or newer in the 22.x line, or 24.15.0 or
newer in the 24.x line, and pnpm 9.15.9. The Python code requires Python 3.10 or
newer; the Windows host requires Python 3.12 or newer. On macOS or Linux, clone
the repository and install dependencies:

```bash
git clone https://github.com/collinschupman/ear-tuner.git
cd ear-tuner
corepack enable
pnpm install --frozen-lockfile
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
```

Use `pnpm run typecheck` for TypeScript 7. The `typescript` alias keeps the
TypeScript 6 API available to tooling. The scoped CommonJS plugin override
removes the old `glob` dependency chain from Decky's Rollup preset. Recheck it
when updating `@decky/rollup`. Validate pnpm's generated lockfile with
`pnpm install --frozen-lockfile`, not Prettier.

Windows setup and PowerShell commands are in the [Windows guide](WINDOWS.md).
Native builds also need CMake, a C++ toolchain, and platform-specific
dependencies; see the guides below.

## Platform development

For the optional [EACP desktop windows](../experiments/eacp/README.md),
including the
[standalone Linux host](../experiments/eacp/README.md#linux-desktop-with-pipewire),
use the experiment's pinned checkout and platform-specific build instructions.

- **Linux:** the [native guide](../native/README.md) covers the PipeWire
  backend, builds, diagnostics, and tests. Steam Deck integration and releases
  are maintained in the separate
  [Decky plugin repository](https://github.com/collinschupman/decky-ear-tuner-plugin).
- **macOS:** the experimental [macOS desktop host](MACOS.md) uses Core Audio.
- **Windows:** the experimental [Windows desktop host](WINDOWS.md) uses WASAPI
  and a separately installed VB-CABLE driver.

Both desktop hosts are source-built previews and require real-device audio
validation.

## Browser preview

The browser and native desktop windows use the same
[HTML controls](../src/frontend/test-web/preview_ui.tsx) and
[desktop layout](../src/frontend/test-web/preview.css) around the shared Decky
settings panel. Click a focus row or strength label to change it, or use the
slider with the keyboard. Wider windows show the ears side by side. On Windows,
choosing headphones only stages the selection; **Switch output** applies it. See
[Windows routing](WINDOWS.md#route-audio) before testing.

For frontend development, start the UI and its local Python API:

```bash
source .venv/bin/activate
pnpm run dev
```

Open the address printed by Vite, usually <http://127.0.0.1:5173/>. Stop both
processes with Ctrl+C.

**The preview uses the real backend, not a mock.** On Linux, it restores saved
settings and may start or restart the audio service. Don't run it alongside the
installed plugin or another Ear Tuner instance. On macOS, you can inspect the UI
through the preview command, but that command still uses the Linux service. For
experimental macOS audio processing with Core Audio process taps and the shared
browser UI, use the separate [macOS desktop host](MACOS.md). The optional
preview API is a development interface, not an authenticated user service. Run
it only on a trusted local machine; do not expose it to a network. The installed
Decky plugin uses Decky's RPC instead.

## Project map

| Area                              | Source           |
| --------------------------------- | ---------------- |
| Shared UI and browser adapters    | `src/frontend/`  |
| Settings and application behavior | `src/ear_tuner/` |
| Reusable DSP                      | `src/dsp/`       |
| Native core and platform adapters | `src/native/`    |

The [architecture guide](ARCHITECTURE.md) describes the shared core and each
host. See the [native guide](../native/README.md) for DSP, diagnostics, and
advanced native testing.

## Tests and contributions

Run the checks relevant to your changes and add regression tests where useful.
The [contributing guide](../.github/CONTRIBUTING.md) has the setup and canonical
pre-review checks. The platform guides include their respective audio validation
procedures.
