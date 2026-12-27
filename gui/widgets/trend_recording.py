"""Trend Record/Replay: capture a running Trend to a file and play it back later.

Deliberately isolated from TrendWidget's own pens/chart/QLineSeries -- see
TrendRecordingWindow's docstring. Recording taps TrendWidget.sample_tick (emitted once
per poll tick from _poll_pens); replay renders entirely inside this window's own chart,
so a loaded recording can never appear in -- or be mistaken for -- the live Trend view.
"""
import json
import math
import os
import time
from collections import deque
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, QDateTime, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QFont
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QScrollBar, QFileDialog, QMessageBox, QSizePolicy, QSpinBox
)
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis, QDateTimeAxis

from theme import apply_dropdown_delegate

FILE_VERSION = 1
FILE_FILTER = "ModbusLens Trend Recording (*.mltrend)"
REPLAY_SPEEDS = [("1x", 1.0), ("2x", 2.0), ("4x", 4.0), ("8x", 8.0)]
REPLAY_TICK_MS = 100  # how often the replay driver advances its virtual clock
MAX_REPLAY_MS = 2**31 - 1
DEFAULT_RETENTION_TICKS = 10000
MAX_RETENTION_TICKS = 1000000
MAX_LIVE_TRIM_CHUNK = 128


def _is_finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


class TrendRecording:
    """A captured (or loaded) Trend run: frozen pen metadata + an ordered list of ticks.
    No Qt object references -- this is exactly what a .mltrend file holds.

    ticks: [{"t": ms_since_recording_start, "v": {"<pen_slot>": value, ...}}, ...]
    """

    def __init__(self, pens, interval_ms, recorded_at=None, ticks=None, retention_limit=None,
                 dropped_ticks=0, dropped_samples=0):
        self.pens = pens
        self.interval_ms = interval_ms
        self.recorded_at = recorded_at or datetime.now().isoformat(timespec="seconds")
        self.ticks = ticks if ticks is not None else []
        self.retention_limit = retention_limit
        self.dropped_ticks = dropped_ticks
        self.dropped_samples = dropped_samples

    def duration_ms(self):
        return self.ticks[-1]["t"] if self.ticks else 0

    def save(self, path):
        data = {
            "version": FILE_VERSION,
            "recorded_at": self.recorded_at,
            "interval_ms": self.interval_ms,
            "pens": self.pens,
            "ticks": list(self.ticks),
            "retention_limit": self.retention_limit,
            "dropped_ticks": self.dropped_ticks,
            "dropped_samples": self.dropped_samples,
        }
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)

    @staticmethod
    def load(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        # _load_replay only handles (OSError, ValueError, KeyError) around this call,
        # and its downstream consumers (_build_series_for_pens, duration_ms,
        # _render_replay_up_to) run outside that try -- so any structurally wrong but
        # valid-JSON file must fail HERE as ValueError, not later as AttributeError.
        if not isinstance(data, dict):
            raise ValueError("not a ModbusLens trend recording (root is not a JSON object)")
        recorded_at = data.get("recorded_at")
        if recorded_at is not None and not isinstance(recorded_at, str):
            raise ValueError("malformed recording: 'recorded_at' must be a string")
        pens = data.get("pens", [])
        if not isinstance(pens, list) or not all(isinstance(p, dict) for p in pens):
            raise ValueError("malformed recording: 'pens' must be a list of objects")
        slots = set()
        for pen in pens:
            slot = pen.get("slot")
            if isinstance(slot, bool) or not isinstance(slot, int) or slot < 0 or slot in slots:
                raise ValueError("malformed recording: pen slots must be unique non-negative integers")
            if not isinstance(pen.get("name"), str) or not isinstance(pen.get("color"), str):
                raise ValueError("malformed recording: each pen needs a string name and color")
            if pen.get("label") is not None and not isinstance(pen.get("label"), str):
                raise ValueError("malformed recording: pen labels must be strings")
            slots.add(slot)
        ticks = data.get("ticks", [])
        if not isinstance(ticks, list) or not all(isinstance(tick, dict) for tick in ticks):
            raise ValueError("malformed recording: 'ticks' must be a list of objects")
        previous_t = 0
        for tick in ticks:
            t = tick.get("t")
            values = tick.get("v")
            if (not _is_finite_number(t) or not 0 <= t <= MAX_REPLAY_MS
                    or t < previous_t or not isinstance(values, dict)):
                raise ValueError("malformed recording: invalid tick timestamp or values")
            previous_t = t
            for slot, value in values.items():
                try:
                    slot_id = int(slot)
                except (TypeError, ValueError, OverflowError):
                    raise ValueError("malformed recording: invalid tick pen slot") from None
                if slot_id not in slots or not _is_finite_number(value):
                    raise ValueError("malformed recording: invalid tick pen slot or sample value")
        retention_limit = data.get("retention_limit")
        if retention_limit is not None and (
                isinstance(retention_limit, bool) or not isinstance(retention_limit, int)
                or retention_limit < 1):
            raise ValueError("malformed recording: 'retention_limit' must be a positive integer")
        dropped = {}
        for key in ("dropped_ticks", "dropped_samples"):
            value = data.get(key, 0)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"malformed recording: {key!r} must be a non-negative integer")
            dropped[key] = value
        return TrendRecording(
            pens=pens,
            interval_ms=data.get("interval_ms", 1000),
            recorded_at=recorded_at,
            ticks=ticks,
            retention_limit=retention_limit,
            dropped_ticks=dropped["dropped_ticks"],
            dropped_samples=dropped["dropped_samples"],
        )


