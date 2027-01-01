# Does a bass hit reduce the Voices boost?

### Release speed: recovery versus background movement

Build the probe from this branch and run the offline study (NumPy, Matplotlib):

```sh
tools=src/native/benchmarks
out=native/build-current/study
mkdir -p "$out"
c++ -std=c++17 -O3 -Isrc -Isrc/native/core "$tools/voices_probe.cpp" -o "$out/probe"
MPLBACKEND=Agg python3 "$tools/release_study.py" "$out/probe" > "$out/release.csv"
```

All paths use the original sequential splitter, 48 kHz, Voices, 5 ms attack and
unchanged thresholds, gains and ratio. Fast changes both envelope and gain
release from 100 to 50 ms. Adaptive runs both compressors per band and blends
toward normal as above-threshold samples accumulate (binary activity smoothed
with 150 ms rise, 350 ms fall; normal at 50% activity). This costs extra
processing and is not an optimized playback implementation.

The 288 renders cover 1, 2 and 4 kHz, all three strengths plus unity, −16 and
−12 dBFS peaks from a −40 dBFS floor, three isolated durations and ten 100 ms
pulses with 100 ms gaps. Quiet reference gains agree within 0.002 dB. Recovery
is time after a step down until all remaining 10 ms windows are within 0.1 dB of
baseline, not latency or a standardized hearing-aid release time. Example:
Strong, 2 kHz, −12 dBFS.

| Release  | After 20 ms | After 200 ms | After 1 s | Background rise |
| -------- | ----------: | -----------: | --------: | --------------: |
| Current  |      290 ms |       340 ms |    340 ms |         1.06 dB |
| Fast     |      140 ms |       160 ms |    160 ms |         1.55 dB |
| Adaptive |      160 ms |       270 ms |    300 ms |         1.10 dB |

The last column is a separate paired-polarity test (stderr): a continuous −40
dBFS 1.8 kHz tone under repeated 2 kHz pulses. Compare the 15 and 95 ms window
centers in the last three interior gaps. The CSV instead tracks the
same-frequency floor. Faster release did not increase gap rise in every
condition. After a 200 ms burst, gain still missing at 55 ms was 1.85, 0.92 and
1.76 dB respectively: adaptive mainly helped after **short** hits.

