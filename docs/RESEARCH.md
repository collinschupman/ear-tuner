# Ear Tuner audio lab

[Explore the interactive figures](https://collinschupman.github.io/ear-tuner/engineering)
|
[Open the blinded lab](https://collinschupman.github.io/ear-tuner/listening.html)
|
[Download the measurements](https://collinschupman.github.io/ear-tuner/engineering#data)

Ear Tuner receives the final stereo mix. It can change the gain of a frequency
band, but it doesn't know which samples came from a footstep, a voice, or the
soundtrack. These experiments ask what we can do within that constraint.

- [Listening lab](#what-did-you-hear): Compare 22 short examples without seeing
  the settings.
- [Direction](#where-did-the-center-go): Can we lift a quiet footstep without
  moving it toward the wrong ear?
- [Speech detection](#is-someone-speaking) and
  [dialogue](#does-detection-help-dialogue): Does detecting speech make it
  easier to understand?
- [Embedded speech detection](#embedded-speech-detection): Can we reduce
  callback work and open earlier?
- [Peaks and recovery](#what-happens-between-samples): Can we catch an impact
  without keeping the next quiet sound turned down?
- [Performance](#why-vectorize-bands-instead-of-samples): How much time does
  SIMD save in a complete audio block?
- [Run the experiments](#reproduce-the-studies) without an audio device.

**Status:** These experiments are not features in the Decky beta or Desktop
Preview 1. The [combined playback build](#combined-playback-check) and SIMD are
both off by default. The results below are offline signal measurements and
browser tests, not human listening results or live playback validation.

## What did you hear?

[Try the lab in a browser](https://collinschupman.github.io/ear-tuner#lab) or
[build it locally](#build-the-listening-lab) and open `listening.html` in a
browser with FLAC playback. No microphone or account is needed. Start at **low
volume** with stereo headphones. Turn off Ear Tuner, mono audio, and other
processing: the clips are already processed. Check left and right, then keep the
volume fixed for about five minutes.

| Rounds       | Task                                                                   | Hidden comparison                                                           |
| ------------ | ---------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| 9 words      | Pick a word from a sentence over music, effects, or both.              | Original mix, Voices / Medium, or speech-aware Voices                       |
| 9 directions | Locate a footstep after an impact: left, center, or right.             | Independent ears, 80% link, or 0.5 dB gain bound                            |
| 4 A/B pairs  | Compare comfort after a hit or background pumping with sustained bass. | Adaptive release vs. the sample limiter twice and vs. fixed lookahead twice |

The [stimulus generator](../src/native/benchmarks/listening_lab.py) checks the
target and distractors against each transcript. It isolates one footfall per
scene and uses the unprocessed footfall's position, not the louder impact, as
the answer. The [assignment](../src/frontend/listening-lab/study.ts) shuffles
each task. Randomized Latin squares give each setting one trial per background
and speech level (-6, -3, 0 dB), or per direction and post-impact gap (20, 80,
200 ms). For each A/B pair the scene is identical; adaptive is A twice and B
twice across the four pairs.

We matched all 64 stereo FLACs, including two channel checks, to **-28.0 LUFS**
at the meter's displayed precision after PCM16 encoding and lossless decoding.
At -25 LUFS a dry clip missed our 3 dB headroom goal. Lowering the common target
instead of limiting that clip gave a maximum of -4.1 dBTP in FFmpeg and -4.02
dBFS at 8x. Matching integrated loudness doesn't equalize every moment. The
objective studies below use the original, unnormalized renders.

Play each clip through before answering. Replays count; interruptions don't.
**Not sure** stays in the denominator. **No preference** is a tie. The results
reveal the settings, counts, and individual answers. Save or copy the JSON
before leaving; it includes the shuffled order and play counts, not audio or
identity fields. Nothing is uploaded. Three distinct clips per identification
setting can't establish a winner, and repeating the study risks learning the
answers. This is not a hearing test.

## Where did the center go?

Play a loud bass hit on the left, then a quiet tone equally in both ears. The
left compressor is still recovering when the tone arrives. With **Quiet Sounds /
Strong**, the centered tone comes out **4.38 dB louder on the right** in its
first 20 ms. In a second test, a 12 dB left/right level difference shrinks to
3.10 dB.

The [processor](../src/native/core/ear_tuner/ear_tuner_processor.h) splits each
ear into four bands, applies level-dependent gains, recombines the bands, and
limits sample peaks. We compared three ways of coordinating the gains, without
mixing audio between ears:

- **Independent:** each detector sets its own gain.
- **Fixed link:** move both gains a fraction of the way toward the lower gain.
  At 100%, both ears use the lower gain.
- **Gain bound:** leave small differences alone. Otherwise trim just the higher
  gain to at most `lower gain * 10^(bound_dB / 20)`. Apply this at each band and
  again at the limiter. A per-stage bound isn't a bound on the recombined sound.

### What changed on moving footsteps?

We tested 17 settings including dry playback. On nine development scenes, we
chose the setting in each family with the most mean cue gain subject to a
95th-percentile left/right level error of at most 1 dB. That's an engineering
budget, not a threshold of human perception. We froze those choices before
measuring 72 footsteps in 18 other scenes.

| Processing   | Cue gain | Level error, p95 | Cue vs. background change |
| ------------ | -------: | ---------------: | ------------------------: |
| Independent  | +9.51 dB |          4.08 dB |                 -0.095 dB |
| 80% link     | +8.57 dB |          0.91 dB |                 +0.006 dB |
| 0.5 dB bound | +8.69 dB |          0.86 dB |                 -0.041 dB |
| Full link    | +8.35 dB |          0.24 dB |                 +0.022 dB |

![Footstep gain versus 95th-percentile interaural level error. The circled 80% link and 0.5 dB bound both meet the 1 dB development budget.](spatial.png)

**Louder didn't mean clearer.** The bound retained 0.127 dB more gain than the
80% link, but the background also came up. Contrast fell by 0.047 dB. The bound
had a slightly better tail error but **larger** absolute errors on 62 of 72
events. There's no clear winner to ship.

Paired 95% bootstrap intervals for bound minus fixed were `+0.106 to +0.148 dB`
for gain, `-0.068 to -0.026 dB` for contrast, and `-0.132 to +0.060 dB` for p95
error. The last includes zero. We resampled whole scenes together across
policies, not individual footsteps (5,000 draws, seed 243).

### How we measured it

- **Signals.** Original synthetic footfalls move across a stereo bed of wind,
  chords, and short chimes. A mostly one-sided impact ends 20, 50, 100, or 200
  ms before each footfall. We vary levels and interaural delays, adding
  reflections on alternate seeds. These are not measured head-related transfer
  functions or recordings of gameplay.
- **Render.** Matched Quiet Sounds / Strong, unity output, comfort off, one
  second of silent pre-roll. Sample rates: 44.1, 48, and 96 kHz. Block sizes:
  64, 257, and 1,024 frames. Seeds 0-8 for selection, 100-117 for evaluation.
  The [native probe](../src/native/benchmarks/dsp_lab.cpp) checks fixed-link
  renders against the actual scalar
  [block processor](../src/native/core/ear_tuner/audio_block_processor.h).
- **Attribution.** Compressing the two stems separately would change the
  detector inputs. Instead, the mixture drives all detectors. We replay its band
  and limiter gains on the separate stems (shadow filtering) and check that they
  sum back to the output. Peak reconstruction residual: `1.79e-7` in linear
  sample units, below the `2e-6` limit.
- **Metrics.** In the first 60 ms of each footfall, measure RMS cue gain, cue
  gain minus background gain, and the absolute change in interaural level
  difference, `20 log10(RMS left / RMS right)`. No integer-sample shift of the
  cross-correlation peak was observed within a 1 ms search either side of zero.
  None of these measures establishes perceived location.
- **Stress cases.** At 48 kHz, the centered -40 dBFS, 2 kHz cue starts 20 ms
  after a 50 ms, -2 dBFS, 100 Hz left-only burst. The pan test uses the last 250
  ms of a 1.25 s, 2 kHz tone at -1/-13 dBFS. The 0.5 dB bound reduced the center
  mismatch to 0.57 dB and retained 11.00 dB of the pan.
- **Cost.** Median scalar kernel times were 36.2, 42.0, 41.4, and 41.9 ns per
  stereo frame in table order on an M1 Pro. This times the untraced, fully wet
  kernel, not the host callback, shadow analysis, or I/O.

**Peak caveat.** Processed samples stayed at or below -1 dBFS within rounding,
but the 4x oversampled estimate reached +0.63 dBFS on seed 112 at 44.1 kHz.
FFmpeg's EBU R128 meter also reported about +0.6 dBTP. A sample limiter is not a
true-peak limiter or a guarantee about headphone sound pressure.

## Is someone speaking?

The product question is whether a future **Voices** mode could back off during
music or effects. A microphone would pick up the player's surroundings, not the
dialogue inside the game. We trained a detector on **mixed playback** instead.
It doesn't separate speech, transcribe it, or change live audio.

### Results on unseen speakers and words

Each of 372 one-second commands has a matching game-only clip. Both the
voice-band rule and network used a threshold chosen on the same development
backgrounds for a 5% false-positive frame budget.

| Detector                        | Recall | Precision |    F1 | Game-only frames flagged |
| ------------------------------- | -----: | --------: | ----: | -----------------------: |
| Voice-band energy fraction      |  16.6% |     47.4% | 0.246 |                    5.23% |
| Causal network                  |  66.8% |     79.9% | 0.727 |                    4.32% |
| Network, three consecutive hits |  48.2% |     93.7% | 0.636 |                    0.54% |

| Detector                        | Commands missed | Game-only clips flagged at least once | Median detection delay |
| ------------------------------- | --------------: | ------------------------------------: | ---------------------: |
| Voice-band energy fraction      |       116 / 372 |                             304 / 372 |                 100 ms |
| Causal network                  |         5 / 372 |                             255 / 372 |                  60 ms |
| Network, three consecutive hits |        31 / 372 |                              32 / 372 |                 100 ms |

**A low frame error rate can still make a poor switch.** The raw network would
trigger in most of the game-only clips. Requiring three positives in a row, with
no hold, cut false triggers but missed more commands. This last comparison was
exploratory, after inspecting test results. Don't use it as an independently
validated operating point.

Delay runs from the first labeled active frame's start to the end of the first
correctly detected active frame, excluding misses. It's not processing latency.
At active speech-to-background ratios of -6, 0, and +6 dB, network recall was
46.2%, 71.8%, and 85.1% respectively (124 commands each). All five completely
missed commands were at -6 dB.

### Data and implementation

The source is Google's
[mini Speech Commands](https://www.tensorflow.org/tutorials/audio/simple_audio)
excerpt of
[Speech Commands, Pete Warden (2018)](https://arxiv.org/abs/1804.03209),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The lab reads the
original ZIP locally, verifies its SHA-256, pads recordings, and mixes them with
generated backgrounds. No recordings are bundled.

| Split       | Speaker ID modulo 5 | Words             | Speakers | Clips |
| ----------- | ------------------- | ----------------- | -------: | ----: |
| Train       | 2, 3, 4             | down, up, yes, no |      912 | 2,361 |
| Development | 1                   | left, right       |      205 |   421 |
| Test        | 0                   | go, stop          |      212 |   372 |

The hexadecimal speaker prefix and vocabulary must both match a split. Other
combinations are excluded. The sets share neither speakers nor target words, but
they use the same background generator with different seeds. An earlier linear
baseline was also evaluated on this test split.

- **Labels.** Clean 20 ms frames within 20 dB of the recording's strongest frame
  count as active. Those at least 40 dB below it count as inactive. Ignore the
  uncertain range for frame classification. Precision counts false positives on
  both inactive frames and the paired game-only clips. These are energy labels,
  not human annotations or intelligibility scores.
- **Features.** The [C++ detector](../src/native/benchmarks/speech_features.h)
  uses 320 samples at 16 kHz mono. It measures voice-band fraction, seven log
  band powers, spectral flux, crossing rate, crest factor, periodicity, and
  energy change. Combine the current frame with frames 40 and 120 ms back.
  Repeat the first available frame at startup and reset between clips.
- **Training.** The [Python trainer](../src/native/benchmarks/speech_lab.py)
  standardizes the 39 inputs and fits 16 ReLU units and one binary output with
  balanced sample weights and early stopping. A linear prototype triggered even
  on silence. We added 256 negative examples: silence, tones, white noise, and
  impacts with footsteps. On 64 fresh clips per type, the network flagged 0%,
  0%, 0%, and 3.19% of frames, respectively.
- **Inference.** Fold scaling and the decision threshold into the weights. Each
  hidden unit stores a bias, 39 lag-major input weights, and one output weight.
  The last float is the output bias. A nonnegative score means speech. The 657
  float32 parameters occupy **2,628 bytes** in memory. Detector state took 488
  bytes on arm64, excluding input, scratch space, and the lab's I/O buffers.
  Feature extraction and inference averaged about 13 microseconds per 20 ms
  frame on an M1 Pro. The native and Python scores differed by at most `1.63e-5`
  with no differing decisions across 37,200 test frames.

## Does detection help dialogue?

**Not in this experiment.** Retraining kept Voices from switching on during most
music and effects, but speech-aware processing scored below fixed Voices on both
intelligibility measures. A detector can tell us _when_ speech might be present.
Boosting a band still boosts everything else in it.

### From one-second commands to continuous play

The first network requested Voices for **99.67%** of six development minutes
with no speech. Counting switches alone would hide this failure: a control that
stays on makes very few transitions. We measured both openings per minute and
**occupancy**, the fraction of game-only time with a positive decision or
nonzero control.

The [continuous study](../src/native/benchmarks/dialogue_lab.py) uses
[LibriSpeech dev-clean](https://www.openslr.org/12/) by V. Panayotov, G. Chen,
D. Povey, and S. Khudanpur, based on LibriVox readings
([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)). We mixed excerpts
with synthesized stereo music, effects, or both. These are our own disjoint
reader splits within that archive, not the official LibriSpeech test set.

| Split          | Reader IDs                                                                                 |
| -------------- | ------------------------------------------------------------------------------------------ |
| Training       | `652 777 7850 7976 8297 84 8842`                                                           |
| Calibration    | `1673 2086 2412 2428 251 2803`                                                             |
| Evaluation     | `2902 3000 3081 3170 3536 3576 3752 3853 422 5338 5536 5694 5895 6241 6295 6313 6319 6345` |
| Listening only | `1272 1462 174 1919 1988 1993 2035 2078 2277`                                              |

- **Train and freeze.** Keep the 2,361 training commands and 256 negatives. Add
  six one-minute mixes per training reader plus the same 42 minutes of
  backgrounds alone. Calibrate the same network architecture and voice-band rule
  to a 1% raw game-only frame budget on the six calibration readers. Freeze
  weights, thresholds, and control rule before evaluation.
- **Control.** The [native probe](../src/native/benchmarks/dsp_lab.cpp) keeps
  detector and processor histories across each minute. It analyzes the stereo
  average in 20 ms hops at 16 kHz. Four positive scores in the last six hops
  request Voices / Medium on both ears. Hold for 200 ms, then reduce the
  requested band gains to zero over 160 ms without resetting the compressors.
  Only completed hops affect the next hop. Zero boost isn't a hard bypass.
- **Evaluate.** One minute per held-out reader, 131 utterances in total, plus 18
  matched game-only minutes. Each background and active speech-to-background
  ratio (-6, 0, +6 dB) combination occurs twice. Clean speech supplies the same
  energy labels as above, calculated per minute, never an input to the control.
  C++ and Python agreed on all 108,000 mixed and game-only decisions; maximum
  absolute score difference `1.06e-5` for the retrained model.

| Detector or applied control      | Recall | Precision | Game-only occupancy | False openings/min | Missed utterances |
| -------------------------------- | -----: | --------: | ------------------: | -----------------: | ----------------: |
| Original command model + control | 99.85% |    20.12% |              99.52% |               2.94 |                 0 |
| Recalibrated voice-band rule     |  0.95% |    19.99% |               1.15% |              12.61 |                92 |
| Retrained network, raw           | 40.17% |    87.35% |               1.04% |              22.50 |                 0 |
| Retrained network + control      | 57.13% |    81.75% |               0.81% |               1.17 |                 5 |

Rates are means over readers, excluding undefined precision for one reader with
no voice-band positives. Misses are counts: no hit on any active frame of the
utterance. Holding the control can cover more active frames while still missing
whole utterances that never met the confirmation rule.

| Background | Control recall | False openings/min | Game-only occupancy |
| ---------- | -------------: | -----------------: | ------------------: |
| Music      |         62.09% |               0.33 |               0.21% |
| Effects    |         60.75% |                  0 |                  0% |
| Both       |         48.56% |               3.17 |               2.23% |

Control recall was **28.59%, 66.81%, and 76.00%** from lowest to highest speech
level. Median reader onset delays on detected utterances were 60 ms for the raw
score and 210 ms for applied control. We time scores at hop end and control at
hop start. The median reader tail was 270 ms across 74 endings where control was
still active and we observed it return to zero before the next utterance or
stream end. These measure control decisions, not audible gain changes or
processing latency.

### How much of the first syllable does the gate cover?

The continuous lab now writes `dialogue-onsets-{split}.csv`, one row per
utterance. The first 200 ms from the first active clean hop is a proxy, not a
phonetic alignment: quiet consonants can precede the energy threshold. Coverage
is the fraction of active hops in `[0, 200 ms)` with positive applied control,
averaged equally over utterances, including misses and pre-open gates. Partial
release counts as coverage, not necessarily audible benefit.

- **Pre-open:** control is already positive at the start of the first active
  hop. Earlier scores caused it; don't count it as a zero-latency detection.
- **Closed at onset:** time to first covered active hop in the same utterance,
  including elapsed gaps. No such hop is a miss. The printed `within_100ms` and
  `within_200ms` counts use inclusive deadlines; divide by `closed` including
  misses. P50 and P90 pool only closed-start detections, not reader medians.

**Offline check:** the native gate test with a synthetic tone and hand-set
voice-band weights measured 80 ms (four completed hops) and 60% coverage (six of
ten hops). This checks timing, not trained-model performance. The local DSP
checkout initially lacked the archive and model. The
[embedded study](#embedded-speech-detection) below reproduces the baseline model
hash and measures early coverage directly.

With the lab environment active and `probe` set as below, run the timing tests
without recordings. To rescore the frozen evaluation, supply the two existing
files matching the hashes below (no training or downloads):

```bash
tools=src/native/benchmarks
EAR_TUNER_LAB="$probe" python "$tools/test_lab.py" -v
python "$tools/dialogue_lab.py" "$probe" "$corpus" native/build-current/onsets \
  --model "$model" --split test
```

## Embedded speech detection

**Research only.** The 657-parameter network was not the expensive part. Every
20 ms the reference pitch feature correlates 16,200 sample pairs over 81 lags.
[Lite](../src/native/benchmarks/speech_features.h) removes this feature and
accumulates the other statistics as samples arrive, without buffering a frame.
It retrains with zero in the periodicity slot at every lag, including
calibration and negative examples. This keeps the weight layout fixed. Model
metadata distinguishes the two inputs.

### Callback cost

The [C++ probe](../src/native/benchmarks/dsp_lab.cpp) consumes 16 mono samples
at 16 kHz per simulated callback. Every twentieth call also finishes the
features, scores the network and updates the gate. No lookahead. Measured on
Apple M1 Pro, Release arm64, 2,160,000 calls per model including 108,000
decision calls. Wall time includes timer overhead; no I/O, stereo downmix,
resampling, playback DSP or scheduling of a real audio device inside the timer.

| Native path          | Stream state | Mean total per 20 ms | Decision call p99 |  Max call |
| -------------------- | -----------: | -------------------: | ----------------: | --------: |
| Original, 4/6        |      1,872 B |             12.99 µs |          20.46 µs | 100.71 µs |
| Lite, calibrated 2/3 |        600 B |              2.22 µs |           0.42 µs |  52.92 µs |

Both use 2,628 B of read-only float weights in addition to stream state. These
sizes exclude stack, audio buffers, threshold, library and program code. Timing
is one run, not a worst-case bound. Neither path exceeded 1 ms in this run;
earlier exploratory runs saw outliers over 1 ms on both. The kernel compiled
without exceptions or RTTI on arm64, but still uses floating point, square root
and eight logs per decision. Measure cycle counts, stack high-water mark and
math library cost on the target MCU before claiming a hard deadline.
RealtimeSanitizer checks do not prove one.

### Does cheaper detection open earlier?

No, not by itself. With the same 4-of-6 confirmation rule, Lite opened later.
Requiring 2 of 3 scores can open after 40 ms instead of 80 ms, but also lets
more false triggers through. A development-only sweep picked the first extra
score threshold (0.1 increments from zero) meeting ≤1% active time and ≤1.5
openings/min on six background minutes. The resulting +0.6 threshold **missed
the openings target on evaluation**. This is exploratory: the evaluation split
was previously inspected, not a new blind test.

| Model / confirmation | Closed starts | Within 100 ms | Misses |   Median / p90 | False opens/min | Background active |
| -------------------- | ------------: | ------------: | -----: | -------------: | --------------: | ----------------: |
| Original 4/6         |           128 |            16 |      5 | 220 / 1,076 ms |            1.17 |             0.81% |
| Original 2/3         |           120 |            54 |      0 |   130 / 540 ms |            5.33 |             3.49% |
| Lite 4/6             |           129 |            18 |      5 | 240 / 1,134 ms |            0.89 |             0.57% |
| Lite 2/3             |           122 |            45 |      2 |   140 / 620 ms |            4.78 |             3.01% |
| Lite 2/3 +0.6        |           129 |            33 |      2 |   200 / 848 ms |            1.61 |             0.98% |

Same 131 utterances from 18 held-out readers and 18 paired background minutes as
above. Exclude already-open starts from deadlines, and misses from percentiles.
These pooled delays measure control coverage, not audible gain or processing
time. Mean first-200-ms active coverage rose from 18.86% to 23.15% with
calibrated Lite. Score replay keeps hold and fade fixed and checks both timed
policies against native decisions for every hop. Other policies are replay only.
A useful next test is training specifically on speech onsets and hard negatives,
then validating on unseen game mixes.

With the [lab setup](#reproduce-the-studies) and both verified datasets:

```bash
python "$tools/embedded_lab.py" "$probe" tmp/dev-clean.tar.gz native/build-current/embedded \
  --train tmp/mini_speech_commands.zip
```

Omit `--train` to reuse both JSON models in that output directory.
`embedded.csv` records results and the margin. The original model matched the
documented SHA-256; Lite:
`d6c4ac9592c01207288cd1c48d77f521dde44fa5ea2850eef413fdc8d9e6a7c1`.

### Can a running score replace votes?

The [confirmation study](../src/native/benchmarks/confirmation_lab.py) replays
the same native Lite scores in Python. It compares two of three votes, one
high-confidence vote, the mean of the best two scores in three frames, a strong
single score or two votes, and a running score. Each uses the same development
budgets, next-hop timing, hold and fade as above. No retraining.

The running score starts at −4. Every 20 ms average the previous state with the
new logit clipped to [−4, 4]. Confirm at 0.3 or above. This adds one float of
history and needs no sigmoid. It is the only alternative here to stay below 1%
background activation in both evaluation mixes.

| Mix / method             | Median onset | Within 100 ms | Active speech recall | False opens/min | Misses |
| ------------------------ | -----------: | ------------: | -------------------: | --------------: | -----: |
| Original / two votes     |       200 ms |        33/129 |                63.0% |            1.61 |      2 |
| Original / running score |       160 ms |        38/129 |                67.3% |            1.28 |      2 |
| Repeat / two votes       |       240 ms |        31/124 |                63.6% |            1.50 |      0 |
| Repeat / running score   |       200 ms |        34/124 |                68.3% |            1.61 |      1 |

The repeat changes seeds from 8100 to 9100 for gaps and synthetic backgrounds,
not the speakers. Thresholds stay frozen. The faster median repeated, but the
false-trigger improvement did not. This is not a target-device benchmark or
independent real-game validation. With the Lite model from above:

```bash
python "$tools/confirmation_lab.py" "$probe" tmp/dev-clean.tar.gz native/build-current/embedded
```

See `confirmation-{development,test,repeat}.csv` for all five methods. The next
experiment draws on
[learned recurrent smoothing](https://research.google/pubs/recurrent-neural-networks-for-voice-activity-detection/)
and [per-channel energy normalization](https://arxiv.org/abs/1607.05666). The
latter was studied for keyword spotting, not game dialogue detection.

### Can a small network learn when to listen?

The [temporal study](../src/native/benchmarks/temporal_lab.py) trains four
models with three initializations each (41–43), using the same clips, labels,
backgrounds and reader splits as Lite. No pitch feature. A 16-unit feedforward
network (MLP) sees the current frame and two earlier frames. An eight-unit gated
recurrent unit (GRU) sees only the current frame and its previous state. Both
train for 20 epochs on one-second sequences with class-weighted loss; evaluation
carries state across each minute. This PyTorch MLP is a matched control, not the
frozen scikit-learn Lite model.

The contrast variants append seven features: for each band's share of total
power, take `sqrt(1 + share / (average + 1e-5)) - 1`. Initialize the average
with the first frame, then update 5% toward each new observation. This is
inspired by PCEN but uses relative rather than absolute band power.

All models use the development-only 1% raw frame threshold. The running score
uses the confirmation budgets above. A follow-up halves those budgets to 0.5%
and 0.75 openings/min on development and also tries thresholding the GRU score
directly. Direct still has the same next-hop timing, hold and fade. The
following are means across seeds on the original 131-utterance mix.

| Model / control          | Parameters | Median onset | First 200 ms covered | Speech recall | False opens/min |
| ------------------------ | ---------: | -----------: | -------------------: | ------------: | --------------: |
| MLP / running            |        609 |       220 ms |                22.2% |         57.3% |            1.13 |
| MLP + contrast / running |        945 |       233 ms |                22.8% |         63.2% |            1.41 |
| GRU / running            |        537 |       160 ms |                31.5% |         86.3% |            1.89 |
| GRU + contrast / running |        705 |       173 ms |                31.2% |         85.8% |            2.28 |
| GRU / strict running     |        537 |       180 ms |                25.9% |         82.6% |            1.04 |
| GRU / strict direct      |        537 |       173 ms |                29.2% |         82.4% |            1.13 |

**Follow up on the plain GRU, not contrast.** Strict direct covered 81.8% of
active frames on the repeat mix with 1.22 false openings/min and 200 ms mean
median delay. The frozen Lite running score covered 68.3% with 1.61 openings/min
and a 200 ms median. The gain is mainly sustained coverage, not faster onset:
strict direct covered only 25.8% of early active frames on repeat, versus Lite's
26.7%. This is not a speech intelligibility test.

The repeated mix reuses readers, and follow-ups were chosen after seeing the
first results; validate independently before selecting a model.

With the existing lab environment and verified archives, install PyTorch only
for this optional training run:

```bash
python -m pip install torch==2.8.0
python "$tools/temporal_lab.py" "$probe" tmp/dev-clean.tar.gz tmp/mini_speech_commands.zip native/build-current/embedded
```

Outputs are `temporal-test.csv`, `temporal-repeat.csv` and per-seed `.npz` files
with normalization, network parameters and decision thresholds.

### Native GRU callback cost

The [C++17 GRU](../src/native/benchmarks/speech_features.h) shares Lite's
streaming features but replaces its lag history with eight floats (32 B). The
exporter folds normalization into the input weights and biases. The fixed-size
kernel evaluates 16 sigmoids and eight tanh functions per hop. Timing includes
feature extraction, inference and strict direct control. Lite uses its native
calibrated 2/3 gate, not the Python running score.

On the same M1 Pro Release arm64 setup as above, both mixes and their
speech-free pairs gave 4,320,000 simulated 1 ms calls per row. The
[verification driver](../src/native/benchmarks/gru_lab.py) alternates model
order by reader. Python, PyTorch and transport are outside the callback timer.

| Path   | Weights | Stream state | Mean total per 20 ms | Decision p99 |     Max call | Over 1 ms |
| ------ | ------: | -----------: | -------------------: | -----------: | -----------: | --------: |
| Lite   | 2,628 B |        600 B |              2.22 µs |     0.458 µs |    49.083 µs |         0 |
| GRU 41 | 2,148 B |        248 B |              2.37 µs |     0.583 µs |   235.500 µs |         0 |
| GRU 42 | 2,148 B |        248 B |              2.41 µs |     0.625 µs | 1,105.417 µs |         1 |
| GRU 43 | 2,148 B |        248 B |              2.37 µs |     0.583 µs |   334.083 µs |         0 |

Across 648,000 GRU decisions the maximum absolute logit difference from PyTorch
was below 0.000029. All threshold decisions and next-hop control amounts matched
exactly. The GRU used 832 fewer bytes for weights plus stream state at about 7%
more average work. The separate margin, stack, code and external buffers are
excluded. One observed wall-time overrun precludes claiming a guaranteed
deadline; its cause is unknown. Measure on the intended embedded CPU with its
own math library and scheduling load. Faster execution does not shorten the
speech evidence needed to open the gate.

With the frozen Lite and GRU exports above, reproduce `native-gru.csv` without
retraining:

```bash
python "$tools/gru_lab.py" "$probe" tmp/dev-clean.tar.gz native/build-current/embedded
```

#### Did the same sound cause the spike?

I replayed one minute of generated music and effects (`soundtrack`, combined,
seed 8100, 16 kHz, float32 stereo averaged to mono) 40 times each through GRU 42
and Lite. Scores and control were identical across repetitions of each model. Of
2.4 million callbacks per model, 120,000 ran the network.

| Path   | Ordinary median | Decision median | Decision p99 | Max ordinary | Max decision |
| ------ | --------------: | --------------: | -----------: | -----------: | -----------: |
| Lite   |        0.084 µs |        0.250 µs |     0.458 µs |   122.916 µs |    55.542 µs |
| GRU 42 |        0.084 µs |        0.375 µs |     0.542 µs |    50.125 µs |    49.458 µs |

Neither path exceeded 1 ms in this follow-up. The slowest GRU call didn't run
inference, and the median at that same sample position was 0.084 µs. That is
consistent with scheduling noise, but the steady clock measures elapsed time,
not CPU cycles. This was a separate input, not a replay of the original overrun.
The original maximum still stands.

The next onset tests are shorter frames and training that gives more weight to
speech beginnings. Compare at matched false-trigger rates: a faster callback
alone won't catch more first syllables.

## Did speech get clearer?

We compared each ear against time-aligned clean narration using
[STOI](https://doi.org/10.1109/TASL.2011.2114881) and
[extended STOI](https://doi.org/10.1109/TASLP.2016.2585878) via
[pystoi](https://github.com/mpariente/pystoi). We averaged ears, then readers.
Higher scores predict better intelligibility; they aren't percentages of words
understood or a model of an individual listener's hearing.

| Render                |   STOI | Extended STOI | Game-only RMS change |
| --------------------- | -----: | ------------: | -------------------: |
| Original mix          | 0.6937 |        0.4946 |                 0 dB |
| Fixed Voices / Medium | 0.6936 |        0.4944 |            +2.162 dB |
| Speech-aware Voices   | 0.6848 |        0.4901 |            +0.020 dB |

Speech-aware minus fixed was **-0.00879 STOI** (95% interval -0.01071 to
-0.00694) and **-0.00427 extended STOI** (-0.00555 to -0.00292). Resampling
whole readers kept each comparison paired (5,000 draws, seed 243). Adaptive
scored higher for 0/18 and 2/18 readers respectively. The intervals describe
this small scene set, not other games. Keep automatic control out of playback. A
new design needs fresh readers, independent music and effects, and listener
results, not further tuning on these 18 minutes.

## What happens between samples?

Even when every sample meets a ceiling, the reconstructed waveform can go
higher. The sample limiter exceeded -1 dB on both the 8x and FFmpeg meters in
**54 of 54** scene renders. FFmpeg measured 33 above 0 dBTP. These are digital
levels, not measurements of headphone volume or audible clipping.

The first 32-tap prototype passed the original scene but reached about -0.47
dBFS on an 8x broadband stress check. Fast release also increased gain ripple on
sustained bass. The revised [C++ limiter](../src/dsp/true_peak_limiter.h) uses
fixed storage per ear:

- Estimate peaks at 4x with the original samples and three 64-tap
  Blackman-windowed sinc phases. Skip interpolation only when the maximum input
  magnitude over the filter support times each phase's absolute coefficient sum
  bounds the result below the ceiling.
- Use 32 frames for interpolation and 32 for lookahead. Keep the maximum
  required reduction over 64 frames, smooth it over 16, and target -1.5 dBFS
  internally for 0.5 dB of margin. Total delay: **64 frames**, or 1.45, 1.33,
  and 0.67 ms at 44.1, 48, and 96 kHz.
- Compare a fixed 100 ms release with an 8 ms hold and 25 ms fast release. In
  the adaptive version a second envelope builds over 250 ms and releases over
  100 ms. The larger reduction wins, so sustained bass recovers more slowly than
  a brief hit.

The [measurement harness](../src/native/benchmarks/peak_lab.py) flushes and
aligns the delayed output. It uses SciPy 4x reconstruction, an independent
513-coefficient Kaiser filter at 8x, and FFmpeg's `ebur128` true-peak meter. See
[ITU-R BS.1770](https://www.itu.int/rec/R-REC-BS.1770/en) for background. These
checks are not a compliance test or a guarantee for arbitrary input.

| Measurement                              | Sample limiter | Fixed lookahead | Adaptive lookahead |
| ---------------------------------------- | -------------: | --------------: | -----------------: |
| Seed 112, 44.1 kHz, 64 frames, 4x (dBFS) |         +0.629 |          -1.447 |             -1.447 |
| Same scene, 8x (dBFS)                    |         +0.714 |          -1.410 |             -1.410 |
| Same scene, FFmpeg (dBTP)                |           +0.6 |            -1.5 |               -1.5 |
| Highest scene peak, 8x (dBFS)            |         +1.204 |          -1.352 |             -1.359 |
| Highest scene peak, FFmpeg (dBTP)        |           +0.9 |            -1.3 |               -1.4 |
| Highest broadband peak, 8x (dBFS)        |         +7.231 |          -1.175 |             -1.190 |
| Median scene cost (ns/stereo frame)      |           5.78 |           19.22 |              18.61 |

Both candidates stayed below -1 dB on the 8x and FFmpeg meters across 54 Quiet
Sounds / Strong scenes (18 seeds at three rates), 15 phase/frequency tones,
three broadband cases (binary noise left, Gaussian right), and six recovery
bursts. Only the scene tests include compression. The M1 Pro timings cover just
the limiter kernel. When the quiet-input shortcut rarely applies, observed costs
reached 301 and 298 ns/frame for fixed and adaptive lookahead. These are not
worst-case bounds or full callback timings.

### How soon does a quiet cue return?

At 48 kHz we followed an 80 Hz burst with a -40 dBFS, 1 kHz tone. Recovery is
the start of the first 10 ms window within 0.5 dB of unity gain. After a **50 ms
hit**, adaptive release took **120 ms** vs. 210 ms for both references. At 50 ms
the tone was down 0.94 dB instead of 2.63 dB with the sample limiter. After
**750 ms of bass** the tradeoff reversed: 220 ms vs. 210 ms.

![Quiet tone gain at five delays after short and sustained bass. Adaptive release recovers earlier after a short hit but not after sustained bass.](recovery.png)

On sustained 80 Hz bass, the 95th-to-5th percentile gain spread was 0.235 dB for
sample limiting, 0.321 dB for fixed lookahead, and below 0.001 dB for adaptive.
Separately, we removed the fitted fundamental from one coherent second of each
steady tone after one second of settling. At 40 Hz the residual (THD+N relative
to the fundamental) was -40.60, -38.24, and -40.98 dB respectively. Adaptive
reached the numerical floor near -150 dB on the 80 Hz fixture because its gain
was nearly constant. This doesn't establish fidelity or a lack of audible
pumping on real music.

## Combined playback check

Does linking the ears still help when the limiter is also recovering from a hit?
We rendered the same stereo input through three builds of the native playback
path, using Quiet Sounds / Strong, unity output and comfort off. The
experimental builds link gain reduction by 80% for matching profiles and use
adaptive lookahead. The lab measures delay with an impulse, feeds one second of
silence before each render, then flushes and aligns the output.

| Offline fixture on M1 Pro                   |    Standard | Linked / 20 frames | Linked / 64 frames |
| ------------------------------------------- | ----------: | -----------------: | -----------------: |
| Centered cue, first 20 ms: left/right error |    4.376 dB |           0.340 dB |           0.298 dB |
| Same window: stereo RMS gain vs. input      |   +8.840 dB |          +8.849 dB |          +9.027 dB |
| Highest 8x peak across 54 scenes            | +1.204 dBFS |        -2.037 dBFS |        -1.359 dBFS |
| Highest FFmpeg peak across 54 scenes        |   +0.9 dBTP |          -2.4 dBTP |          -1.4 dBTP |
| Scenes above -1 dB on either meter          |       54/54 |               0/54 |               0/54 |

The cue was centered 20 ms after a left-only impact. Its level difference shrank
without reducing its combined RMS in this fixture. This does not establish
perceived location, intelligibility or a worst-case peak bound. These are the
same synthetic scenes as the earlier studies, not new listening trials.

The tradeoff is both delay and CPU time. These are median processing times over
five M1 Pro NEON trial means for 256-frame blocks at 48 kHz, not callback
deadlines or end-to-end latency.

| Playback  | Added delay | Unmatched profiles | Matched + comfort |
| --------- | ----------: | -----------------: | ----------------: |
| Standard  |        0 ms |           5.429 us |          6.780 us |
| 20 frames |    0.417 ms |          20.618 us |         20.213 us |
| 64 frames |    1.333 ms |          79.383 us |         73.735 us |

The matched benchmark sets comfort to 0.5 and uses 50% linking on standard and
80% on both experiments. Unlike the peak checks, it does not isolate the default
standard playback settings. The
[build and comparison commands](../native/README.md#opt-in-spatial-playback)
reproduce the measurements.

### Can the limiter stay below half a millisecond?

Yes on these fixtures, with a tradeoff. At 48 kHz, 20 frames is 0.417 ms of
added DSP delay, not measured end-to-end latency. Simply shrinking the 64-tap
design to 20 taps and a five-frame gain ramp missed the -1 dB target in 3/54
scenes and all three broadband cases. At 32 taps and 32 frames the scenes
passed, but the broadband failures remained.

For a second 20-frame design, keep 32 taps and 32 frames of reduction history,
delay the audio by 16 interpolation frames plus four frames of lookahead, and
smooth the gain over four frames. The broadband peak reached -0.37 dBFS at 8x
with the original -1.5 dB internal ceiling. Lowering it to -2.5 dB brought the
worst case to -1.35 dBFS. The centered cue retained +8.85 dB of gain with 0.34
dB left/right error.

We then repeated three fixed configurations on seeds 200-211 at 44.1, 48 and 96
kHz. Each seed produced one stereo scene through the combined playback path and
one two-second broadband input through the isolated adaptive limiter. Both the
8x and FFmpeg meters stayed at or below -1 dB on all 72 renders per build.

| Delay at 48 kHz      | Taps / ramp | Internal ceiling | Worst new 8x peak | Recovery, short / long | 40 Hz THD+N |
| -------------------- | ----------- | ---------------: | ----------------: | ---------------------: | ----------: |
| 64 frames (1.333 ms) | 64 / 16     |          -1.5 dB |        -1.15 dBFS |           120 / 220 ms |   -40.98 dB |
| 48 frames (1.000 ms) | 48 / 12     |          -1.5 dB |        -1.06 dBFS |           120 / 220 ms |   -39.67 dB |
| 20 frames (0.417 ms) | 32 / 4      |          -2.5 dB |        -1.26 dBFS |           130 / 230 ms |   -36.01 dB |

The last two columns repeat the isolated 48 kHz burst and tone tests above. The
shortest candidate needed 1 dB more peak attenuation, took one more 10 ms window
to recover and had a higher distortion residual. These were offline scalar
builds on an M1 Pro. The opt-in build now supports 20 and 64 frames, defaulting
to 64. The isolated lab keeps `adaptive` at 64 and adds `adaptive20` for the
shorter design. The 48-frame variant was only used in the sweep. The standard
sample limiter still adds no lookahead.

## Why vectorize bands instead of samples?

A compressor needs the preceding sample's state. The four frequency bands can
advance together instead. The opt-in C++17 path uses four NEON lanes per ear or
eight AVX2 lanes for both ears. Unsupported CPUs retain scalar processing.

**Full stereo block, 256 frames at 48 kHz, microseconds, scalar to SIMD.**
Median of five trial means from the
[SIMD experiment](https://github.com/collinschupman/ear-tuner/tree/586529562b00f635b12208da2ad994d2133e55d5),
not the offline gain bound or speech model.

| Platform           |   Independent | Linked + comfort |
| ------------------ | ------------: | ---------------: |
| Local M1 Pro, NEON | 10.30 to 5.67 |    12.59 to 6.89 |
| Hosted Linux, AVX2 | 15.80 to 7.71 |   18.91 to 10.20 |
| Hosted macOS, NEON | 13.23 to 8.06 |    18.37 to 9.16 |

The
[paired benchmark and error limits](../native/README.md#opt-in-simd-compression)
cover state transfers, profile changes, and scalar fallback. The original hosted
Windows timings are excluded: Catch2 3.16.0 left compiler optimization disabled
in the MSVC benchmark source. This did not affect the app. The local savings
were 4.6-5.7 microseconds of a 5,333 microsecond deadline. Neither the
[hosted runs](https://github.com/collinschupman/ear-tuner/actions/runs/52139764473)
nor these local timings measure Steam Deck battery life or output latency.

### Physical hardware benchmarks

These are offline Release runs of the **standard, zero-lookahead** processor
based on
[7a883d8](https://github.com/collinschupman/ear-tuner/tree/7a883d888ccba925dd456bd7cb4907a9cb3bee09).
Each cell shows scalar to SIMD processing time in microseconds per stereo block
at 48 kHz (median of five sequential trial means). Independent uses different
profiles; linked uses matching profiles, 50% linking and 50% comfort. Only the
M1 Pro has [20- and 64-frame playback results](#combined-playback-check).

| System and kernel                      | Frames |  Independent (us) | Linked + comfort (us) |
| -------------------------------------- | -----: | ----------------: | --------------------: |
| Mac, M1 Pro / NEON                     |     64 |    2.639 to 1.446 |        3.260 to 1.775 |
| Mac, M1 Pro / NEON                     |    256 |   10.454 to 5.677 |       12.941 to 7.024 |
| Mac, M1 Pro / NEON                     |   1024 |  41.961 to 22.506 |      50.252 to 27.581 |
| Windows, Core Ultra 9 285K / AVX2      |     64 |    2.950 to 1.758 |        4.947 to 2.103 |
| Windows, Core Ultra 9 285K / AVX2      |    256 |   13.004 to 6.936 |       19.404 to 8.058 |
| Windows, Core Ultra 9 285K / AVX2      |   1024 |  50.691 to 26.564 |      73.909 to 33.198 |
| Steam Deck, AMD Custom APU 0932 / AVX2 |     64 |    6.535 to 2.806 |        8.099 to 3.457 |
| Steam Deck, AMD Custom APU 0932 / AVX2 |    256 |  25.805 to 10.886 |      31.895 to 13.451 |
| Steam Deck, AMD Custom APU 0932 / AVX2 |   1024 | 102.739 to 43.256 |     127.578 to 53.576 |

- **Mac:** Apple Clang 21, on battery. This baseline and the later playback
  comparison are separate runs.
- **Windows:** MSVC 19.50, Balanced power plan, no core pinning. These results
  use the benchmark-only fix restoring `/O2` after the Catch2 header. They
  replace the unoptimized measurements, not the production DSP.
- **Steam Deck:** SteamOS, GCC 16.2, plugged in with the `powersave` governor.
- **Steam Machine:** Valve Fremont, AMD Custom CPU 1772. No confirmed timing
  report yet. The Deck numbers above are not a substitute.

Use the [paired benchmark commands](../native/README.md#opt-in-simd-compression)
with the spatial limiter off. Compare scalar and SIMD on the same machine; power
settings, compilers and scheduling differ across systems. These are not
worst-case callback times or measurements under gaming load.

## Reproduce the studies

From this checkout on macOS or Linux, use CMake, a C++17 compiler, Python
3.11-3.13, and FFmpeg with the `ebur128` filter and true-peak support. CMake
fetches Catch2. The scientific packages are only for the lab. The snapshot above
used Apple Clang 21, Release, Python 3.13, and FFmpeg 8.0.1 on an M1 Pro.
Timings and fitted weights can vary across machines.

```bash
build=native/build-current/lab
tools=src/native/benchmarks
out=tmp/game-audio-lab
cmake -S native -B "$build" -DCMAKE_BUILD_TYPE=Release \
  -DEAR_TUNER_BUILD_BENCHMARKS=ON -DEAR_TUNER_ENABLE_SIMD=OFF
cmake --build "$build" --parallel 2 --target dsp_lab
python3 -m venv tmp/lab-venv
. tmp/lab-venv/bin/activate
python -m pip install -r "$tools/requirements.txt"
EAR_TUNER_LAB="$build/dsp_lab" python "$tools/test_lab.py" -v
probe="$build/dsp_lab"
study=tmp/listening-study
python "$tools/spatial_lab.py" "$probe" "$out"
python "$tools/peak_lab.py" "$probe" "$study"
```

The [spatial study](../src/native/benchmarks/spatial_lab.py) writes
`stress.csv`, `events.csv`, `spatial.csv`, `paired.csv`, `spatial.png`, and
`footsteps.wav`. Listen on stereo headphones at low volume with other processing
off. Each five-second section repeats the same two scenes: **dry, independent,
selected fixed link, selected gain bound**. The listening copies were matched to
-25 LUFS after PCM16 conversion. Measurements use the unnormalized renders. This
sighted example is separate from the blinded lab. The peak study writes
`peaks.csv`, `recovery.csv`, `distortion.csv`, and `recovery.png` to `$study`.

### Train and evaluate the detectors

Continue in the same shell. The two archives total about 496 MiB. The scripts
verify SHA-256 before reading the recordings locally. Routine tests don't
download recordings or train models.

```bash
curl -fL https://storage.googleapis.com/download.tensorflow.org/data/mini_speech_commands.zip \
  -o tmp/mini_speech_commands.zip
curl -fL https://www.openslr.org/resources/12/dev-clean.tar.gz \
  -o tmp/dev-clean.tar.gz
python "$tools/speech_lab.py" "$probe" tmp/mini_speech_commands.zip "$out"
python "$tools/dialogue_lab.py" "$probe" tmp/dev-clean.tar.gz "$study" \
  --train tmp/mini_speech_commands.zip --split development
python "$tools/dialogue_lab.py" "$probe" tmp/dev-clean.tar.gz "$study" \
  --model "$study/continuous-model.json" --split test
for split in development test; do
  python "$tools/dialogue_lab.py" "$probe" tmp/dev-clean.tar.gz "$study/original" \
    --model "$out/speech-model.json" --split "$split"
done
```

The command study writes `speech.csv`, `speech-stress.csv`, and
`speech-model.json`. Continuous training writes `continuous-model.json`. Each
model's evaluation produces `dialogue-development.csv`, `dialogue-test.csv`, and
`dialogue-paired.csv` (paired test differences and bootstrap intervals). To
rescore frozen weights without training, use `--model` for each split.

| Input or fitted model      | SHA-256 for this run                                               |
| -------------------------- | ------------------------------------------------------------------ |
| `mini_speech_commands.zip` | `49650f2341b26d886b46b3f4fb8fed59e30300b17550f1ee4a768b3106cf93a0` |
| `dev-clean.tar.gz`         | `76f87d090650617fca0cac8f88b9416e0ebf80350acb97b343a85fa903728ab3` |
| `speech-model.json`        | `06c256cd3cc2c14aafe974164d3e5228a45adc9ae74f7598056e9481289d39f6` |
| `continuous-model.json`    | `bf51a0b1ebcca88a3cf0db96687fa572d3ec4c4cea14f0f3717a457854775d2c` |

### Build the listening lab

Use the [frontend prerequisites](DEVELOPERS.md#setup) and the same shell, native
probe, continuous model, and LibriSpeech archive as above.

```bash
pnpm install --frozen-lockfile
pnpm test src/frontend/listening-lab
python "$tools/listening_lab.py" "$probe" "$study/continuous-model.json" \
  tmp/dev-clean.tar.gz "$study"
node scripts/build_listening_lab.mjs "$study/stimuli.json" "$study/listening.html"
```

`listening.csv` contains duration in frames, levels, and encoded file hashes,
not answers from listeners. `stimuli.json` is the intermediate audio bank. Only
the generated HTML is needed to [take the comparison](#what-did-you-hear). It
embeds the FLACs, code, and attribution; it does not start a desktop host or
change audio routing.

## Work this builds on

- [Wiggins and Seeber (2011)](https://doi.org/10.1121/1.3652887) studied lateral
  shifts from independent compression. Their
  [2013 study](https://doi.org/10.1121/1.4773862) is a reason to measure
  signal-to-noise changes separately from interaural cues.
- [Hassager et al. (2017)](https://doi.org/10.1121/1.4984040) found limits to
  linked compression in reverberation. Preserving a level difference alone
  doesn't establish a stable spatial image.
- [Corey and Singer (2021)](https://doi.org/10.1121/10.0005314) describe
  interactions between compressed sources.
  [Yun et al. (2023)](https://doi.org/10.1044/2022_AJA-22-00023) discuss shadow
  filtering for source attribution.
- [RNNoise](https://arxiv.org/abs/1709.08243) combines signal processing and
  learned inference for noise suppression. Our narrower task is presence
  detection, not suppression. When a game offers separate audio controls,
  [adjusting sources directly](https://docs.xbox.com/build/game-principles/accessibility/xag-deep-dives/xag-105-audio-accessibility)
  is preferable to inferring them from a mix.

[Native DSP and earlier experiments](../native/README.md#research-behind-the-processing)
| [Architecture](ARCHITECTURE.md) | [Player setup](README.md)
