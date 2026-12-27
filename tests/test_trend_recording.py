import copy
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_trend_test_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui", "widgets")]

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QWidget
from widgets.trend_recording import TrendRecording, TrendRecordingWindow


def recording_data():
    return {
        "version": 1,
        "recorded_at": "2026-01-01T00:00:00",
        "interval_ms": 1000,
        "pens": [{"slot": 0, "name": "Temperature °C", "label": None, "color": "#ff0000"}],
        "ticks": [{"t": 0, "v": {"0": 1.5}}],
    }


class TrendRecordingLoadTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tempdir.cleanup()

    def write_recording(self, data):
        path = os.path.join(self.tempdir.name, "recording.mltrend")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
        return path

    def test_save_load_round_trip(self):
        data = recording_data()
        data["ticks"].append({"t": 1000, "v": {"0": 2}})
        path = os.path.join(self.tempdir.name, "roundtrip.mltrend")
        TrendRecording(data["pens"], data["interval_ms"], data["recorded_at"], data["ticks"]).save(path)

        loaded = TrendRecording.load(path)

        self.assertEqual(loaded.pens, data["pens"])
        self.assertEqual(loaded.ticks, data["ticks"])
        self.assertEqual(loaded.recorded_at, data["recorded_at"])

    def test_malformed_recordings_raise_value_error(self):
        cases = {}

        data = recording_data()
        data["pens"] = [{"slot": 0, "color": "#ff0000"}]
        cases["missing pen name"] = data

        data = recording_data()
        data["pens"][0]["slot"] = []
        cases["invalid pen slot"] = data

        data = recording_data()
        data["pens"].append(copy.deepcopy(data["pens"][0]))
        cases["duplicate pen slot"] = data

        data = recording_data()
        data["pens"][0]["label"] = 4
        cases["invalid pen label"] = data

        data = recording_data()
        data["recorded_at"] = 123
        cases["numeric recording date"] = data

        data = recording_data()
        data["ticks"][0]["v"]["0"] = "bad"
        cases["nonnumeric sample"] = data

        data = recording_data()
        data["ticks"][0]["v"]["0"] = float("nan")
        cases["nonfinite sample"] = data

        data = recording_data()
        data["ticks"][0]["v"] = {"bad": 1}
        cases["invalid tick slot"] = data

        data = recording_data()
        data["ticks"][0]["v"] = {"1": 1}
        cases["unknown tick slot"] = data

        data = recording_data()
        data["ticks"][0]["t"] = -1
        cases["negative time"] = data

        data = recording_data()
        data["ticks"] = [{"t": 2, "v": {"0": 1}}, {"t": 1, "v": {"0": 2}}]
        cases["decreasing time"] = data

        data = recording_data()
        data["ticks"][0]["t"] = float("inf")
        cases["nonfinite time"] = data

        data = recording_data()
        data["ticks"][0]["t"] = 2**31
        cases["excessive time"] = data

        for name, data in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    TrendRecording.load(self.write_recording(data))


class TrendRecordingWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.trend = QWidget()
        self.trend.parent_window = None
        self.trend._button_style = lambda: ""
        self.trend._input_style = lambda: ""
        self.window = TrendRecordingWindow(self.trend)

    def tearDown(self):
        self.window.close()
        self.trend.close()
        self.app.processEvents()
        self.tempdir.cleanup()

    def load_data(self, data):
        path = os.path.join(self.tempdir.name, "recording.mltrend")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(path, "")), \
                patch.object(QMessageBox, "critical") as critical, \
                patch.object(QMessageBox, "warning") as warning:
            self.window._load_replay()
        return critical, warning

    def test_malformed_file_shows_load_error_instead_of_raising(self):
        data = recording_data()
        data["pens"] = [{}]

        critical, warning = self.load_data(data)

        critical.assert_called_once()
        warning.assert_not_called()
        self.assertEqual(self.window._mode, "idle")

    def test_fractional_timestamp_renders_during_replay(self):
        data = recording_data()
        data["ticks"][0]["t"] = 1000.5
        critical, warning = self.load_data(data)

        self.window._render_replay_up_to(1000.5)

        critical.assert_not_called()
        warning.assert_not_called()
        self.assertEqual(self.window._mode, "replay")
        self.assertEqual(len(self.window._pen_series[0].points()), 1)


if __name__ == "__main__":
    unittest.main()
