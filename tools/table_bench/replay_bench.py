"""Fresh-process Trend Replay render benchmark.

usage: python -I replay_bench.py <repo root> [ticks=20000] [pens=4] [memory_cycles=0]
Budget: 50 ms per update and 50 MiB additional RSS. Exits nonzero when missed.
"""
import os
import platform
import sys
import tempfile
import time

root = os.path.abspath(sys.argv[1])
tick_count = int(sys.argv[2]) if len(sys.argv) > 2 else 20000
pen_count = int(sys.argv[3]) if len(sys.argv) > 3 else 4
memory_cycles = int(sys.argv[4]) if len(sys.argv) > 4 else 0
tmp = tempfile.mkdtemp(prefix="mbl_replay_bench_")
os.environ.update(QT_QPA_PLATFORM="offscreen", APPDATA=tmp, LOCALAPPDATA=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, HOME=tmp)
sys.path[:0] = [root, os.path.join(root, "gui"), os.path.join(root, "gui", "widgets")]

import psutil
from PySide6 import __version__ as qt_version
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget
from widgets.trend_recording import TrendRecording, TrendRecordingWindow

app = QApplication([])
trend = QWidget()
trend.parent_window = None
trend._button_style = lambda: ""
trend._input_style = lambda: ""
window = TrendRecordingWindow(trend)
pens = [{"slot": slot, "name": f"P{slot}", "label": "", "color": "#ff0000"} for slot in range(pen_count)]
ticks = [
    {"t": index * 10, "v": {str(slot): index + slot for slot in range(pen_count)}}
    for index in range(tick_count)
]
window._recording = TrendRecording(pens, 10, "2026-01-01T00:00:00", ticks)
window._replay_base_epoch_ms = 1767225600000
window._build_series_for_pens(pens)
window._mode = "replay"
process = psutil.Process()
rss_before = process.memory_info().rss
samples = []
for fraction in (0.5, 0.6, 0.7, 0.8, 0.9, 1.0):
    started = time.perf_counter()
    window._render_replay_up_to(ticks[-1]["t"] * fraction)
    samples.append((time.perf_counter() - started) * 1000)
rss_after = process.memory_info().rss
rss_delta = (rss_after - rss_before) / 1048576

print(f"OS: {platform.platform()}")
print(f"Python: {platform.python_version()} PySide6: {qt_version}")
print(f"Dataset: {tick_count} ticks, {pen_count} pens, {tick_count * pen_count} points")
print("Render times ms:", ", ".join(f"{value:.1f}" for value in samples))
print(f"Average: {sum(samples) / len(samples):.1f} ms; max: {max(samples):.1f} ms; budget: 50 ms")
print(f"RSS delta: {rss_delta:.1f} MiB; budget: 50 MiB")

for cycle in range(memory_cycles):
    window._render_replay_up_to(ticks[-1]["t"])
    full = process.memory_info().rss
    window._render_replay_up_to(0)
    app.processEvents()
    QApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    reset = process.memory_info().rss
    print(f"cycle {cycle + 1}: full +{(full - rss_before) / 1048576:.1f} MiB, reset +{(reset - rss_before) / 1048576:.1f} MiB")

window.close()
trend.close()
app.processEvents()
app.quit()
if max(samples) > 50 or rss_delta > 50:
    raise SystemExit(1)
