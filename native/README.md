# Backend (C++)

This guide is for contributors working on Ear Tuner's native audio engine. It
covers the DSP, PipeWire runtime, diagnostics, and advanced testing. For general
project setup, start with the [developer guide](../docs/DEVELOPERS.md). The
[macOS](../docs/MACOS.md) and [Windows](../docs/WINDOWS.md) guides cover their
experimental native hosts.

Run the commands below from the repository root. Native implementation and tests
live in `src/native/`, reusable DSP lives in `src/dsp/`, and
`native/CMakeLists.txt` remains the build entrypoint.

By default, independent zero-lookahead limiters cap fully focused sample peaks
at `-1 dBFS`, after output gain, with immediate attenuation and a 100 ms
release. Each ear fades independently to or from None over about 20 ms, even if
the other ear remains active. Global bypass uses the same fades. The dry signal
skips limiting but still follows the native API's output-gain control.
Non-finite input samples are replaced with silence on the affected channel
before filtering or mixing.

The Linux backend is a paired PipeWire `pw_stream` smart filter with planar
left/right audio. PipeWire invokes its DSP callbacks in the graph's real-time
cycle, and a fixed-size lock-free stereo ring buffer transfers audio between the
ingress and output streams.

Both streams leave the sample rate unspecified so PipeWire can negotiate it from
the graph rather than requesting 48 kHz. DSP uses the negotiated ingress
format's rate, including subsequent format changes, so crossover frequencies and
dynamics timing match the samples being processed. Ingress honors each plane's
chunk offset, including wraparound, and clamps chunk sizes to the mapped
capacity before processing.

The focused path uses four-band wide dynamic range compression (WDRC). Three
residual crossovers split each ear at 250 Hz, 1 kHz, and 4 kHz, and the bands
reconstruct exactly at unity gain. Each band uses a 2:1 compression ratio with
approximately 5 ms attack and 100 ms release by default. Mode and strength
select the maximum low-level gain in each band; louder signals receive
progressively less gain above the shared compression knee.

Build and test:

```bash
cmake -S native -B native/build-current -DCMAKE_BUILD_TYPE=Release
cmake --build native/build-current -j2
ctest --test-dir native/build-current --output-on-failure
```

## Check real-time safety

