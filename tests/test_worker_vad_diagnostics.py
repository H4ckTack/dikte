"""What the log says about a recording the silence check threw away.

The user sees one level in dB; whoever is debugging a microphone needs the rest
of the numbers and which rule fired. These tests hold for a `vad` with
`diagnose()` and for one without it.
"""

import contextlib
import io
import math
import re
import unittest
from unittest import mock

from dikte import api
from dikte import config as cfg
from dikte import i18n
from dikte import paste
from dikte import vad
from dikte import worker
from tests.support import DikteTest, make_wav, speech

PREFIX = "dikte: silence check rejected a recording:"
# The whole line and nothing but: a field added without thinking about what it
# gives away has to be added here too.
LINE = re.compile(
    re.escape(PREFIX)
    + r" noise_db=-?\d+\.\d speech_db=-?\d+\.\d dynamic_db=-?\d+\.\d"
      r" voiced_seconds=\d+\.\d\d( effective_margin_db=\d+\.\d)?"
      r" reason=[a-z_]+\n")

QUIET = [0.0001] * 60                 # -80 dB from end to end
STEADY = [0.2] * 60                   # loud, but nothing rises above it
# Just over the floor and almost flat, with a few clicks long enough to count
# as voiced and too rare to move the 90th percentile.
_CLICKS = math.ceil(0.4 / worker.CHUNK_SECONDS)
HUM = [0.003] * (_CLICKS * 15) + [0.02] * _CLICKS
SPOKEN = [0.0005] * 40 + [0.2] * 20


