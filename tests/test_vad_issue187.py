"""Issue #187: loud, clear speech thrown away as "No speech detected (-13 dB)".

A high-gain digital microphone puts its own noise floor at about -18 dB, so
speech at -13 dB rises only 5 dB above it and never reaches the default 10 dB
margin. The six recordings below, S1 to S6, are the ones the stage 1 report
measured, rebuilt as fixed per-chunk levels so every run sees the same numbers.

Two of them, S3 and S4, are speech that a `vad` without the adaptive margin
rejects and one with it (IP-1) keeps. Each has a test for either side, and the
one that does not apply is skipped, so this file holds before and after IP-1
is merged.
"""

import math
import os
import unittest

from dikte import config as cfg
from dikte import vad
from dikte import worker
from tests import test_worker

CHUNK = 1024 / 16000  # what worker.py feeds it: one chunk of the level meter

ADAPTIVE = hasattr(vad, "effective_margin_db")
before_ip1 = unittest.skipIf(ADAPTIVE, "the adaptive margin (IP-1) fixed this")
after_ip1 = unittest.skipUnless(ADAPTIVE, "needs the adaptive margin (IP-1)")


def levels(*runs):
    """(dB, chunks) pairs as the per-chunk RMS values the recorder hands over."""
    return [10 ** (db / 20) for db, chunks in runs for _ in range(chunks)]


# Sixty chunks each, 3.84 seconds. The 10th percentile is the floor and the
# 90th the speech, so the few peaks on top of S3 and S4 move neither.
QUIET_ROOM = levels((-65.14, 40), (-62.81, 20))                       # S1
CLEAN_SPEECH = levels((-55.10, 20), (-21.72, 40))                     # S2
ISSUE_187 = levels((-17.70, 40), (-12.72, 15), (-11.50, 5))           # S3
MODERATE_SPEECH = levels((-24.12, 40), (-17.65, 17), (-16.50, 3))     # S4
FAN_NOISE = levels((-29.71, 1), (-28.00, 1), (-26.22, 1)) * 20        # S5
STEADY_HUM = levels((-12.00, 60))                                     # S6

# S5 again, but loud enough to pass for speech by level alone: over the -25 dB
# IP-1 asks of speech, so only its 3 dB of dynamics give it away.
LOUD_FAN = levels((-20.50, 1), (-19.00, 1), (-17.50, 1)) * 20


def silent(rms_values, margin_db=10.0, **thresholds):
    """The decision as worker.py takes it: one margin, given to both halves."""
    stats = vad.analyse(rms_values, CHUNK, margin_db)
    return vad.is_silent(stats, margin_db=margin_db, **thresholds)


class ScenarioBase(unittest.TestCase):
    def assertMeasures(self, rms_values, *, noise, speech, dynamic):
        stats = vad.analyse(rms_values, CHUNK)
        self.assertAlmostEqual(stats["noise_db"], noise, places=2)
        self.assertAlmostEqual(stats["speech_db"], speech, places=2)
        self.assertAlmostEqual(stats["dynamic_db"], dynamic, places=2)

    def assertVoiced(self, rms_values, chunks, margin_db=10.0):
        stats = vad.analyse(rms_values, CHUNK, margin_db)
        self.assertAlmostEqual(stats["voiced_seconds"], chunks * CHUNK)