Audio callbacks must not allocate or free heap memory, lock mutexes, or perform
blocking I/O. The optional
[RealtimeSanitizer](https://clang.llvm.org/docs/RealtimeSanitizer.html) build
checks the DSP entrypoint and platform audio callbacks (PipeWire on Linux and
Core Audio on macOS), including calls made underneath them.

Use a Clang toolchain with `-fsanitize=realtime` support and the matching
compiler-rt runtime. Linux CI uses Clang 21. Configuration fails if the
compiler, annotation, or runtime is unavailable rather than silently skipping
the checks.

```bash
cmake -S native -B native/build-current/rtsan \
  -DCMAKE_BUILD_TYPE=RelWithDebInfo \
  -DCMAKE_CXX_COMPILER=clang++-21 \
  -DEAR_TUNER_ENABLE_RTSAN=ON
cmake --build native/build-current/rtsan -j2
ctest --test-dir native/build-current/rtsan --output-on-failure
```

These tests cover first-use processing, mode and strength changes, bypass,
sample-rate and tuning changes, and different block sizes. A positive-control
test deliberately allocates in a marked callback and requires the expected
sanitizer report, so a disabled guard can't pass unnoticed.

To check the actual callbacks, run the instrumented backend on a Linux host with
a live PipeWire session:

```bash
token_file="$(python3 src/ear_tuner/control_credentials.py ensure)" &&
  target_node="$(pactl get-default-sink)" &&
  EAR_TUNER_TARGET_NODE="$target_node" \
    ./native/build-current/rtsan/decky_ear_tuner_backend \
      --control-token-file "$token_file"
```

Don't run it alongside the installed plugin or another Ear Tuner instance.
Verify the target is the intended physical output, check routing, exercise
processing and output changes, and stop with Ctrl+C. A sanitizer violation
terminates this testing instance.

The nested build directory keeps the instrumented executable separate from the
one selected by `service.sh`. Normal builds and release packaging leave RTSan
off. Don't ship the instrumented executable. RTSan checks executed paths and
intercepted unsafe operations; passing tests are a regression guard, not proof
that every path is allocation-free or always meets its timing deadline.

### Profile DSP performance

The opt-in `bench_dsp` target uses Catch2 benchmarks to time each DSP module,
`EarTunerProcessor::Process`, and the full `ProcessAudioBlock` entrypoint. Each
result is the time to process one block at 48 kHz, so compare it with the
block's real-time budget: 1333 us for 64 frames, 5333 us for 256 frames, and
21333 us for 1024 frames. Mono modules process one channel. The processor and
block benchmarks process both channels.

```bash
cmake -S native -B native/build-current/bench -DCMAKE_BUILD_TYPE=Release \
  -DEAR_TUNER_BUILD_BENCHMARKS=ON
cmake --build native/build-current/bench --target bench_dsp -j2
./native/build-current/bench/bench_dsp
```

Run one group by passing its tag: `[modules]`, `[processor]`, or `[block]`. Use
`--benchmark-samples` to change the sample count. Use `-r json` or `-r xml` for
machine-readable output. Benchmark in a Release build on the target hardware,
such as a Steam Deck, because results on a development machine won't match
on-device timing.

Targets:

- `ear_tuner_dsp` and `test_dsp`: reusable DSP and its tests.
- `ear_tuner_core`: portable Ear Tuner state, parsing, and DSP composition.
- `test_core`: platform-agnostic native unit tests; does not require PipeWire.
- `ear_tuner_posix_http`: POSIX socket control API transport.
- `test_http_server`: POSIX HTTP transport tests.
- `ear_tuner_linux_pipewire`: Linux PipeWire smart-filter adapter.
- `test_pipewire_filter`: Linux PipeWire adapter tests.
- `decky_ear_tuner_backend`: Linux PipeWire runtime and HTTP control server.
- `ear_tuner_macos`: macOS Core Audio runtime.
- `ear_tuner_windows`: Windows WASAPI runtime.

The portable core and tests can be built on non-Linux hosts. The PipeWire
runtime is enabled only on Linux when PipeWire development files are available;
the macOS and Windows runtimes are enabled on their respective platforms.

### Opt-in spatial playback

`EAR_TUNER_ENABLE_SPATIAL_LIMITER` defaults to `OFF`. Enabling it builds the
Core Audio, WASAPI or PipeWire host with adaptive true-peak limiting on the
focused signal. Matching non-Off modes and strengths start with 80% gain
linking, except on Mac, where linking starts off for the limiter comparison.
The existing stereo-link tuning control still works. Mismatched profiles ramp
back to independent gains. No audio is mixed between ears.

With the experiment enabled, `EAR_TUNER_SPATIAL_DELAY_FRAMES` selects 64
(default, 1.333 ms at 48 kHz) or 20 (0.417 ms). The shorter preset uses a lower
internal ceiling and showed more distortion on the 40 Hz test. These delays are
not end-to-end latency. Standard playback adds no lookahead.

Both channels, including dry ears and bypass, start with the selected number of
silent frames. Output gain, fades and link changes stay aligned with the delayed
audio. Dry audio is not limited. This experiment does not change saved settings
or install a packaged backend.

To [compare the builds](../docs/RESEARCH.md#combined-playback-check) without
opening an audio device, use the
[lab prerequisites](../docs/RESEARCH.md#reproduce-the-studies) and run from the
repository root:

```bash
for delay in 0 20 64; do
  build=native/build-current/playback-$delay
  preset=(-DEAR_TUNER_ENABLE_SPATIAL_LIMITER=OFF)
  if [ "$delay" != 0 ]; then
    preset=(-DEAR_TUNER_ENABLE_SPATIAL_LIMITER=ON -DEAR_TUNER_SPATIAL_DELAY_FRAMES="$delay")
  fi
  cmake -S native -B "$build" -DCMAKE_BUILD_TYPE=Release \
    -DEAR_TUNER_BUILD_BENCHMARKS=ON -DEAR_TUNER_ENABLE_SIMD=ON \
    "${preset[@]}"
  cmake --build "$build" --config Release --parallel 2
  ctest --test-dir "$build" -C Release --output-on-failure --timeout 120
done
for delay in 20 64; do
  python src/native/benchmarks/peak_lab.py native/build-current/playback-0/dsp_lab \
    "tmp/playback-$delay" --compare-playback "native/build-current/playback-$delay/dsp_lab"
done
```

For Visual Studio use `-A x64` and the `Release/dsp_lab.exe` in each build. The
comparison measures each build's delay with an impulse, prints the centered
cue's level error and gain and writes `playback.csv` with paired 8x and FFmpeg
peak measurements. For CPU timings, run the five trials below in each already
configured directory, one at a time. The experimental linked workload uses 0.8
link rather than the standard benchmark's 0.5.

### Opt-in SIMD compression

`EAR_TUNER_ENABLE_SIMD` defaults to `OFF`. The experiment accelerates the shared
`ProcessAudioBlock` path, not just one desktop host. It doesn't change the
packaged Decky executable, saved profiles or audio buffer size.

Each compressor needs the previous sample's envelope and gain, so adjacent
samples can't be processed independently. Instead, the
[SIMD compressor](../src/dsp/simd_four_band_compressor.h) updates the four
independent frequency bands in parallel. ARM64 NEON uses one four-lane vector
per ear. AVX2 uses one eight-lane vector, left bands first. Both use full
division and square root, not reciprocal approximations.

The scalar compressors own the state. Each block packs coefficients and
histories on the stack and writes the updated envelopes and gains back at the
end. Stereo linking affects the applied gains, not the independent histories.
Crossovers, summation order, fades, gain and limiting retain the scalar
algorithm. There is no added lookahead. `EarTunerProcessor::Process` still
processes individual frames with the scalar implementation.

Opt in on ARM64 or x86-64. Only the dispatched translation unit is compiled with
AVX2 flags on x86-64. The processor checks CPU and OS support at construction
and falls back to scalar if AVX2 is unavailable. The comparison test and
benchmarks then report a skip, not a scalar-vs-scalar speedup.

To reproduce on Linux or macOS, including a Steam Deck with a development
toolchain, use a separate build directory. No live audio session is needed:

```bash
build=native/build-current/simd
cmake -S native -B "$build" -DCMAKE_BUILD_TYPE=Release \
  -DEAR_TUNER_ENABLE_SIMD=ON -DEAR_TUNER_BUILD_BENCHMARKS=ON
cmake --build "$build" --parallel 2 --target test_core bench_dsp
"$build/test_core" '[simd]' --success
for trial in 1 2 3 4 5; do
  "$build/bench_dsp" '[simd]' --benchmark-samples 150 --benchmark-warmup-time 150 \
    -r xml -o "$build/simd-$trial.xml"
done
python3 src/native/benchmarks/report_simd.py "$build"/simd-*.xml
```

For Visual Studio, configure with `-A x64`, build with `--config Release` and
run the executables in `Release/`. [CI](../.github/workflows/ci.yml) checks
native execution on Linux, Windows and macOS. The run summary includes paired
timings and the `DSP-*` artifacts contain the Catch2 XML reports (nanoseconds).
Timings on shared runners are informational, not pass/fail thresholds. Linux
also runs the real-time checks with SIMD off and on.

**Numerical check.** The [parity test](../src/native/tests/test_core.cpp)
compares the selected kernel with a forced scalar reference in the same binary.
It covers 61,092 stereo frames at 44.1, 48 and 96 kHz, including irregular
blocks, in-place buffers, missing channels, non-finite input, profile changes,
linking, comfort, bypass and single-frame handoffs. Required peak absolute error
is at most `1e-6` and RMS error at most `1e-7` in linear sample units. On the M1
Pro below, both were zero for this test. That is not a guarantee of bit-exact
results on other inputs or compilers.

**Full-block measurements.** Apple M1 Pro, Apple Clang 21, Release (`-O3`), 48
kHz stereo. Both paths process the same four-tone input at Strong. The
independent workload uses Voices on the left and Quiet Sounds on the right. The
linked workload uses Quiet Sounds on both sides, stereo link `0.5` and comfort
`0.5`. Each sample runs at least half a second of synthetic audio before timing
to settle the fades and detectors. Timings include control snapshots, state
transfers, filters, compression, limiting and output writes.

| Frames | Workload    | Scalar (us) | NEON (us) | Speedup | Trial range |
| -----: | ----------- | ----------: | --------: | ------: | ----------: |
|     64 | Independent |       2.640 |     1.441 |   1.83x |  1.74-1.95x |
|     64 | Linked      |       3.178 |     1.769 |   1.80x |  1.75-1.86x |
|    256 | Independent |      10.297 |     5.674 |   1.81x |  1.79-1.87x |
|    256 | Linked      |      12.585 |     6.892 |   1.83x |  1.77-1.86x |
|   1024 | Independent |      40.942 |    22.223 |   1.84x |  1.82-1.89x |
|   1024 | Linked      |      50.017 |    26.936 |   1.86x |  1.82-1.87x |

Times are medians of five Catch2 trial means (150 samples per trial, 150 ms
warmup). Speedup is the ratio of the medians. The range shows the smallest and
largest within-trial ratios. At 256 frames, NEON saves about 4.6-5.7 us of a
5,333 us deadline. This measures DSP time, not end-to-end latency, power use or
listening quality. Measure on the target hardware before opting in; these
numbers are not Steam Deck results.

## Linux service and diagnostics

The repository tracks a Linux backend executable for Decky packaging; see the
[third-party notices](../docs/THIRD_PARTY_NOTICES.md). Verify the executable
against the intended source and target environment before release.
Cross-compilation and host-side tests do not replace Linux packaging and live
SteamOS validation.

Use the repository service script rather than launching the filter alone. The
script starts the backend without changing the default output. The backend
publishes a paired WirePlumber smart filter, and WirePlumber routes applications
through it to the selected physical output. The Decky backend watches the
effective default sink and restarts the filter when devices change so the
processed stream follows the new output:

```bash
bash service.sh start
```

Do not run it alongside another Ear Tuner instance. Check and stop the service
when finished:

```bash
bash service.sh status
bash service.sh stop
```

The Linux native endpoints require a per-login bearer credential. `service.sh`
provisions it in
`${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/ear-tuner/control.token` with mode
`0600` inside a user-owned `0700` directory. HTTP requests travel over
`control.sock` in that directory, not TCP port 19285. The helper retains the
loopback URL syntax below to select the request path; it does not connect to
that TCP address. Missing or insecure credentials fail closed; authenticated
responses identify the protocol so an old, unauthenticated executable cannot
pass readiness checks. Credentials stay out of URLs, process arguments, browser
storage, logs, and release archives. This protects against websites and other
users, not malicious code already running as the same user. Requests with an
`Origin` header are rejected and no cross-origin access is enabled.

Use the shared helper rather than putting the credential in a curl argument.
From a checkout, the control endpoint is:

```bash
python3 src/ear_tuner/control_credentials.py request \
  "http://127.0.0.1:19285/api/v1/control?left=-3&right=1"
```

Runtime audio diagnostics are available without changing controls:

```bash
python3 src/ear_tuner/control_credentials.py request \
  "http://127.0.0.1:19285/api/v1/diagnostics"
bash service.sh status
```

In a packaged installation, use `py_modules/ear_tuner/control_credentials.py`
and `bin/service.sh` instead.

The JSON reports ingress and output callback counts, lifetime maximum callback
times in nanoseconds, callback deadline misses, and ring-buffer underruns and
overflows. `service.sh status` also lists the backend threads' Linux scheduler
class and real-time priority. `FF` or `RR` with a nonzero `RTPRIO` indicates
real-time scheduling; `TS` is ordinary time-sharing scheduling. Counters start
at backend launch, so compare snapshots before and after the workload under
test. Startup routing can produce transient ring-buffer counters; increases
during steady playback are the important signal.

On a Steam Deck, capture `bash service.sh status` after routing has settled, run
a CPU-heavy game scene, then capture status again. Callback counts should
increase without new deadline misses, underruns, or overflows. Compare
`maximum_nanoseconds` with the callback deadline (`frames / sample_rate`); for
example, 256 frames at 48 kHz is about 5.33 ms. The callback telemetry measures
Ear Tuner's ingress and output callbacks, not the rest of the PipeWire graph.

One Steam Deck game-session measurement on 2026-10-28 recorded 36,788 callbacks
per direction, no deadline misses, and maximum callback times of 639,080 ns
ingress and 88,797 ns output. Two ring-buffer underruns occurred during startup;
none increased during steady gameplay. This is one observed run, not a
performance guarantee across games, devices, or PipeWire quantum settings.

The control contract is versioned independently from the plugin release. New
callers use `/api/v1/control`; the original root endpoint remains as a temporary
compatibility alias. Unknown API versions and malformed or non-finite numeric
parameters are rejected without applying the request.

The control server accepts fragmented headers within a 4 KiB request limit. Each
accepted connection has a 500 ms total read/write deadline so an idle client
cannot indefinitely block later controls. Shutdown interrupts listener and
client waits without closing their file descriptors from another thread.

Temporary profile overrides can be sent to the same endpoint. They remain in
memory until the native backend restarts:

- `tune_low_0` through `tune_low_3`: Low-mode base gain for each of the four
  bands
- `tune_voice_0` through `tune_voice_3`: Voices-mode base gain for each band
- `tune_high_0` through `tune_high_3`: High-pitch base gain for each band
- `tune_quiet_gain`: Quiet Sounds base gain applied to all four bands
- `tune_compression_threshold`: maximum WDRC knee as linear full scale
- `tune_quiet_threshold`: compatibility alias for the compression threshold
- `tune_stereo_link` and `tune_comfort`:
  [experimental dynamics](#comparing-experimental-dynamics)

Base band gains are clamped to `-12` through `12` dB, Quiet Sounds base gain to
`0` through `12` dB per level, and the knee to `0.01` through `1.0`. The default
knee is `0.125`, approximately `-18 dBFS`. Each channel automatically lowers its
effective knee when needed for its selected gain and strength. The default
strength multipliers are `1`, `2.25`, and `3.5` for Weak, Medium, and Strong;
the effective knee depends on the largest gain in that channel's selected curve.

## Comparing experimental dynamics

Use a backend built from this branch, not the tracked Decky binary or a released
app. Both controls default to `0` (reference processing), clamp to `[0, 1]` and
reset on backend restart. They don't change the saved profile or add lookahead.

- **Stereo link** moves corresponding band and limiter gains toward the lower
  gain without mixing audio between ears. It fades out when either mode is None
  or the modes or strengths differ. Matching settings link even if separate
  controls are selected in the UI. More link can mean less boost on the quieter
  side.
- **Comfort** starts compression earlier and lowers the focused sample ceiling
  without lowering the maximum quiet boost. At full strength the effective knee
  is quartered (floor `0.001`), the ceiling is `0.5` (about `-6 dBFS`) and band
  release shortens to 25 ms. A second release stage smooths limiter recovery
  between bass peaks. This is not a true-peak or headphone safety limit.

Start the [macOS](../docs/MACOS.md) or [Windows](../docs/WINDOWS.md) source
build, enable Quiet Sounds / Medium on both ears and start at low volume. In a
second terminal, run **one line at a time** (use `curl.exe` in PowerShell).
Replay the same passage at the same volume. Listen for the position of a soft
cue after a one-sided impact, not just the louder sound.

```bash
# Link only
curl -fsS "http://127.0.0.1:19285/api/v1/control?tune_stereo_link=0.75&tune_comfort=0"
# Link plus comfort
curl -fsS "http://127.0.0.1:19285/api/v1/control?tune_stereo_link=0.75&tune_comfort=0.5"
# Reference (processing still enabled)
curl -fsS "http://127.0.0.1:19285/api/v1/control?tune_stereo_link=0&tune_comfort=0"
```

On Linux use the authenticated helper with the same URLs instead of `curl`:

```bash
python3 src/ear_tuner/control_credentials.py request \
  "http://127.0.0.1:19285/api/v1/control?tune_stereo_link=0.75&tune_comfort=0.5"
```

Offline results at 48 kHz, 256-frame blocks, Medium strength and unity output
gain. Link is `0.75`, comfort is `0.5`. These are signal measurements, not
listener preferences.

| Measurement                                    | Reference |  Link | Comfort |  Both |
| ---------------------------------------------- | --------: | ----: | ------: | ----: |
| Voices: output difference for a 12 dB pan (dB) |       8.2 |  10.9 |     6.6 |  10.3 |
| Voices: quieter side's gain (dB)               |       5.9 |   3.2 |     5.9 |   2.2 |
| Quiet Sounds: centered cue imbalance (dB)      |      2.96 |  0.77 |    2.64 |  0.67 |
| Quiet Sounds: loud event sample peak (dBFS)    |     -1.00 | -1.00 |   -3.15 | -3.15 |
| Quiet Sounds: quiet gain 100-120 ms later (dB) |      4.95 |  4.95 |    6.20 |  6.20 |

The pan used a 2 kHz tone at `-6/-18 dBFS` peak. The centered `-40 dBFS` 2 kHz
cue was measured 20-40 ms after a 50 ms, `-2 dBFS`, 100 Hz left-only burst. The
last two rows used three one-second 2 kHz tones at `-40`, `-6` and `-40 dBFS`
with 5 ms linear fades. Initial quiet gain was `6.75 dB` in all four cases.
Comfort recovered faster by 100 ms but gave **less** gain in the first 20-40 ms
after the loud tone (`2.70` vs `3.38 dB`).

## Research behind the processing

The [game audio lab](../docs/RESEARCH.md) measures footstep direction,
speech-aware compression, intersample peaks, and recovery after impacts. Build
the optional `dsp_lab` target with `EAR_TUNER_BUILD_BENCHMARKS=ON`. The gain
bound, speech controller, and lookahead limiters are offline experiments, not
runtime settings. The
[reproduction commands](../docs/RESEARCH.md#reproduce-the-studies) also build a
standalone, blinded listening comparison from the native renders.

Ear Tuner draws on hearing-aid research on multichannel wide dynamic range
compression (WDRC). Studies report improved audibility for some listeners, with
tradeoffs depending on settings and listening conditions. Ear Tuner does not use
an audiogram or calibrated sound levels; its profiles are user-controlled
starting points, not clinical fittings.

- Davies-Venn et al. (2009),
  [four-channel WDRC and speech audibility](https://pmc.ncbi.nlm.nih.gov/articles/PMC2981704/).
- Alexander and Masterson (2015),
  [channel count and release time](https://pmc.ncbi.nlm.nih.gov/articles/PMC4336616/).
- Keidser et al. (2011),
  [NAL-NL2 prescription procedure](https://pmc.ncbi.nlm.nih.gov/articles/PMC4627149/).
