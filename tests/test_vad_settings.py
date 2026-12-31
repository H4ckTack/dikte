"""The silence check's settings: their limits, their boxes, their words.

A margin below zero or a shortest speech of ten minutes turns the check into
one that passes everything or nothing, and neither says so: the dictation just
goes missing. So what these hold onto is that no way in, the file, the code,
the command line or the window, gets such a value as far as vad.py.
"""

import contextlib
import io
import os
import unittest
from unittest import mock

from PyQt6.QtWidgets import QApplication, QMessageBox

from dikte import cli
from dikte import config as cfg
from dikte import i18n
from dikte import settings_ui
from dikte import vad
from tests.support import DikteTest, only_these_tools

# One application for the whole run; Qt allows no second one.
_app = QApplication.instance() or QApplication([])


class Limits(DikteTest):
    def test_a_value_inside_the_limits_is_kept_as_it_is(self):
        conf = self.config(silence_db=-42.5, speech_margin_db=12.5,
                           min_voiced_seconds=0.75)
        self.assertEqual(conf["silence_db"], -42.5)
        self.assertEqual(conf["speech_margin_db"], 12.5)
        self.assertEqual(conf["min_voiced_seconds"], 0.75)

    def test_a_value_outside_the_limits_stops_at_the_nearest_one(self):
        for key, value, kept in (
            ("speech_margin_db", -5.0, 1.0),
            ("speech_margin_db", 400, 30.0),
            ("min_voiced_seconds", -1, 0.05),
            ("min_voiced_seconds", 999.0, 5.0),
            ("silence_db", -200.0, -80.0),
            ("silence_db", 0, -20.0),
        ):
            with self.subTest(key=key, value=value):
                self.assertEqual(self.config(**{key: value})[key], kept)

    def test_what_is_not_a_number_falls_back_to_the_default(self):
        for value in (None, "loud", [], True, float("nan"), float("inf"),
                      float("-inf")):
            with self.subTest(value=value):
                conf = self.config(speech_margin_db=value)
                self.assertEqual(conf["speech_margin_db"], 10.0)

    def test_a_file_edited_by_hand_is_limited_as_it_is_read(self):
        self.write_config({"silence_db": -500, "speech_margin_db": -3,
                           "min_voiced_seconds": "long"})
        conf = cfg.Config()
        self.assertEqual(conf["silence_db"], -80.0)
        self.assertEqual(conf["speech_margin_db"], 1.0)
        self.assertEqual(conf["min_voiced_seconds"], 0.3)

    def test_the_defaults_are_inside_their_own_limits(self):
        for key, (low, high) in cfg.LIMITS.items():
            with self.subTest(key=key):
                self.assertLessEqual(low, cfg.DEFAULTS[key])
                self.assertLessEqual(cfg.DEFAULTS[key], high)

    def test_the_command_line_cannot_store_a_negative_margin(self):
        with (mock.patch.object(cli, "_tell_instance_to_reload"),
              contextlib.redirect_stdout(io.StringIO())):
            cli.run(["config", "set", "speech_margin_db", "-5"])
        self.assertEqual(self.read_config_file()["speech_margin_db"], 1.0)

    def test_a_negative_margin_no_longer_lets_a_flat_recording_through(self):
        """The regression: with the margin under zero every chunk counted as
        voice, so a steady hum was sent off to be transcribed."""
        hum = [0.004] * 40
        self.assertFalse(vad.is_silent(vad.analyse(hum, 0.1, -5.0), -55.0, -5.0, 0.3))
        conf = self.config(speech_margin_db=-5.0)
        stats = vad.analyse(hum, 0.1, conf["speech_margin_db"])
        self.assertTrue(vad.is_silent(stats, conf["silence_db"],
                                      conf["speech_margin_db"],
                                      conf["min_voiced_seconds"]))