class TrendRecordingWindow(QDialog):
    """Standalone Record/Replay window opened from the Trend tab's "Record / Replay"
    button. Non-modal and reused across opens (TrendWidget keeps one instance alive and
    just show()/raise()s it), the same lazy-singleton pattern NetworkDiagnosticsDialog
    uses. Never reads or writes TrendWidget.pens/chart -- recording snapshots pen
    metadata once at start and only listens to TrendWidget.sample_tick; replay renders
    into this window's own QChart from a loaded file. That separation is deliberate:
    replayed data must never be able to show up in the live Trend view."""

    def __init__(self, trend_widget, parent=None):
        super().__init__(parent or trend_widget)
        self.trend_widget = trend_widget
        self.setWindowTitle("Trend Recording / Replay - ModbusLens")
        self.resize(900, 650)

        self._mode = "idle"  # "idle" | "recording" | "replay"
        self._recording = None  # TrendRecording currently being captured or loaded
        self._pen_series = {}  # pen slot (int) -> QLineSeries, this window's own chart
        self._record_start_epoch_ms = None
        self._replay_base_epoch_ms = None
        self._replay_elapsed_ms = 0
        self._replay_playing = False
        self._updating_scrub = False
        self._reset_live_recording_state()
        self._reset_replay_render_state()

        self._replay_timer = QTimer(self)
        self._replay_timer.timeout.connect(self._advance_replay)

        self._setup_ui()
        self._apply_mode()

    # --- Shared styling (reuse TrendWidget's, which itself reuses ModbusGUI's) ---

    def _button_style(self):
        return self.trend_widget._button_style()

    def _input_style(self):
        return self.trend_widget._input_style()

    def _colors(self):
        parent_window = getattr(self.trend_widget, "parent_window", None)
        if parent_window is not None and hasattr(parent_window, "_colors"):
            return parent_window._colors()
        return {}

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        self.heading_label = QLabel("RECORD / REPLAY")
        heading_font = QFont()
        heading_font.setPointSize(20)
        heading_font.setBold(True)
        self.heading_label.setFont(heading_font)
        self.heading_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.heading_label)

        self.status_label = QLabel("Start a recording or load a previous one below.")
        self.status_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.status_label)

        control_row = QHBoxLayout()
        self.record_btn = QPushButton("Start Recording")
        self.record_btn.setStyleSheet(self._button_style())
        self.record_btn.clicked.connect(self._on_record_button)
        control_row.addWidget(self.record_btn)

        self.load_btn = QPushButton("Load Replay")
        self.load_btn.setStyleSheet(self._button_style())
        self.load_btn.clicked.connect(self._load_replay)
        control_row.addWidget(self.load_btn)

        self.export_btn = QPushButton("Export...")
        self.export_btn.setStyleSheet(self._button_style())
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._export_recording)
        control_row.addWidget(self.export_btn)
        control_row.addStretch()
        layout.addLayout(control_row)

        retention_row = QHBoxLayout()
        retention_row.addWidget(QLabel("Live retention (ticks):"))
        self.retention_spin = QSpinBox()
        self.retention_spin.setRange(1, MAX_RETENTION_TICKS)
        self.retention_spin.setValue(DEFAULT_RETENTION_TICKS)
        self.retention_spin.setToolTip(
            "Oldest whole ticks are discarded after this limit. Charts trim in bounded chunks; "
            "exports contain retained ticks plus explicit dropped-tick and dropped-sample counts."
        )
        self.retention_spin.setStyleSheet(self._input_style())
        retention_row.addWidget(self.retention_spin)
        retention_row.addStretch()
        layout.addLayout(retention_row)

        self.chart = QChart()
        self.chart.legend().setVisible(True)
        self.chart.legend().setAlignment(Qt.AlignBottom)
        self.axis_x = QDateTimeAxis()
        self.axis_x.setFormat("HH:mm:ss")
        self.chart.addAxis(self.axis_x, Qt.AlignBottom)
        self.axis_y = QValueAxis()
        self.chart.addAxis(self.axis_y, Qt.AlignLeft)
        now = QDateTime.currentDateTime()
        self.axis_x.setRange(now.addSecs(-60), now)
        self.axis_y.setRange(0, 100)

        self.chart_view = QChartView(self.chart)
        self.chart_view.setRenderHint(QPainter.Antialiasing)
        self.chart_view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        layout.addWidget(self.chart_view, 1)

        self.scrub_bar = QScrollBar(Qt.Horizontal)
        self.scrub_bar.setEnabled(False)
        self.scrub_bar.valueChanged.connect(self._on_scrub_moved)
        layout.addWidget(self.scrub_bar)

        transport_row = QHBoxLayout()
        self.play_btn = QPushButton("Play")
        self.play_btn.setStyleSheet(self._button_style())
        self.play_btn.clicked.connect(self._toggle_play)
        transport_row.addWidget(self.play_btn)

        transport_row.addWidget(QLabel("Speed:"))
        self.speed_combo = QComboBox()
        for label, _factor in REPLAY_SPEEDS:
            self.speed_combo.addItem(label)
        self.speed_combo.setStyleSheet(self._input_style())
        apply_dropdown_delegate(
            self.speed_combo,
            getattr(getattr(self.trend_widget, "parent_window", None), "_theme_mode", "light"),
        )
        transport_row.addWidget(self.speed_combo)
        transport_row.addStretch()
        layout.addLayout(transport_row)

    # --- Mode / heading ---

    def _apply_mode(self):
        c = self._colors()
        if self._mode == "recording":
            text, color = "● RECORDING", c.get("error", "#D32F2F")
        elif self._mode == "replay":
            text, color = "▶ REPLAY", c.get("accent", "#1565C0")
        else:
            text, color = "RECORD / REPLAY", c.get("text", "#000000")
        self.heading_label.setText(text)
        self.heading_label.setStyleSheet(f"color: {color};")

        self.record_btn.setText("Stop Recording" if self._mode == "recording" else "Start Recording")
        self.retention_spin.setEnabled(self._mode == "idle")
        self.load_btn.setEnabled(self._mode != "recording")
        self.export_btn.setEnabled(self._recording is not None and bool(self._recording.ticks))
        transport_enabled = self._mode == "replay"
        self.play_btn.setEnabled(transport_enabled)
        self.speed_combo.setEnabled(transport_enabled)
        self.scrub_bar.setEnabled(transport_enabled)

    # --- Shared chart helpers ---

    def _reset_live_recording_state(self):
        self._live_point_sequences = deque()
        self._live_extrema = {}
        self._live_sequence = 0
        self._live_series_point_counts = {}
        self._live_series_pending_removals = {}

    def _reset_replay_render_state(self):
        self._replay_tick_index = 0
        self._replay_rendered_until = 0
        self._replay_last_t = 0
        self._replay_y_min = None
        self._replay_y_max = None

    def _reset_chart(self):
        self._replay_timer.stop()
        self._replay_playing = False
        self.play_btn.setText("Play")
        for series in self._pen_series.values():
            self.chart.removeSeries(series)
            series.deleteLater()
        self._pen_series = {}
        self._reset_live_recording_state()
        self._reset_replay_render_state()
        self.scrub_bar.setEnabled(False)

    def _build_series_for_pens(self, pens):
        for pen_data in pens:
            series = QLineSeries()
            series.setName(pen_data.get("label") or pen_data["name"])
            series.setPen(QPen(QColor(pen_data["color"]), 2))
            self.chart.addSeries(series)
            series.attachAxis(self.axis_x)
            series.attachAxis(self.axis_y)
            self._pen_series[pen_data["slot"]] = series

    def _set_y_range(self, lo, hi):
        if lo == hi:
            lo -= 1
            hi += 1
        margin = (hi - lo) * 0.1
        self.axis_y.setRange(lo - margin, hi + margin)

    def _append_live_extreme(self, slot, sequence, value):
        minimum, maximum = self._live_extrema.setdefault(slot, (deque(), deque()))
        while minimum and minimum[-1][1] >= value:
            minimum.pop()
        minimum.append((sequence, value))
        while maximum and maximum[-1][1] <= value:
            maximum.pop()
        maximum.append((sequence, value))

    def _expire_live_extreme(self, slot, sequence):
        minimum, maximum = self._live_extrema[slot]
        if minimum and minimum[0][0] == sequence:
            minimum.popleft()
        if maximum and maximum[0][0] == sequence:
            maximum.popleft()

    def _update_y_range(self):
        lower = None
        upper = None
        for minimum, maximum in self._live_extrema.values():
            if minimum:
                value = minimum[0][1]
                lower = value if lower is None else min(lower, value)
            if maximum:
                value = maximum[0][1]
                upper = value if upper is None else max(upper, value)
        if lower is not None:
            self._set_y_range(lower, upper)

    def _trim_live_series_if_needed(self):
        limit = self._recording.retention_limit
        chunk = max(1, min(MAX_LIVE_TRIM_CHUNK, limit // 10))
        pending = self._live_series_pending_removals
        if not any(count >= chunk for count in pending.values()):
            return
        for slot, series in self._pen_series.items():
            remove_count = pending.get(slot, 0)
            if not remove_count:
                continue
            was_blocked = series.blockSignals(True)
            try:
                series.removePoints(0, remove_count)
            finally:
                series.blockSignals(was_blocked)
            if not was_blocked:
                series.pointsReplaced.emit()
            self._live_series_point_counts[slot] -= remove_count
            pending[slot] = 0

    # --- Recording ---

    def _on_record_button(self):
        if self._mode == "recording":
            self._stop_recording()
        else:
            self._start_recording()

    def _snapshot_active_pens(self):
        return [
            {
                "slot": pen.slot, "name": pen.name, "label": pen.display_name() if pen.device else pen.label,
                "device": pen.device, "type": pen.type,
                "address": pen.address, "count": pen.count, "format": pen.format,
                "index": pen.index, "scale_mode": pen.scale_mode, "color": pen.color.name(),
            }
            for pen in self.trend_widget.pens if pen.is_active()
        ]

    def _start_recording(self):
        pens = self._snapshot_active_pens()
        if not pens:
            QMessageBox.warning(self, "No Pens", "Add at least one active pen in Trend before recording.")
            return

        if self._mode == "recording":
            self._stop_recording()
        self._reset_chart()

        interval_ms = self.trend_widget.interval_input.value()
        self._recording = TrendRecording(
            pens=pens, interval_ms=interval_ms, ticks=deque(),
            retention_limit=self.retention_spin.value(),
        )
        self._build_series_for_pens(pens)
        self._record_start_epoch_ms = None
        self.trend_widget.sample_tick.connect(self._on_recorded_tick)

        self._mode = "recording"
        self._apply_mode()
        self.status_label.setText("Recording... 0 samples")

    def _on_recorded_tick(self, epoch_ms, values):
        if self._mode != "recording" or self._recording is None:
            return
        if self._record_start_epoch_ms is None:
            self._record_start_epoch_ms = epoch_ms

        t = epoch_ms - self._record_start_epoch_ms
        recorded_values = {}
        point_sequences = {}
        for slot, value in values.items():
            series = self._pen_series.get(slot)
            if series is None:
                continue
            sequence = self._live_sequence
            self._live_sequence += 1
            series.append(epoch_ms, value)
            self._live_series_point_counts[slot] = self._live_series_point_counts.get(slot, 0) + 1
            self._append_live_extreme(slot, sequence, value)
            recorded_values[str(slot)] = value
            point_sequences[slot] = sequence
        if not recorded_values:
            return
        self._recording.ticks.append({"t": t, "v": recorded_values})
        self._live_point_sequences.append(point_sequences)

        pending_removals = self._live_series_pending_removals
        while len(self._recording.ticks) > self._recording.retention_limit:
            expired = self._live_point_sequences.popleft()
            self._recording.ticks.popleft()
            self._recording.dropped_ticks += 1
            self._recording.dropped_samples += len(expired)
            for slot, sequence in expired.items():
                self._expire_live_extreme(slot, sequence)
                pending_removals[slot] = pending_removals.get(slot, 0) + 1
        self._trim_live_series_if_needed()
        self._update_y_range()
        now = QDateTime.fromMSecsSinceEpoch(epoch_ms)
        self.axis_x.setRange(now.addSecs(-60), now)

        elapsed_s = t / 1000
        retained = len(self._recording.ticks)
        if self._recording.dropped_ticks:
            self.status_label.setText(
                f"Recording... {elapsed_s:.0f}s elapsed, {retained}/{self._recording.retention_limit} "
                f"ticks retained -- limit reached, {self._recording.dropped_ticks} oldest ticks dropped"
            )
        else:
            self.status_label.setText(f"Recording... {elapsed_s:.0f}s elapsed, {retained} samples")

    def _stop_recording(self):
        try:
            self.trend_widget.sample_tick.disconnect(self._on_recorded_tick)
        except (RuntimeError, TypeError):
            pass
        self._mode = "idle"
        self._apply_mode()
        count = len(self._recording.ticks) if self._recording else 0
        if self._recording and self._recording.dropped_ticks:
            self.status_label.setText(
                f"Recording stopped -- {count} ticks retained; {self._recording.dropped_ticks} older ticks "
                f"({self._recording.dropped_samples} pen samples) dropped by the retention limit. "
                "Export saves retained ticks only."
            )
        else:
            self.status_label.setText(f"Recording stopped -- {count} samples captured. Use Export to save.")

    # --- Replay ---

    def _load_replay(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load Trend Recording", "", FILE_FILTER)
        if not path:
            return
        try:
            recording = TrendRecording.load(path)
        except (OSError, ValueError, KeyError) as e:
            QMessageBox.critical(self, "Load Failed", f"Could not load recording: {e}")
            return
        if not recording.pens or not recording.ticks:
            QMessageBox.warning(self, "Empty Recording", "That file has no pens or no samples to replay.")
            return

        if self._mode == "recording":
            self._stop_recording()
        self._reset_chart()
        self._recording = recording
        self._build_series_for_pens(recording.pens)

        # Anchor the replay's x-axis to when it was actually recorded (not "now") --
        # showing the original wall-clock time keeps a loaded replay visibly historical,
        # never confusable with the live Trend view's current timestamps.
        self._replay_base_epoch_ms = self._parse_recorded_at_epoch_ms(recording.recorded_at)
        self._replay_elapsed_ms = 0

        duration = recording.duration_ms()
        self.scrub_bar.setRange(0, max(0, duration))
        self.scrub_bar.setValue(0)

        self._mode = "replay"
        self._apply_mode()
        self._render_replay_up_to(0)
        retention_note = (
            f"; export retained these after dropping {recording.dropped_ticks} older ticks"
            if recording.dropped_ticks else ""
        )
        self.status_label.setText(
            f"Loaded {os.path.basename(path)} -- {len(recording.ticks)} samples, "
            f"{duration / 1000:.0f}s{retention_note}"
        )

    @staticmethod
    def _parse_recorded_at_epoch_ms(recorded_at):
        dt = QDateTime.fromString(recorded_at or "", Qt.ISODate)
        if not dt.isValid():
            dt = QDateTime.currentDateTime()
        return dt.toMSecsSinceEpoch()

    def _toggle_play(self):
        if self._mode != "replay" or self._recording is None:
            return
        self._replay_playing = not self._replay_playing
        self.play_btn.setText("Pause" if self._replay_playing else "Play")
        if self._replay_playing:
            if self._replay_elapsed_ms >= self._recording.duration_ms():
                self._replay_elapsed_ms = 0
            self._replay_timer.start(REPLAY_TICK_MS)
        else:
            self._replay_timer.stop()

    def _current_speed(self):
        return REPLAY_SPEEDS[self.speed_combo.currentIndex()][1]

    def _advance_replay(self):
        if self._recording is None:
            return
        self._replay_elapsed_ms += REPLAY_TICK_MS * self._current_speed()
        duration = self._recording.duration_ms()
        if self._replay_elapsed_ms >= duration:
            self._replay_elapsed_ms = duration
            self._render_replay_up_to(self._replay_elapsed_ms)
            self._replay_playing = False
            self.play_btn.setText("Play")
            self._replay_timer.stop()
            return
        self._render_replay_up_to(self._replay_elapsed_ms)

    def _render_replay_up_to(self, elapsed_ms):
        """Append new ticks for forward playback and rebuild only after backward seeks."""
        if self._recording is None:
            return
        if elapsed_ms < self._replay_rendered_until:
            for series in self._pen_series.values():
                series.clear()
            self._reset_replay_render_state()

        pen_series = self._pen_series
        batches = {slot: [] for slot in pen_series}
        ticks = self._recording.ticks
        tick_count = len(ticks)
        tick_index = self._replay_tick_index
        last_t = self._replay_last_t
        base_epoch_ms = self._replay_base_epoch_ms
        y_min = self._replay_y_min
        y_max = self._replay_y_max
        while tick_index < tick_count:
            tick = ticks[tick_index]
            if tick["t"] > elapsed_ms:
                break
            last_t = tick["t"]
            x_ms = base_epoch_ms + last_t
            for slot_str, value in tick["v"].items():
                slot = int(slot_str)
                if slot not in batches:
                    continue
                batches[slot].append(QPointF(x_ms, value))
                if y_min is None or value < y_min:
                    y_min = value
                if y_max is None or value > y_max:
                    y_max = value
            tick_index += 1

        for slot, points in batches.items():
            if points:
                series = pen_series[slot]
                was_blocked = series.blockSignals(True)
                try:
                    series.append(points)
                finally:
                    series.blockSignals(was_blocked)
                if not was_blocked:
                    series.pointsReplaced.emit()
        self._replay_tick_index = tick_index
        self._replay_last_t = last_t
        self._replay_y_min = y_min
        self._replay_y_max = y_max
        self._replay_rendered_until = elapsed_ms
        if y_min is not None:
            self._set_y_range(y_min, y_max)

        window_start = QDateTime.fromMSecsSinceEpoch(self._replay_base_epoch_ms)
        window_end = QDateTime.fromMSecsSinceEpoch(int(self._replay_base_epoch_ms + max(self._replay_last_t, 1000)))
        self.axis_x.setRange(window_start, window_end)

        self._updating_scrub = True
        try:
            self.scrub_bar.setValue(int(elapsed_ms))
        finally:
            self._updating_scrub = False

        duration = self._recording.duration_ms()
        self.status_label.setText(f"Replaying... {elapsed_ms / 1000:.0f}s / {duration / 1000:.0f}s")

    def _on_scrub_moved(self, value):
        if self._updating_scrub or self._mode != "replay":
            return
        self._replay_elapsed_ms = value
        self._render_replay_up_to(value)

    # --- Export ---

    def _export_recording(self):
        if self._recording is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Trend Recording",
            f"trend_recording_{time.strftime('%Y%m%d_%H%M%S')}.mltrend", FILE_FILTER
        )
        if not path:
            return
        try:
            self._recording.save(path)
        except OSError as e:
            QMessageBox.critical(self, "Export Failed", f"Could not save recording: {e}")
            return
        if self._recording.dropped_ticks:
            message = (
                f"Recording saved to {path}\n\nExport contains {len(self._recording.ticks)} retained ticks. "
                f"{self._recording.dropped_ticks} older ticks ({self._recording.dropped_samples} pen samples) "
                "were dropped by the retention limit and are not included."
            )
        else:
            message = f"Recording saved to {path}"
        QMessageBox.information(self, "Export Complete", message)
