import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_trend_retention_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui", "widgets")]

from PySide6.QtCharts import QLineSeries
from PySide6.QtCore import Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QSpinBox, QWidget
from widgets.trend_recording import TrendRecording, TrendRecordingWindow


class Pen:
    def __init__(self, slot):
        self.slot = slot
        self.name = f"P{slot}"
        self.label = ""
        self.device = ""
        self.type = "Holding Register"
        self.address = slot
        self.count = 1
        self.format = "U16"
        self.index = 0
        self.scale_mode = "Raw"
        self.color = QColor("#ff0000")

    def is_active(self):
        return True

    def display_name(self):
        return self.name


class Trend(QWidget):
    sample_tick = Signal(int, dict)

    def __init__(self, pen_count=4):
        super().__init__()
        self.parent_window = None
        self.pens = [Pen(slot) for slot in range(pen_count)]
        self.interval_input = QSpinBox()
        self.interval_input.setValue(100)

    def _button_style(self):
        return ""

    def _input_style(self):
        return ""


class CountingSeries:
    def __init__(self, series):
        self.series = series
        self.pointsReplaced = series.pointsReplaced
        self.appended = 0
        self.clears = 0
        self.remove_calls = 0
        self.work = 0

    def append(self, *args):
        count = len(args[0]) if len(args) == 1 and isinstance(args[0], list) else 1
        self.appended += count
        self.work += count
        self.series.append(*args)

    def clear(self):
        self.clears += 1
        self.work += 1
        self.series.clear()

    def blockSignals(self, blocked):
        return self.series.blockSignals(blocked)

    def points(self):
        raise AssertionError("live recording scanned series.points()")

    def removePoints(self, start, count):
        self.remove_calls += 1
        self.work += self.series.count()
        self.series.removePoints(start, count)


class TrendRetentionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.trend = Trend()
        self.window = TrendRecordingWindow(self.trend)
        self.base = 1767225600000

    def tearDown(self):
        if self.window._mode == "recording":
            self.window._stop_recording()
        self.window.close()
        self.trend.close()
        self.app.processEvents()
        self.tempdir.cleanup()

    def start(self, limit, counting=False):
        self.window.retention_spin.setValue(limit)
        self.window._start_recording()
        if counting:
            for slot, series in list(self.window._pen_series.items()):
                self.window._pen_series[slot] = CountingSeries(series)

    def record(self, values):
        index = len(self.window._recording.ticks) + self.window._recording.dropped_ticks
        self.window._on_recorded_tick(self.base + index * 100, values)

    def test_default_is_configurable_and_disabled_while_recording(self):
        from widgets.trend_recording import DEFAULT_RETENTION_TICKS
        self.assertEqual(self.window.retention_spin.value(), DEFAULT_RETENTION_TICKS)
        self.assertEqual(DEFAULT_RETENTION_TICKS, 10000)
        self.start(25)
        self.assertFalse(self.window.retention_spin.isEnabled())
        self.window._stop_recording()
        self.assertTrue(self.window.retention_spin.isEnabled())

    def test_retention_drops_oldest_whole_ticks_and_updates_extrema_incrementally(self):
        self.start(3)
        for index, value in enumerate((100, 1, 2, 3, 4)):
            self.record({0: value, 1: -value})
        recording = self.window._recording
        self.assertEqual([tick["t"] for tick in recording.ticks], [200, 300, 400])
        self.assertEqual(recording.retention_limit, 3)
        self.assertEqual(recording.dropped_ticks, 2)
        self.assertEqual(recording.dropped_samples, 4)
        self.assertAlmostEqual(self.window.axis_y.min(), -4.8)
        self.assertAlmostEqual(self.window.axis_y.max(), 4.8)
        self.assertIn("limit reached", self.window.status_label.text())
        self.assertIn("dropped", self.window.status_label.text())

    def test_duplicate_extrema_are_removed_by_sequence_not_by_value(self):
        self.start(2)
        for value in (2, 2, 1, 1, 3):
            self.record({0: value})
        self.assertEqual([tick["v"]["0"] for tick in self.window._recording.ticks], [1, 3])
        self.assertAlmostEqual(self.window.axis_y.min(), 0.8)
        self.assertAlmostEqual(self.window.axis_y.max(), 3.2)

    def test_export_contains_retained_ticks_and_explicit_drop_metadata(self):
        self.start(3)
        for index in range(5):
            self.record({0: index, 1: index + 10})
        path = Path(self.tempdir.name) / "retained.mltrend"
        self.window._recording.save(path)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["retention_limit"], 3)
        self.assertEqual(data["dropped_ticks"], 2)
        self.assertEqual(data["dropped_samples"], 4)
        self.assertEqual([tick["t"] for tick in data["ticks"]], [200, 300, 400])
        loaded = TrendRecording.load(path)
        self.assertEqual(loaded.retention_limit, 3)
        self.assertEqual(loaded.dropped_ticks, 2)
        self.assertEqual(loaded.dropped_samples, 4)
        with mock.patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")), \
                mock.patch.object(QMessageBox, "information") as information:
            self.window._export_recording()
        message = information.call_args.args[2]
        self.assertIn("2 older ticks", message)
        self.assertIn("not included", message)

    def test_retention_metadata_is_optional_and_validated(self):
        path = Path(self.tempdir.name) / "invalid.mltrend"
        base = {
            "version": 1,
            "recorded_at": "2026-01-01T00:00:00",
            "interval_ms": 100,
            "pens": [{"slot": 0, "name": "P0", "color": "#ff0000"}],
            "ticks": [{"t": 0, "v": {"0": 1}}],
        }
        path.write_text(json.dumps(base), encoding="utf-8")
        legacy = TrendRecording.load(path)
        self.assertIsNone(legacy.retention_limit)
        self.assertEqual(legacy.dropped_ticks, 0)
        self.assertEqual(legacy.dropped_samples, 0)
        invalid_values = {
            "retention_limit": (0, -1, 1.5, True, "10"),
            "dropped_ticks": (-1, 1.5, False, "1"),
            "dropped_samples": (-1, 1.5, False, "1"),
        }
        for key, values in invalid_values.items():
            for value in values:
                with self.subTest(key=key, value=value):
                    data = dict(base)
                    data[key] = value
                    path.write_text(json.dumps(data), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        TrendRecording.load(path)

    def test_sparse_pen_chart_drops_points_with_their_expired_ticks(self):
        self.start(3)
        self.record({0: 100, 1: -100})
        for value in (1, 2, 3, 4):
            self.record({0: value})
        self.assertEqual(self.window._pen_series[1].count(), 0)
        self.assertEqual(
            [point.y() for point in self.window._pen_series[0].points()],
            [2, 3, 4],
        )

    def test_reset_defers_every_removed_series_for_deletion(self):
        self.start(8)
        series_count = len(self.window._pen_series)
        self.assertGreater(series_count, 0)
        with mock.patch.object(QLineSeries, "deleteLater", autospec=True) as delete_later:
            self.window._reset_chart()
        self.assertEqual(delete_later.call_count, series_count)

    def test_live_work_is_bounded_and_never_scans_or_erases_on_every_tick(self):
        self.start(128, counting=True)
        series = list(self.window._pen_series.values())
        work_by_tick = []
        for index in range(2000):
            before = sum(item.work for item in series)
            self.record({slot: index + slot / 10 for slot in range(4)})
            work_by_tick.append(sum(item.work for item in series) - before)
        early = sum(work_by_tick[:500]) / 500
        late = sum(work_by_tick[-500:]) / 500
        self.assertLessEqual(len(self.window._recording.ticks), 128)
        self.assertEqual(self.window._recording.dropped_ticks, 2000 - 128)
        for item in series:
            self.assertLessEqual(item.series.count(), 128 + 12)
        self.assertLess(sum(item.remove_calls for item in series), 2000)
        self.assertLess(late, max(early * 3, early + 20))
        self.assertGreater(self.window._recording.dropped_samples, 0)


if __name__ == "__main__":
    unittest.main()
