import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_replay_incremental_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui", "widgets")]

from PySide6.QtWidgets import QApplication, QWidget
from widgets.trend_recording import TrendRecording, TrendRecordingWindow


class CountingSeries:
    def __init__(self, series):
        self.series = series
        self.pointsReplaced = series.pointsReplaced
        self.append_count = 0
        self.clear_count = 0

    def blockSignals(self, blocked):
        return self.series.blockSignals(blocked)

    def append(self, *args):
        if len(args) == 1 and isinstance(args[0], list):
            self.append_count += len(args[0])
        else:
            self.append_count += 1
        self.series.append(*args)

    def clear(self):
        self.clear_count += 1
        self.series.clear()

    def points(self):
        return self.series.points()


class IncrementalReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.trend = QWidget()
        self.trend.parent_window = None
        self.trend._button_style = lambda: ""
        self.trend._input_style = lambda: ""
        self.window = TrendRecordingWindow(self.trend)
        self.base = 1767225600000
        self.window._replay_base_epoch_ms = self.base
        self.window._mode = "replay"

    def tearDown(self):
        self.window.close()
        self.trend.close()
        self.app.processEvents()

    def set_recording(self, pens, ticks, duration):
        self.window._recording = TrendRecording(pens, 100, "2026-01-01T00:00:00", ticks)
        self.window._build_series_for_pens(pens)
        self.window.scrub_bar.setRange(0, duration)

    def points(self, slot):
        return [(point.x(), point.y()) for point in self.window._pen_series[slot].points()]

    def test_forward_and_backward_scrubs_match_full_rebuild(self):
        pens = [
            {"slot": 0, "name": "A", "label": "", "color": "#ff0000"},
            {"slot": 1, "name": "B", "label": "", "color": "#00ff00"},
        ]
        ticks = [
            {"t": 0, "v": {"0": 0, "1": 10}},
            {"t": 100, "v": {"0": 1}},
            {"t": 100, "v": {"1": 11}},
            {"t": 200, "v": {"0": 2, "1": 12}},
            {"t": 300, "v": {"0": 3, "1": 13}},
        ]
        self.set_recording(pens, ticks, 300)

        for elapsed in (0, 100, 200, 300, 100, 200, 0, 300):
            with self.subTest(elapsed=elapsed):
                self.window._render_replay_up_to(elapsed)
                for slot in (0, 1):
                    expected = [
                        (float(self.base + tick["t"]), float(tick["v"][str(slot)]))
                        for tick in ticks
                        if tick["t"] <= elapsed and str(slot) in tick["v"]
                    ]
                    self.assertEqual(self.points(slot), expected)

    def test_forward_replay_appends_each_point_once(self):
        pens = [{"slot": 0, "name": "A", "label": "", "color": "#ff0000"}]
        ticks = [{"t": elapsed, "v": {"0": elapsed / 100}} for elapsed in range(0, 1001, 100)]
        self.set_recording(pens, ticks, 1000)
        counter = CountingSeries(self.window._pen_series[0])
        self.window._pen_series[0] = counter
        notifications = []
        counter.pointsReplaced.connect(lambda: notifications.append(None))

        for elapsed in range(0, 1001, 100):
            self.window._render_replay_up_to(elapsed)

        self.assertEqual(counter.append_count, len(ticks))
        self.assertEqual(counter.clear_count, 0)
        self.assertEqual(len(notifications), len(ticks))
        self.assertEqual(self.points(0), [(float(self.base + tick["t"]), tick["v"]["0"]) for tick in ticks])

    def test_replay_preserves_blocked_series(self):
        pens = [{"slot": 0, "name": "A", "label": "", "color": "#ff0000"}]
        ticks = [{"t": 0, "v": {"0": 1}}, {"t": 100, "v": {"0": 2}}]
        self.set_recording(pens, ticks, 100)
        counter = CountingSeries(self.window._pen_series[0])
        self.window._pen_series[0] = counter
        notifications = []
        counter.pointsReplaced.connect(lambda: notifications.append(None))
        counter.blockSignals(True)
        try:
            self.window._render_replay_up_to(0)
            self.window._render_replay_up_to(100)
            self.assertEqual(counter.append_count, 2)
            self.assertEqual(notifications, [])
            self.assertTrue(counter.series.signalsBlocked())
        finally:
            counter.blockSignals(False)


if __name__ == "__main__":
    unittest.main()