class Scenarios(ScenarioBase):
    """S1 to S6, by the numbers and by the decision."""

    def test_the_chunk_length_is_the_one_the_worker_uses(self):
        self.assertEqual(CHUNK, 0.064)
        self.assertEqual(worker.CHUNK_SECONDS, CHUNK)

    # ---- S1: a quiet room ---------------------------------------------------

    def test_s1_a_quiet_room_is_silent(self):
        self.assertMeasures(QUIET_ROOM, noise=-65.14, speech=-62.81, dynamic=2.33)
        for margin in (10.0, 3.0):
            with self.subTest(margin=margin):
                self.assertVoiced(QUIET_ROOM, 0, margin)
                self.assertTrue(silent(QUIET_ROOM, margin))

    # ---- S2: clean speech ---------------------------------------------------

    def test_s2_clean_speech_passes(self):
        self.assertMeasures(CLEAN_SPEECH, noise=-55.10, speech=-21.72, dynamic=33.38)
        self.assertVoiced(CLEAN_SPEECH, 40)
        self.assertFalse(silent(CLEAN_SPEECH))

    # ---- S3: the recording from the issue -----------------------------------

    def test_s3_measures_what_the_issue_reported(self):
        self.assertMeasures(ISSUE_187, noise=-17.70, speech=-12.72, dynamic=4.98)

    @before_ip1
    def test_s3_is_rejected_by_the_fixed_margin(self):
        """The bug itself: the gate sits at -7.7 dB, above everything said."""
        self.assertVoiced(ISSUE_187, 0)
        self.assertTrue(silent(ISSUE_187))

    @after_ip1
    def test_s3_passes_with_the_default_settings(self):
        self.assertVoiced(ISSUE_187, 20)
        self.assertFalse(silent(ISSUE_187))

    def test_s3_passes_with_a_margin_of_five(self):
        """The way around it today: lower speech_margin_db by hand."""
        stats = vad.analyse(ISSUE_187, CHUNK, 5.0)
        self.assertGreaterEqual(stats["voiced_seconds"], 0.3)
        self.assertFalse(silent(ISSUE_187, 5.0))

    @before_ip1
    def test_s3_only_just_passes_with_a_margin_of_five(self):
        # Five peaks, 0.32 s against the 0.3 s asked for: not a fix to rely on.
        self.assertVoiced(ISSUE_187, 5, 5.0)

    # ---- S4: speech with moderate dynamics ----------------------------------

    def test_s4_measures_as_loud_speech_over_a_high_floor(self):
        self.assertMeasures(MODERATE_SPEECH, noise=-24.12, speech=-17.65, dynamic=6.47)

    @before_ip1
    def test_s4_is_rejected_by_the_fixed_margin(self):
        self.assertVoiced(MODERATE_SPEECH, 0)
        self.assertTrue(silent(MODERATE_SPEECH))

    @before_ip1
    def test_s4_is_rejected_once_the_margin_passes_its_dynamics(self):
        """6.47 dB of dynamics: a margin of 7 leaves only the three peaks."""
        self.assertVoiced(MODERATE_SPEECH, 3, 7.0)
        self.assertTrue(silent(MODERATE_SPEECH, 7.0))

    def test_s4_passes_while_the_margin_is_under_its_dynamics(self):
        self.assertVoiced(MODERATE_SPEECH, 20, 6.0)
        self.assertFalse(silent(MODERATE_SPEECH, 6.0))

    @after_ip1
    def test_s4_passes_with_the_default_settings(self):
        self.assertVoiced(MODERATE_SPEECH, 20)
        self.assertFalse(silent(MODERATE_SPEECH))

    # ---- S5: a fan and nothing else -----------------------------------------

    def test_s5_fan_noise_is_silent(self):
        self.assertMeasures(FAN_NOISE, noise=-29.71, speech=-26.22, dynamic=3.49)
        for margin in (10.0, 5.0):
            with self.subTest(margin=margin):
                self.assertVoiced(FAN_NOISE, 0, margin)
                self.assertTrue(silent(FAN_NOISE, margin))

    def test_s5_a_margin_of_three_takes_the_fan_for_speech(self):
        """Why the default cannot simply be lowered (hypothesis 2).

        This pins a false positive on purpose: a margin somebody set to 3 is
        followed, and 1.28 seconds of fan then count as voice.
        """
        self.assertVoiced(FAN_NOISE, 20, 3.0)
        self.assertFalse(silent(FAN_NOISE, 3.0))

    # ---- S6: a loud, steady hum ---------------------------------------------

    def test_s6_a_steady_hum_is_silent_however_loud(self):
        stats = vad.analyse(STEADY_HUM, CHUNK)
        self.assertAlmostEqual(stats["speech_db"], -12.0, places=2)
        self.assertEqual(stats["dynamic_db"], 0.0)
        for margin in (10.0, 3.0):
            with self.subTest(margin=margin):
                self.assertVoiced(STEADY_HUM, 0, margin)
                self.assertTrue(silent(STEADY_HUM, margin))