class SilenceDiagnostics(DikteTest):
    def setUp(self):
        super().setUp()
        self.conf = self.config(openai_api_key="sk-test-secret",
                                openrouter_api_key="sk-or-test-secret",
                                cleanup_enabled=False)
        self.wav = make_wav(self.path("clip.wav"), speech(2.0))

    def without_diagnose(self):
        """Stand on a `vad` that has no diagnose(), whichever one is here."""
        self.enterContext(mock.patch.object(vad, "diagnose", None, create=True))

    def run_chain(self, rms, retry=None):
        """One run; returns (stderr, failure messages, the transcribe call)."""
        pipeline = worker.Pipeline(self.conf)
        failures = []
        pipeline.failed.connect(failures.append)
        log = io.StringIO()
        with contextlib.redirect_stderr(log), \
                mock.patch.object(api, "transcribe_detected",
                                  return_value=("Hello there.", "en")) as call, \
                mock.patch.object(paste, "copy"), \
                mock.patch.object(paste, "read_clipboard", return_value=b""):
            pipeline._work(self.wav, 2.0, rms, False, False,
                           retry=retry)
        return log.getvalue(), failures, call

    def fields(self, log):
        self.assertRegex(log, r"\A" + LINE.pattern + r"\Z")
        return dict(pair.split("=") for pair in log[len(PREFIX):].split())

    def assert_logged(self, rms, reason):
        log, failures, call = self.run_chain(rms)
        fields = self.fields(log)
        stats = vad.analyse(rms, worker.CHUNK_SECONDS,
                            self.conf["speech_margin_db"])
        self.assertEqual(fields["reason"], reason)
        for name in ("noise_db", "speech_db", "dynamic_db"):
            self.assertAlmostEqual(float(fields[name]), stats[name], delta=0.051)
        self.assertAlmostEqual(float(fields["voiced_seconds"]),
                               stats["voiced_seconds"], delta=0.0051)
        self.assertEqual(len(failures), 1)
        call.assert_not_called()

    # ---- the reason -------------------------------------------------------

    def test_a_recording_under_the_floor_says_so(self):
        self.without_diagnose()
        self.assert_logged(QUIET, "below_silence_floor")

    def test_a_recording_with_too_little_voice_says_so(self):
        self.without_diagnose()
        self.assert_logged(STEADY, "insufficient_voiced_duration")

    def test_a_flat_recording_near_the_floor_says_so(self):
        self.without_diagnose()
        self.assert_logged(HUM, "flat_dynamics_near_floor")

    def test_no_levels_at_all_still_logs_every_field(self):
        self.without_diagnose()
        self.assert_logged([], "below_silence_floor")

    def test_diagnose_decides_when_vad_has_one(self):
        with mock.patch.object(vad, "diagnose", create=True,
                               return_value=(True, "a_reason_of_its_own")) as ask:
            # Levels every rule would let through: only diagnose() says no.
            log, failures, call = self.run_chain(SPOKEN)
        ask.assert_called_once_with(
            vad.analyse(SPOKEN, worker.CHUNK_SECONDS,
                        self.conf["speech_margin_db"]),
            self.conf["silence_db"], self.conf["speech_margin_db"],
            self.conf["min_voiced_seconds"])
        self.assertEqual(self.fields(log)["reason"], "a_reason_of_its_own")
        self.assertEqual(len(failures), 1)
        call.assert_not_called()

    def test_the_effective_margin_is_logged_when_vad_reports_one(self):
        stats = {"noise_db": -80.0, "speech_db": -79.0, "dynamic_db": 1.0,
                 "voiced_seconds": 0.0, "effective_margin_db": 4.0}
        with mock.patch.object(vad, "analyse", return_value=stats):
            log, _, _ = self.run_chain(QUIET)
        self.assertEqual(self.fields(log)["effective_margin_db"], "4.0")

    def test_an_effective_margin_of_none_is_left_out(self):
        stats = {"noise_db": -80.0, "speech_db": -79.0, "dynamic_db": 1.0,
                 "voiced_seconds": 0.0, "effective_margin_db": None}
        with mock.patch.object(vad, "analyse", return_value=stats):
            log, failures, _ = self.run_chain(QUIET)
        self.assertNotIn("effective_margin_db", self.fields(log))
        self.assertEqual(len(failures), 1)

    # ---- when nothing is logged -------------------------------------------

    def test_nothing_is_logged_with_the_check_switched_off(self):
        self.conf["skip_silent"] = False
        log, failures, call = self.run_chain(QUIET)
        self.assertEqual((log, failures), ("", []))
        call.assert_called_once()

    def test_nothing_is_logged_for_speech(self):
        self.without_diagnose()
        log, failures, call = self.run_chain(SPOKEN)
        self.assertEqual((log, failures), ("", []))
        call.assert_called_once()

    def test_a_retry_is_neither_checked_nor_logged(self):
        """Its recording passed the check the first time round."""
        self.wav = make_wav(cfg.RECORDINGS_DIR / "kept.wav", speech(2.0))
        with mock.patch.object(vad, "analyse", wraps=vad.analyse) as check:
            log, failures, call = self.run_chain(
                QUIET, retry={"ts": 1.0, "audio": self.wav})
        check.assert_not_called()
        self.assertEqual((log, failures), ("", []))
        call.assert_called_once()

    # ---- what must not get out --------------------------------------------

    def test_the_line_gives_nothing_away(self):
        """No key, no path, no levels chunk by chunk."""
        rms = [0.000123456] * 60
        log, _, _ = self.run_chain(rms)
        self.fields(log)
        for secret in (self.conf["openai_api_key"],
                       self.conf["openrouter_api_key"],
                       str(self.wav), "clip.wav", self.root, str(rms[0]), "["):
            self.assertNotIn(secret, log)

    # ---- what the user reads ----------------------------------------------

    def test_the_message_is_the_one_it_always_was(self):
        for language, message in (("en", "No speech detected (-80 dB)"),
                                  ("tr", "Ses algılanmadı (-80 dB)")):
            with self.subTest(language=language):
                i18n.set_language(language)
                log, failures, _ = self.run_chain(QUIET)
                self.assertEqual(failures, [message])
                # The log is for grepping, so it does not follow the interface.
                self.assertEqual(self.fields(log)["reason"],
                                 "below_silence_floor")


if __name__ == "__main__":
    unittest.main()
