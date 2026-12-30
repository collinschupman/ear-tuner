# Windows desktop experiment (unsupported)

The VB-CABLE bridge can process multiple apps together if they all play to
**CABLE Input**. It forwards the result to **one** selected stereo output. Apps
that play directly to another device bypass Ear Tuner.

`Apps -> CABLE Input -> CABLE Output -> Ear Tuner -> selected stereo output`

Switching between wired and Bluetooth stereo outputs is manual. A mono Bluetooth
hands-free profile cannot provide separate left and right channels. **Quitting
or crashing does not undo Windows routing.** If playback is still set to CABLE
Input when the bridge stops, those apps may go silent. Select the physical
device again in Windows Sound settings and restore any per-app output overrides
in Volume mixer.

This source-built prototype uses the existing browser UI, Python application
service, and portable DSP. It is not part of the submitted Decky release, an
installer, or a signed desktop distribution. Live Windows audio acceptance is
still required; cross-compilation alone does not verify driver behavior.

The optional
[EACP window](../experiments/eacp/README.md#windows-window-with-wasapi) uses the
same endpoint selection and audio bridge. Restore normal playback before
quitting. Closing the native window quits by default; **Keep running on close**
requires a working tray. Use **Quit Ear Tuner** to stop it explicitly.

## Requirements and build

- Windows 10/11, x64, stereo headphones.
- [VB-CABLE](https://vb-audio.com/Cable/) installed separately using the
  vendor's instructions, including its requested reboot. Only driver
  installation needs administrator privileges. Ear Tuner does not bundle or
  install the driver.
- Python 3.12+, Node.js supported by the repository, pnpm 9, CMake, and Visual
  Studio Build Tools with **Desktop development with C++** and a Windows SDK.

In PowerShell at the repository root:

```powershell
pnpm install --frozen-lockfile
pnpm run typecheck
pnpm run build:web
cmake -S native -B native/build-current -A x64
cmake --build native/build-current --config Release --parallel
$env:PYTHONPATH = "src"
python -m ear_tuner.windows_desktop --list-devices
```

Stop if any build command fails. Device discovery prints JSON containing `uid`,
`name`, `direction`, and `virtual_cable`. Copy UIDs, not friendly names. Choose
the **capture** endpoint named **CABLE Output (VB-Audio Virtual Cable)** as
input and your physical headphones' **render** endpoint as output:

```powershell
python -m ear_tuner.windows_desktop --input '<CABLE Output UID>' --output '<headphone UID>'
```

Open <http://127.0.0.1:5173/>. `--port` changes only the browser server port;
the native control server uses loopback port 19285. Do not start another Ear
Tuner backend on that port.

## Route audio

1. Connect the selected headphones and start Ear Tuner.
2. In Windows Sound settings, set application/system **playback** to **CABLE
   Input (VB-Audio Virtual Cable)**. The names are intentionally opposite:
   playback goes into CABLE Input and Ear Tuner captures CABLE Output.
3. Keep Windows' **Listen to this device** disabled for CABLE Output. Do not
   route processed output back into any virtual cable or use speakers.
4. Tune using the browser UI. Disabling Ear Tuner bypasses DSP while forwarding
   audio; the native bridge must remain running.
5. Before stopping or disconnecting headphones, restore Windows playback to
   physical headphones. Press **Ctrl+C** in the launcher terminal to stop.
   Closing the browser tab does not stop the launcher.

Ear Tuner never changes system default devices or selects physical microphones.
Input selection requires VB-CABLE's original friendly name. Selecting VB-CABLE
as the processed output is rejected. Other virtual render devices are not
identified automatically: choose physical headphones explicitly.

To change headphones, connect the new pair, select **Refresh**, choose it under
**Headphone output** and press **Switch output**. Expect a brief interruption as
the bridge reconnects. The VB-CABLE input does not change. If the new route
cannot start or be saved, Ear Tuner tries to restore the last confirmed pair. A
disconnected pair is retried, never replaced with speakers or the default
endpoint. To change the cable input, quit and start manually.

Manual startup records the confirmed IDs in
`%LOCALAPPDATA%\Ear Tuner\windows-devices.json`, not in the audio profile.
**Launch at login** in the packaged app reuses exactly that pair without the
console chooser. If either endpoint is unavailable, the window stays open and
reports reconnection. A missing or invalid pair requires manual selection. The
startup entry is `Ear Tuner Preview` under the current user's
`Software\Microsoft\Windows\CurrentVersion\Run` key. Uncheck the option to
remove the entry before moving or deleting the app.

Windows privacy settings may need **Microphone access** and **Let desktop apps
access your microphone** enabled for the virtual recording endpoint. No elevated
launcher is required.

## Runtime and troubleshooting

- Event-driven shared-mode WASAPI capture and render use stereo float32 at 48
  kHz. Windows' high-quality format conversion handles other supported device
  mix rates. Both endpoints must expose stereo capability.
- A bounded, preallocated FIFO runs the existing planar DSP. A separate,
  non-realtime COM thread uses `IAudioClockAdjustment` to correct independent
  device-clock drift within +/-0.5%; no clock adjustment or allocation occurs in
  the DSP/FIFO processing functions.
- The FIFO targets about 20 ms of queued audio in addition to Windows/driver
  buffering. This is not a measured end-to-end latency guarantee. Startup and
  discontinuities re-prime with silence; queue underruns/overflows are reported
  in diagnostics rather than replaying stale audio.
- Device invalidation, unsupported formats, stalled endpoints, and worker
  failures stop the backend. The desktop monitor retries the selected IDs and
  reapplies settings without switching endpoint IDs. Windows/driver routing
  inside a combined speaker/headphone endpoint remains Windows-controlled.
- Settings: `%LOCALAPPDATA%\Ear Tuner\settings.json`.
- Logs: `%LOCALAPPDATA%\Ear Tuner\logs\desktop.log` and `native.log`.
- A per-user Windows byte-range lock prevents concurrent desktop launchers.
  Readiness checks require the owned child PID, session, platform, and live
  audio.
- `http://127.0.0.1:19285/api/v1/diagnostics` reports readiness, FIFO occupancy,
  requested render rate, underruns, overflows, and capture discontinuities.
- If initialization fails, inspect the HRESULT in `native.log`; check that
  Windows Audio is running, both devices are active, recording access is
  allowed, and no application has taken either device exclusively.

## Validation

```powershell
ctest --test-dir native/build-current -C Release --output-on-failure --timeout 120
$env:PYTHONPATH = "src"
python -m unittest tests.test_windows_service tests.test_windows_desktop tests.test_desktop_server tests.test_desktop_options tests.test_application_service tests.test_backend_client -v
```

The Windows CI workflow builds with the Windows SDK and runs native Winsock,
portable DSP/FIFO, subprocess, browser API, and real singleton-lock tests. The
portable FIFO tests include ten simulated minutes each at -1000, 0, and +1000
ppm clock drift. They do not replace a real driver/audio test.

Before calling this Windows-ready, test on Windows with VB-CABLE and headphones:

- Device discovery, left/right identity, all focus modes, disabled DSP, and the
  browser listening sample.
- At least an hour of playback with diagnostics checked for growing occupancy,
  repeated underruns/overflows, glitches, or unexpected pitch changes.
- Supported device mix rates, measured latency, recording permission denial, and
  exclusive-device contention.
- Unplug/replug, sleep/resume, endpoint changes, backend crashes, startup
  failures, Ctrl+C, and a second launcher. Verify no orphan backend remains.
- Test a switch to another headset, then a failed switch. Sign in without the
  saved headphones and verify the bridge waits for them. Restart Explorer while
  hidden and confirm the tray returns or the window reopens.
- Restore physical playback after exit and confirm normal audio is restored.