class Edges(ScenarioBase):
    """Recordings too short, too empty or too close to a threshold."""

    def test_no_chunks_at_all_is_silent(self):
        self.assertMeasures([], noise=-120.0, speech=-120.0, dynamic=0.0)
        self.assertVoiced([], 0)
        self.assertTrue(silent([]))

    def test_a_recording_of_one_loud_chunk_is_silent(self):
        # It is its own floor, so it cannot rise above it.
        one = levels((-10.0, 1))
        self.assertVoiced(one, 0)
        self.assertTrue(silent(one))

    def test_one_loud_chunk_in_a_noisy_room_is_a_click(self):
        # -50 dB clears the absolute floor, so the duration is what decides.
        click = levels((-50.0, 59), (-10.0, 1))
        self.assertVoiced(click, 1)
        self.assertTrue(silent(click))

    def test_one_loud_chunk_over_a_high_floor_is_a_click(self):
        click = levels((-17.70, 59), (-5.0, 1))
        self.assertVoiced(click, 1)
        self.assertTrue(silent(click))

    def test_exactly_the_shortest_speech_is_long_enough(self):
        stats = vad.analyse(levels((-55.10, 30), (-21.72, 5)), CHUNK)
        exact = stats["voiced_seconds"]
        self.assertAlmostEqual(exact, 5 * CHUNK)
        self.assertFalse(vad.is_silent(stats, min_voiced_seconds=exact))
        self.assertTrue(vad.is_silent(
            stats, min_voiced_seconds=math.nextafter(exact, math.inf)))

    def test_the_default_shortest_speech_falls_between_four_and_five_chunks(self):
        four = levels((-55.10, 30), (-21.72, 4))    # 0.256 s
        five = levels((-55.10, 30), (-21.72, 5))    # 0.320 s
        self.assertTrue(silent(four))
        self.assertFalse(silent(five))


class WorkerDecision(test_worker.ChainBase):
    """What the decision costs: the API call, and the recording itself."""

    def assertThrownAway(self, run, level):
        self.assertEqual(run["failures"], [f"No speech detected ({level} dB)"])
        self.assertEqual(run["done"], [])
        for call in ("transcribe", "transcribe_detected", "cleanup", "copy", "press"):
            run[call].assert_not_called()
        self.assertFalse(os.path.exists(self.wav))

    def assertPasted(self, run):
        self.assertEqual(run["failures"], [])
        self.assertEqual(run["transcribe"].call_count
                         + run["transcribe_detected"].call_count, 1)
        run["copy"].assert_called_once_with("Book it for Thursday.")
        run["press"].assert_called_once()

    def test_recordings_without_speech_are_thrown_away_unsent(self):
        for name, rms, level in (("S1", QUIET_ROOM, -63),
                                 ("S5", FAN_NOISE, -26),
                                 ("S6", STEADY_HUM, -12)):
            with self.subTest(name):
                # The run before this one deleted its recording.
                test_worker.make_wav(self.wav, test_worker.speech(2.0))
                self.assertThrownAway(self.run_chain(rms=rms), level)

    def test_a_loud_fan_is_thrown_away_unsent(self):
        stats = vad.analyse(LOUD_FAN, CHUNK)
        self.assertGreater(stats["speech_db"], -25.0)
        self.assertAlmostEqual(stats["dynamic_db"], 3.0, places=2)
        # -17.5 sits between two whole numbers, so the level shown is worked
        # out the way worker.py does it rather than written down here.
        self.assertThrownAway(self.run_chain(rms=LOUD_FAN),
                              round(stats["speech_db"]))

    def test_clean_speech_is_pasted(self):
        self.assertPasted(self.run_chain(rms=CLEAN_SPEECH))

    @before_ip1
    def test_the_issue_as_the_user_met_it(self):
        """The message from the report, and a dictation that is gone."""
        self.assertThrownAway(self.run_chain(rms=ISSUE_187), -13)

    @after_ip1
    def test_the_recording_from_the_issue_is_pasted(self):
        self.assertPasted(self.run_chain(rms=ISSUE_187))

    @after_ip1
    def test_speech_with_moderate_dynamics_is_pasted(self):
        self.assertPasted(self.run_chain(rms=MODERATE_SPEECH))

    def test_the_margin_from_the_settings_reaches_the_decision(self):
        self.conf["speech_margin_db"] = 5.0
        self.assertPasted(self.run_chain(rms=ISSUE_187))

    def test_the_shortest_speech_from_the_settings_reaches_the_decision(self):
        self.conf["min_voiced_seconds"] = 3.0       # S2 holds 2.56 s of voice
        self.assertThrownAway(self.run_chain(rms=CLEAN_SPEECH), -22)

    def test_with_the_check_switched_off_nothing_is_thrown_away(self):
        self.conf["skip_silent"] = False
        for name, rms in (("S3", ISSUE_187), ("S5", FAN_NOISE)):
            with self.subTest(name):
                test_worker.make_wav(self.wav, test_worker.speech(2.0))
                self.assertPasted(self.run_chain(rms=rms))

    def test_a_rejected_recording_is_kept_when_the_setting_says_so(self):
        self.conf["keep_audio"] = True
        run = self.run_chain(rms=FAN_NOISE)
        self.assertEqual(run["failures"], ["No speech detected (-26 dB)"])
        self.assertFalse(os.path.exists(self.wav))
        self.assertEqual(len(list(cfg.RECORDINGS_DIR.iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