class Window(DikteTest):
    def setUp(self):
        super().setUp()
        # No device lists, no model lists over the network, no dialogue
        # waiting for somebody to press OK. The same as tests.test_ui.
        self.enterContext(only_these_tools())
        self.enterContext(mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "i3"}))
        self.enterContext(mock.patch.object(QMessageBox, "information"))
        for name in ("_load_models", "_load_transcribe_models", "_load_codex_models",
                     "_load_agy_models", "_load_hosted_models",
                     "_refresh_processing_devices"):
            self.enterContext(mock.patch.object(settings_ui.SettingsWindow, name))
        self.enterContext(mock.patch.object(settings_ui.LocalModelBox, "_fetch_models"))
        self.enterContext(mock.patch.object(settings_ui.hotkey, "APPLICATIONS_DIR",
                                            self.path("applications")))
        self.enterContext(mock.patch.object(settings_ui.hotkey, "SHORTCUTS_FILE",
                                            self.path("kglobalshortcutsrc")))

    def window(self, conf):
        window = settings_ui.SettingsWindow(conf)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        return window

    def test_the_boxes_show_what_is_stored(self):
        window = self.window(self.config(speech_margin_db=12.5,
                                         min_voiced_seconds=0.75))
        self.assertEqual(window.speech_margin_db.value(), 12.5)
        self.assertEqual(window.min_voiced_seconds.value(), 0.75)

    def test_what_is_saved_is_there_when_the_program_starts_again(self):
        window = self.window(cfg.Config())
        window.speech_margin_db.setValue(14.5)
        window.min_voiced_seconds.setValue(0.45)
        window._save()
        stored = self.read_config_file()
        self.assertEqual(stored["speech_margin_db"], 14.5)
        self.assertEqual(stored["min_voiced_seconds"], 0.45)
        again = self.window(cfg.Config())
        self.assertEqual(again.speech_margin_db.value(), 14.5)
        self.assertEqual(again.min_voiced_seconds.value(), 0.45)

    def test_an_edit_can_be_applied(self):
        """A box the form does not count leaves Apply greyed out over it."""
        for name in ("speech_margin_db", "min_voiced_seconds"):
            with self.subTest(box=name):
                window = self.window(cfg.Config())
                self.assertNotIn("general", window._dirty_pages)
                box = getattr(window, name)
                box.setValue(box.value() + 1)
                self.assertIn("general", window._dirty_pages)

    def test_the_boxes_stop_where_the_settings_do(self):
        window = self.window(cfg.Config())
        for key, limits in cfg.LIMITS.items():
            with self.subTest(key=key):
                box = getattr(window, key)
                self.assertEqual((box.minimum(), box.maximum()), limits)

    def test_the_arrows_move_each_box_by_a_useful_step(self):
        window = self.window(cfg.Config())
        self.assertEqual(window.speech_margin_db.singleStep(), 0.5)
        self.assertEqual(window.min_voiced_seconds.singleStep(), 0.05)

    def test_the_silence_tooltip_names_the_margin_in_use(self):
        window = self.window(self.config(speech_margin_db=17.5))
        self.assertIn("17.5 dB", window.silence_db.toolTip())
        window.speech_margin_db.setValue(6)
        self.assertIn(" 6 dB", window.silence_db.toolTip())
        self.assertNotIn("17.5", window.silence_db.toolTip())

    def test_the_tooltip_is_right_at_the_lowest_margin_too(self):
        """The box starts there, so loading it changes nothing and says so to
        nobody."""
        window = self.window(self.config(speech_margin_db=1.0))
        self.assertIn(" 1 dB", window.silence_db.toolTip())

    def words(self, window):
        """The labels and tooltips of the two boxes."""
        out = []
        for box in (window.speech_margin_db, window.min_voiced_seconds):
            out += [box.parentWidget().layout().labelForField(box).text(),
                    box.toolTip()]
        return out

    def test_every_word_of_the_new_rows_is_translated(self):
        self.write_config({"ui_language": "en"})
        english = self.words(self.window(cfg.Config()))
        self.write_config({"ui_language": "tr"})
        turkish = self.words(self.window(cfg.Config()))
        for source, shown in zip(english, turkish, strict=True):
            with self.subTest(source=source[:50]):
                self.assertTrue(source)
                self.assertIn(source, i18n.TR)
                self.assertEqual(shown, i18n.TR[source])


if __name__ == "__main__":
    unittest.main()