[Moore (2008)](https://pmc.ncbi.nlm.nih.gov/articles/PMC4111434/) reviews the
tradeoff between fast recovery, pumping and listener comfort. These synthetic
tests do not measure speech recognition, preference or clinical benefit. Compare
on live material before choosing a default.

### Try the current engine interactively

From the repository root on macOS or Linux, with Python 3.10+ and a C++17
compiler on your path:

```sh
python3 src/native/benchmarks/dsp_explorer.py
```

The Python program builds a temporary native probe and opens a local browser
panel. No system audio capture, microphone, saved settings or internet access
are needed. Stop it with Ctrl+C. Use `--no-browser` to print the address without
opening a tab.

Change focus and strength to shift the four overlapping band responses. The
probe measures the native splitter's impulse response at 48 kHz. Each curve
includes its preset's maximum boost for quiet sounds, not the combined output or
the gain for louder inputs. **Adjust Ears Separately** shows aligned plots.
**None** shows the flat bypass response.

Choose **Combined gain** or **Combined phase** to see how the bands sum. The
solid line is the selected design and the dashed line is the current engine. The
explorer sums the complex responses before taking magnitude and unwrapping
phase. The phase axis expands for LR4. These are quiet-signal estimates with
settled gains, not predictions during transients.

### Bass burst results

With Voices / Strong, a quiet 2 kHz tone received **9.29 dB of gain**. Adding a
100 Hz burst 34 dB above the tone reduced that boost to **8.89 dB** at its
lowest. Raising the 2 kHz tone itself had a larger effect: its gain fell to
**6.95 dB**. These are changes in boost, not absolute output levels.

![Settled gain at three input levels, then gain changes during a bass burst and a level step](voices.png)

The shaded interval lasts 200 ms. Each lower plot uses its own vertical scale.
Loss is relative to the same strength's quiet baseline. Recovery starts at the
end of the burst or step and ends at the first 10 ms window that stays within
0.1 dB of baseline for the remaining observation.

| Strength | Baseline | Bass: max loss | Recovery | Level step: max loss | Recovery |
| -------- | -------: | -------------: | -------: | -------------------: | -------: |
| Weak     |  2.59 dB |        0.30 dB |   120 ms |              0.96 dB |   240 ms |
| Medium   |  5.90 dB |        0.25 dB |   100 ms |              1.01 dB |   240 ms |
| Strong   |  9.29 dB |        0.40 dB |   170 ms |              2.34 dB |   340 ms |

## Interpretation

The [splitter](../src/dsp/multi_band_splitter.h) reconstructs at unity, but its
bands overlap. A 100 Hz signal can drive a detector above the 250 Hz crossover.
Meanwhile a 2 kHz tone reaches several bands, so even the quiet tone does not
receive the full 10.5 dB maximum of Strong's most boosted band. The modest loss
here alone doesn't justify more expensive filters. This is one frequency pair,
not a bound on other mixes or a test of speech clarity.

The [compressor](../src/dsp/wide_dynamic_range_compressor.h) smooths both the
level estimate and the gain. Its 100 ms release is a smoothing time constant,
not a promise of full recovery in 100 ms. The level step also excites filter
transients: the first window after the drop measures the recombined output, not
an internal gain coefficient.

## Reproduce

Run from the repository root on macOS or Linux with a C++17 compiler and Python
with NumPy and Matplotlib. Results above use the scalar path at `f4b9654`, 48
kHz, default tuning, unity output, no live audio.

```sh
tools=src/native/benchmarks
out=native/build-current/study
mkdir -p "$out"
c++ -std=c++17 -O3 -Isrc -Isrc/native/core "$tools/voices_probe.cpp" -o "$out/probe"
MPLBACKEND=Agg python3 "$tools/voices_study.py" "$out/probe" "$out"
```

The script writes `voices.png`, `response.csv` and `dynamics.csv`. CSV gains are
absolute output/input ratios in dB, not changes from baseline.

- Each trial starts with fresh processor state and one second of silence to
  finish the enable fade. Levels are sine peaks in dBFS. Reject output at or
  near the sample limiter ceiling: the first limiting event would reach it.
- Measure settled fundamental amplitude over the final 200 ms of each one-second
  tone, at 53 frequencies from 40 Hz to 16 kHz. Measure dynamics in
  non-overlapping 10 ms windows, using the last 100 ms before onset as baseline
  and observing 800 ms after offset.
- Keep the 2 kHz tone at -40 dBFS. Add a -6 dBFS bass burst with 10 ms
  raised-cosine edges. Render twice with opposite 2 kHz polarities and take half
  the output difference before measuring. This cancels bass-only components but
  retains interactions that change sign with the probe. It's not exact source
  separation. Changing probe phase by 45, 90 or 135 degrees must change Strong's
  result by less than 0.01 dB per window.
- Separately step the 2 kHz tone from -40 to -12 dBFS and back without bass.
  Repeat both experiments with all boosts zero through the active filters;
  reject any window with more than 0.001 dB of gain error.

## Would steeper crossovers help?

**Yes for selectivity, but not as a drop-in replacement.** The experimental
[fourth-order Linkwitz-Riley splitter](../src/native/benchmarks/lr4.h) uses the
same frequencies, Voices / Strong gains and compressor. It leaves a quiet 16 kHz
tone nearly untouched without sacrificing boost at 2 kHz. These are synthetic
probes, not measurements of dialogue clarity.

| 48 kHz, scalar C++                         | Current | Bilinear | Parallel |       LR4 |
| ------------------------------------------ | ------: | -------: | -------: | --------: |
| Gain at 2 kHz, -40 dBFS                    | 9.29 dB |  9.72 dB |  8.26 dB |   9.94 dB |
| Gain at 16 kHz, -40 dBFS                   | 4.44 dB |  1.13 dB |  0.76 dB |   0.01 dB |
| Maximum 2 kHz loss during the 100 Hz burst | 0.40 dB |  0.35 dB |  0.21 dB | <0.001 dB |
| Largest absolute unwrapped phase (degrees) |    27.3 |     30.7 |     26.8 |    1064.8 |
| Time per 256-frame stereo block on M1 Pro  | 6.76 us |  7.38 us |  6.69 us |  11.95 us |

All four keep 250 Hz, 1 kHz and 4 kHz fixed. The two
[bilinear prototypes](../src/native/benchmarks/bilinear.h) use prewarped
one-poles with zero response at Nyquist. **Bilinear** retains the existing
sequence of residual splits. **Parallel** feeds the original input to each
low-pass and subtracts adjacent outputs to form the middle bands. Both
reconstruct the input at unity and neither dipped below dry level in the 1 kHz
fade test. Parallel gave up about 1 dB at 2 kHz compared with current. The
sequential bilinear design is the next listening candidate if the goal is to
retain midrange gain with less treble lift. Neither changes playback.

![Low-level gain, cancellation at equal dry and wet levels, and a 20 ms switch with and without phase matching](crossovers.png)

### Why the dip?

Each LR4 split uses two second-order Butterworth low-pass sections. Subtracting
their output from a matching all-pass gives the complementary high-pass. Earlier
bands also pass through the later stages' all-passes so the bands recombine with
matching phase. With all boosts zero, the sum is flat within 0.001 dB from 20 Hz
to 20 kHz, **but it is not the original waveform**.

The second plot holds the original and filtered signals at equal weights to
highlight where they cancel. It is not a measurement of a complete fade. The
third plot instead applies the engine's linear 20 ms mix ramp to a settled -40
dBFS, 1 kHz sine. With LR4 the quietest 1 ms window falls 26.53 dB below the
original. Starting from the zero-boost LR4 output instead removes the dip in
this test, but that would filter the bypass signal too. Applying that phase
shift to only one ear could also change stereo cues. Keep the current processor
until a transition preserves true bypass.

### Reproduce the comparison

After building the probe above, run:

```sh
MPLBACKEND=Agg python3 "$tools/compare_crossovers.py" "$out/probe" "$out"
```

The [comparison](../src/native/benchmarks/compare_crossovers.py) checks the
low-level impulse response against the theoretical LR4 curve and settled tones
within 0.005 dB. Both bilinear complex responses are checked against their
transfer functions within 0.001 linear amplitude over 20 Hz to 20 kHz. It writes
`crossovers.png` and `timings.csv`. Timing uses twelve trials in rotating order,
each with 200 warm-up blocks and 4,000 timed blocks. Values are medians of trial
means for the splitter and four compressors per ear only. No path uses
hand-written SIMD here. This is not callback latency, a Steam Deck result, or a
measure of the extra cost of running a second phase-matched path.

### Prepare a stereo A/B loop

With the same probe, NumPy and FFmpeg, render the first 12 seconds of the
original listening sample (or supply a local game clip and `--start` in
seconds). Use a private output directory outside release assets.

```sh
python3 "$tools/filter_listen.py" "$out/probe" \
  src/frontend/decky/assets/deckySounds.wav native/build-current/listen
```

Both renders use the same stereo input at 48 kHz, Voices / Strong per ear, and
the sample limiter. The only DSP difference is the current versus sequential
bilinear splitter. Each clip gets a fixed attenuation to match integrated
loudness, verified after PCM encoding within 0.05 LU of target. The short fades
at the loop edges are identical. These are pre-rendered clips, not a live system
output test.
