"""Small native round trips. No speech recordings or audio device required."""

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import dialogue_lab
import numpy as np
import peak_lab
import spatial_lab
import speech_lab
from lab_common import native

PROBE = Path(os.environ.get("EAR_TUNER_LAB", "native/build-current/dsp_lab"))


class OfflineLabTests(unittest.TestCase):
    def test_quiet_strong_reference_and_bounded_gain(self):
        results = {(r["policy"], r["setting"]): r for r in spatial_lab.stress(PROBE)}
        ref = results["fixed", 0]
        self.assertAlmostEqual(ref["pan_db"], 3.096, delta=0.01)
        self.assertAlmostEqual(ref["center_error_db"], 4.376, delta=0.01)
        limited = results["bound", 0.5]
        self.assertGreater(limited["pan_db"], 10.9)
        self.assertLess(limited["center_error_db"], 0.6)

    def test_mixture_controls_both_shadows_across_partial_blocks(self):
        x = np.zeros((4301, 4))
        x[:, :2] = 0.01
        x[:1000, 2] = 0.95
        x[1000:2000, 2:] = -x[1000:2000, :2]
        fixed, _, _ = spatial_lab.render(PROBE, x, ("fixed", 1), 44100, 257)
        bound, _, _ = spatial_lab.render(PROBE, x, ("bound", 0), 44100, 64)
        np.testing.assert_allclose(bound, fixed, atol=2e-6)
        np.testing.assert_allclose(
            fixed[:, :2], fixed[:, 2:4] + fixed[:, 4:], atol=2e-6
        )
        # A separately processed quiet stem would miss the loud bed's gain reduction.
        x[:, 2:] = 0
        alone, _, _ = spatial_lab.render(PROBE, x, ("fixed", 1), 44100, 257)
        self.assertLess(fixed[2100, 2], 0.8 * alone[2100, 2])

    def test_speech_scores_are_causal_and_reset_between_clips(self):
        rng = np.random.default_rng(14)
        weights = rng.normal(0, 0.1, speech_lab.PARAMETERS).astype(np.float32)
        clips = np.tile(rng.normal(0, 0.1, speech_lab.RATE), (2, 1))
        clips[1, speech_lab.RATE // 2 :] = 0
        rows, _ = speech_lab.infer(PROBE, clips, weights)
        np.testing.assert_array_equal(rows[0, :25], rows[1, :25])
        np.testing.assert_allclose(
            rows[..., -1], speech_lab.score(rows, weights), atol=1e-4
        )

    def test_dialogue_keeps_history_across_seconds_and_ignores_future_audio(self):
        rng = np.random.default_rng(88)
        weights = rng.normal(0, 0.1, speech_lab.PARAMETERS).astype(np.float32)
        x = rng.normal(0, 0.05, (2 * speech_lab.RATE, 2)).astype(np.float32)
        playback = dialogue_lab.process(PROBE, x, weights)
        split, _ = speech_lab.infer(PROBE, x.mean(axis=1), weights)
        np.testing.assert_allclose(playback.rows[:50], split[0], atol=1e-6)
        self.assertFalse(np.allclose(playback.rows[50], split[1, 0]))
        np.testing.assert_allclose(
            playback.rows[:, -1], speech_lab.score(playback.rows, weights), atol=1e-4
        )
        cut = 59 * dialogue_lab.HOP
        x[cut:] = 0
        changed = dialogue_lab.process(PROBE, x, weights)
        np.testing.assert_array_equal(changed.rows[:59], playback.rows[:59])
        np.testing.assert_array_equal(changed.adaptive[:cut], playback.adaptive[:cut])

    def test_dialogue_controls_the_next_hop_and_releases_without_reset(self):
        hop = dialogue_lab.HOP
        x = np.zeros((100 * hop, 2))
        x[: 60 * hop] = 0.03 * np.sin(np.arange(60 * hop)[:, None] * np.pi / 8)
        weights = np.zeros(speech_lab.PARAMETERS)
        # Drive the score from the current voice-band fraction alone.
        weights[1] = weights[1 + speech_lab.INPUTS] = 1
        weights[-1] = -0.1
        result = dialogue_lab.process(PROBE, x, weights)
        event = dialogue_lab.control_onset(
            dialogue_lab.labels_for(x[:, 0]) == 1, result.amount
        )
        self.assertEqual(event["latency_ms"], 80)
        self.assertEqual(event["first_200ms_active_coverage"], 0.6)
        np.testing.assert_array_equal(result.amount[:4], 0)
        np.testing.assert_array_equal(result.amount[4:60], 1)
        np.testing.assert_allclose(result.adaptive[: 4 * hop], x[: 4 * hop], atol=1e-7)
        np.testing.assert_allclose(
            result.adaptive[59 * hop : 60 * hop],
            result.fixed[59 * hop : 60 * hop],
            atol=2e-6,
        )
        last = np.flatnonzero(result.rows[:, -1] >= 0)[-1]
        np.testing.assert_array_equal(
            result.amount[last + 12 : last + 21], np.linspace(1, 0, 9)
        )
        self.assertEqual(result.amount[-1], 0)

    def test_onset_times_elapsed_hops_but_only_credits_active_speech(self):
        active = np.zeros(13, dtype=bool)
        active[[2, 4, 12]] = True
        amount = np.zeros(13)
        amount[[0, 3, 12]] = 1
        event = dialogue_lab.control_onset(active, amount)
        self.assertEqual(event["latency_ms"], 200)
        self.assertEqual(event["first_200ms_active_coverage"], 0)
        summary = dialogue_lab.onset_summary([event])
        self.assertEqual(summary["within_100ms"], 0)
        self.assertEqual(summary["within_200ms"], 1)

    def test_onset_separates_release_at_onset_and_misses_from_latency(self):
        active = np.array([False, True, True])
        pre_open = dialogue_lab.control_onset(active, np.array([0.25, 0.125, 0]))
        missed = dialogue_lab.control_onset(active, np.zeros(3))
        self.assertEqual(pre_open["status"], "pre_open")
        self.assertEqual(missed["status"], "miss")
        self.assertIsNone(pre_open["latency_ms"])
        self.assertIsNone(missed["latency_ms"])
        summary = dialogue_lab.onset_summary([pre_open, missed])
        self.assertIsNone(summary["p50_ms"])
        self.assertIsNone(summary["p90_ms"])
        self.assertEqual(summary["first_200ms_active_coverage"], 0.25)
        hit = dialogue_lab.control_onset(active, np.array([0, 0, 1]))
        summary = dialogue_lab.onset_summary([pre_open, missed, hit])
        self.assertEqual(summary["closed"], 2)
        self.assertEqual(summary["misses"], 1)
        self.assertEqual(summary["within_100ms"], 1)
        self.assertEqual(summary["p50_ms"], 20)

    def test_dialogue_rejects_mismatched_model_and_partial_hops(self):
        weights = np.zeros(speech_lab.PARAMETERS)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "model.json"
            model = speech_lab.model_spec(weights, 0.5)
            for field, value in (
                ("lags", [0, 6, 2]),
                ("weights", [0]),
                ("weights", [np.nan] * len(weights)),
            ):
                path.write_text(json.dumps({**model, field: value}))
                with self.assertRaises(ValueError):
                    dialogue_lab.load_model(path)
        with self.assertRaisesRegex(RuntimeError, "complete stereo speech hop"):
            native(PROBE, np.append(weights, [0, 0]), "dialogue")

    def test_partitions_do_not_leak_speakers_or_words(self):
        with ZipFile(io.BytesIO(), "w") as archive:
            for speaker in range(5):
                for word in ("go", "yes", "right"):
                    for take in range(2):
                        archive.writestr(
                            f"mini_speech_commands/{word}/{speaker:08x}_nohash_{take}.wav",
                            b"",
                        )
            splits = speech_lab.partition(archive)
        speakers, words = set(), set()
        for paths in splits.values():
            ids = {p.stem.partition("_")[0] for p in paths}
            vocabulary = {p.parent.name for p in paths}
            self.assertTrue(speakers.isdisjoint(ids))
            self.assertTrue(words.isdisjoint(vocabulary))
            speakers.update(ids)
            words.update(vocabulary)

    def test_probe_rejects_truncated_or_invalid_input(self):
        with self.assertRaisesRegex(RuntimeError, "complete float32 records"):
            native(PROBE, np.ones(3), "spatial", 48000, 256, "bound", 1)
        with self.assertRaisesRegex(RuntimeError, "non-finite"):
            native(PROBE, np.full(4, np.inf), "spatial", 48000, 256, "fixed", 0)
        with self.assertRaisesRegex(RuntimeError, "non-finite"):
            native(
                PROBE, np.array([0, np.nan]), "peaks", 48000, 64, "direct", "adaptive"
            )

    def test_lookahead_preserves_quiet_edges_and_is_partition_invariant(self):
        x = np.random.default_rng(71).normal(0, 0.02, (1707, 2)).astype(np.float32)
        for policy in ("lookahead", "adaptive", "adaptive20"):
            quiet, _ = peak_lab.render(PROBE, x, 48000, 257, policy)
            np.testing.assert_array_equal(quiet, x)
            loud = x.copy()
            loud[[0, 64, 256, -1], 0] = 2
            small, _ = peak_lab.render(PROBE, loud, 48000, 64, policy)
            odd, _ = peak_lab.render(PROBE, loud, 48000, 257, policy)
            np.testing.assert_array_equal(small, odd)
            np.testing.assert_array_equal(small[:, 1], x[:, 1])
            self.assertLessEqual(peak_lab.peak8(small), -1)

    def test_lookahead_catches_the_scene_and_phase_peaks_missed_by_samples(self):
        rate = 44100
        stems = spatial_lab.scene(112, rate)[0].astype(np.float32)
        reference, _, _ = spatial_lab.render(PROBE, stems, ("fixed", 0), rate, 64)
        for source, audio in (
            ("quiet", stems[:, :2] + stems[:, 2:]),
            ("direct", peak_lab.tone(rate, rate / 4, np.pi / 4)),
        ):
            before, _ = peak_lab.render(PROBE, audio, rate, 64, "sample", source)
            if source == "quiet":
                np.testing.assert_allclose(before, reference[:, :2], atol=2e-6)
            self.assertGreater(peak_lab.peak8(before), 0)
            for policy in ("lookahead", "adaptive", "adaptive20"):
                after, _ = peak_lab.render(PROBE, audio, rate, 64, policy, source)
                self.assertLessEqual(peak_lab.peak8(after), -1)

    def test_adaptive_release_distinguishes_a_hit_from_sustained_bass(self):
        gain = []
        for end in (2400, 36000):
            x = np.full((end + 4800, 2), 0.01)
            x[:end] = 1.65 * np.sin(2 * np.pi * 80 * np.arange(end)[:, None] / 48000)
            y, _ = peak_lab.render(PROBE, x, 48000, 257, "adaptive")
            gain.append(y[end + 2400, 0] / 0.01)
        self.assertGreater(gain[0], gain[1] + 0.1)

    def test_lookahead_protects_reconstructed_broadband_peaks(self):
        x = peak_lab.broadband(48000)
        for policy in ("lookahead", "adaptive", "adaptive20"):
            y, _ = peak_lab.render(PROBE, x, 48000, 257, policy)
            self.assertLessEqual(peak_lab.peak8(y), -1)

    def test_playback_aligns_centered_cue_across_block_sizes(self):
        stems = spatial_lab.centered_cue()
        delay = peak_lab.playback_delay(PROBE)
        y = peak_lab.playback(PROBE, stems, 48000, 257, delay)
        np.testing.assert_array_equal(
            y, peak_lab.playback(PROBE, stems, 48000, 64, delay)
        )
        error = abs(spatial_lab.ild(y[3360:4320]))
        if delay:
            self.assertLess(error, 0.4)
        else:
            self.assertAlmostEqual(error, 4.376, delta=0.01)


if __name__ == "__main__":
    unittest.main()
