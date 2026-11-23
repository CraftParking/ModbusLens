import csv
import os
import time

from PySide6.QtCore import Qt, QTimer, QDateTime, QEvent, QMargins, QPointF, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QSpinBox, QDoubleSpinBox, QCheckBox, QLineEdit, QDialog, QTableWidget,
    QTableWidgetItem, QHeaderView, QColorDialog, QFileDialog, QMessageBox, QGroupBox,
    QAbstractItemView, QSizePolicy, QDateTimeEdit, QListWidget, QListWidgetItem,
    QScrollBar, QGraphicsLineItem, QTabBar, QStackedWidget, QMenu, QInputDialog
)
from PySide6.QtCharts import QChart, QChartView, QLineSeries, QValueAxis, QDateTimeAxis
from PySide6.QtPrintSupport import QPrinter

from modbus_meta import MULTI_WORD_FORMATS
from theme import apply_dropdown_delegate
from wheel_guard import install_wheel_guard
from widgets.trend_recording import TrendRecordingWindow

MAX_PENS = 20
MAX_POINTS_PER_PEN = 20000  # rolling cap so a long-running trend doesn't grow memory forever

TIME_WINDOWS = [
    ("1 min", 60), ("5 min", 300), ("15 min", 900), ("30 min", 1800),
    ("1 hour", 3600), ("4 hours", 14400), ("8 hours", 28800), ("24 hours", 86400),
]
MIN_WINDOW_SECONDS = 5
MAX_WINDOW_SECONDS = 7 * 24 * 3600

DEFAULT_PEN_COLORS = [
    "#E6194B", "#3CB44B", "#DAA520", "#4363D8", "#F58231", "#911EB4",
    "#42D4D4", "#F032E6", "#9AA300", "#E67AA3", "#008080", "#9A6EBF",
    "#9A6324", "#B8860B", "#800000", "#3D9970", "#808000", "#D2691E",
    "#000075", "#696969",
]

# Trend pens plot a value over time, so only analog (register) data sources make
# sense here -- Coil/Discrete Input and the Bool format are digital/on-off and are
# intentionally left out (unlike the Tags tab, which supports both).
TAG_TYPES = ["Holding Register", "Input Register"]
VALUE_FORMATS = ["U16", "S16", *MULTI_WORD_FORMATS, "Hex"]


class TrendPen:
    """Configuration plus live chart series for one trend pen."""

    def __init__(self, slot, color):
        self.slot = slot
        self.enabled = False
        self.name = ""  # the bound tag's exact name -- used to match Tags-tab scaling config, not for display
        self.device = ""  # the bound tag's device -- two meters can both have a "V1"; reads go to this one
        self.calc = False  # bound to a calculated tag: plots its computed value, never reads the wire
        self.show_device = False  # set by TrendWidget while there are 2+ devices (see display_name)
        self.label = ""  # optional custom display name; falls back to `name` when blank (see display_name)
        self.type = "Holding Register"
        self.address = 0
        self.count = 1
        self.format = "U16"
        self.index = 0  # which decoded element to plot out of a multi-register tag (0 = first)
        self.scale_mode = "Auto"  # "Auto" (follow the tag's own scaling config), "Raw", or "Scaled"
        self.color = QColor(color)
        self.series = None  # QLineSeries, created once the pen is enabled with a name

    def is_active(self):
        return self.enabled and bool(self.name)

    def display_name(self):
        if self.label.strip():
            return self.label.strip()
        return f"{self.name} ({self.device})" if self.show_device and self.device else self.name


def tag_key(tag):
    """A tag's identity across devices: (device, name)."""
    return (tag.get("device", ""), tag["name"])


def _multi_device(tags):
    return len({t.get("device", "") for t in tags}) > 1


def tag_title(tag, show_device):
    return f"{tag['name']}  ({tag['device']})" if show_device and tag.get("device") else tag["name"]


MAX_PAGES = 10


class TrendPage:
    """One Trend page: its own chart, axes and MAX_PENS pens. Pen slots are unique across
    pages (page k's pens are k*MAX_PENS ...), so a poll tick's {slot: value} -- what
    recordings store -- never mixes two pages' pens up."""

    def __init__(self, name, number):
        self.name = name
        self.pens = [TrendPen(number * MAX_PENS + i, DEFAULT_PEN_COLORS[i % len(DEFAULT_PEN_COLORS)])
                     for i in range(MAX_PENS)]
        self.chart = None
        self.axis_x = None
        self.axis_y = None
        self.chart_view = None
        self.cursor_line = None


class ColorButton(QPushButton):
    """Small swatch button that opens a color picker on click, like a SCADA pen color cell."""

    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.setFixedWidth(48)
        self.color = QColor(color)
        self.clicked.connect(self._pick_color)
        self._update_swatch()

    def _update_swatch(self):
        self.setStyleSheet(f"background-color: {self.color.name()}; border: 1px solid #888888;")

    def _pick_color(self):
        # Parented to self.window() rather than self: QColorDialog inherits its parent's
        # stylesheet, and this button's own background-color swatch style would otherwise
        # bleed into the whole dialog (and flatten its buttons along with it).
        chosen = QColorDialog.getColor(self.color, self.window(), "Select Color")
        if chosen.isValid():
            self.color = chosen
            self._update_swatch()


def _switch_to_tags_tab(main_window):
    tab_widget = getattr(main_window, "tab_widget", None) if main_window is not None else None
    if tab_widget is None:
        return
    for i in range(tab_widget.count()):
        if tab_widget.tabText(i) == "Tags":
            tab_widget.setCurrentIndex(i)
            return


class TagPickerDialog(QDialog):
    def __init__(self, tags, parent=None, hint_text=None, empty_hint_text=None):
        super().__init__(parent)
        self.setWindowTitle("Select Tag")
        self.resize(260, 360)
        self._chosen = None
        self._want_add_tag = False

        layout = QVBoxLayout(self)

        if hint_text is None:
            hint_text = "Only analog tags allowed"
        if empty_hint_text is None:
            empty_hint_text = "No analog tags yet"
        hint = QLabel(hint_text if tags else empty_hint_text)
        hint.setStyleSheet("color: #888888; font-size: 11px;")
        layout.addWidget(hint)

        # Two meters usually share a register map, so the same names appear once per
        # device: label each row with its device and offer a device filter.
        self._multi = _multi_device(tags)
        self.device_combo = None
        if self._multi:
            self.resize(320, 420)
            device_row = QHBoxLayout()
            device_row.addWidget(QLabel("Device:"))
            self.device_combo = QComboBox()
            self.device_combo.addItem("All devices", None)
            for device in dict.fromkeys(t.get("device", "") for t in tags):
                self.device_combo.addItem(device, device)
            self.device_combo.currentIndexChanged.connect(self._apply_device_filter)
            device_row.addWidget(self.device_combo, 1)
            layout.addLayout(device_row)

        self.list_widget = QListWidget()
        ordered = sorted(tags, key=lambda t: t.get("device", "")) if self._multi else tags
        for tag in ordered:
            item = QListWidgetItem(tag_title(tag, self._multi))
            item.setData(Qt.UserRole, tag)
            self.list_widget.addItem(item)
        self.list_widget.itemDoubleClicked.connect(self._accept_item)
        layout.addWidget(self.list_widget, 1)

        button_row = QHBoxLayout()
        add_tag_btn = QPushButton("Add Tag...")
        add_tag_btn.clicked.connect(self._choose_add_tag)
        button_row.addWidget(add_tag_btn)
        button_row.addStretch()
        ok_btn = QPushButton("OK")
        ok_btn.clicked.connect(self._accept_selected)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(ok_btn)
        button_row.addWidget(cancel_btn)
        layout.addLayout(button_row)

    def set_device_filter(self, device):
        if self.device_combo is not None:
            self.device_combo.setCurrentIndex(max(self.device_combo.findData(device), 0))

    def _apply_device_filter(self, _index=None):
        device = self.device_combo.currentData() if self.device_combo is not None else None
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            item.setHidden(device is not None and item.data(Qt.UserRole).get("device", "") != device)

    def _accept_item(self, item):
        self._chosen = item.data(Qt.UserRole)
        self.accept()

    def _accept_selected(self):
        item = self.list_widget.currentItem()
        if item is None:
            return
        self._chosen = item.data(Qt.UserRole)
        self.accept()

    def _choose_add_tag(self):
        self._want_add_tag = True
        self.accept()

    def chosen_tag(self):
        return self._chosen

    def wants_add_tag(self):
        return self._want_add_tag


class TagPickerCell(QWidget):
    def __init__(self, tags, initial_tag_name=None, main_window=None, parent=None, initial_device=None):
        super().__init__(parent)
        self._tags = tags
        self._main_window = main_window
        self._multi = _multi_device(tags)
        # Pens saved before devices existed have no device: first tag with that name.
        self._tag = next((t for t in tags if t["name"] == initial_tag_name
                          and (not initial_device or t.get("device", "") == initial_device)), None)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(4)

        self.label = QLabel()
        layout.addWidget(self.label, 1)

        self.picker_btn = QPushButton("⋮")
        self.picker_btn.setFixedWidth(28)
        self.picker_btn.clicked.connect(self._open_picker)
        layout.addWidget(self.picker_btn)

        self._refresh_label()

    def _refresh_label(self):
        if self._tag:
            self.label.setText(tag_title(self._tag, self._multi))
            self.label.setStyleSheet("")
        else:
            self.label.setText("Add Tag")
            self.label.setStyleSheet("color: #888888;")

    def _open_picker(self):
        dialog = TagPickerDialog(self._tags, self.window())
        if self._tag:
            dialog.set_device_filter(self._tag.get("device", ""))
        if dialog.exec() != QDialog.Accepted:
            return
        if dialog.wants_add_tag():
            _switch_to_tags_tab(self._main_window)
            enclosing = self.window()
            if isinstance(enclosing, QDialog):
                enclosing.reject()
            return
        self._tag = dialog.chosen_tag()
        self._refresh_label()

    def current_tag(self):
        return self._tag


class AddPenDialog(QDialog):
    """SCADA-style pen configuration grid: fixed 20 rows, each an on/off toggle, a tag
    picker, and a color."""

    def __init__(self, pens, tags, main_window=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Trend Pens")
        self.resize(560, 560)
        self._rows = []

        layout = QVBoxLayout(self)

        table = QTableWidget(MAX_PENS, 6)
        table.setHorizontalHeaderLabels(["On", "Tag", "Label", "Index", "Scale", "Color"])
        table.verticalHeader().setVisible(False)
        table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)

        for row in range(MAX_PENS):
            pen = pens[row]

            enabled_box = QCheckBox()
            enabled_box.setChecked(pen.enabled)
            enabled_cell = QWidget()
            enabled_cell_layout = QHBoxLayout(enabled_cell)
            enabled_cell_layout.addWidget(enabled_box)
            enabled_cell_layout.setAlignment(Qt.AlignCenter)
            enabled_cell_layout.setContentsMargins(0, 0, 0, 0)
            table.setCellWidget(row, 0, enabled_cell)

            name_cell = TagPickerCell(tags, pen.name or None, main_window, initial_device=pen.device)
            table.setCellWidget(row, 1, name_cell)

            label_edit = QLineEdit(pen.label)
            label_edit.setPlaceholderText("optional, defaults to tag name")
            label_edit.setToolTip("Custom chart/legend label, independent of the bound tag's own name.")
            table.setCellWidget(row, 2, label_edit)

            index_spin = QSpinBox()
            index_spin.setRange(0, 124)
            index_spin.setValue(pen.index)
            index_spin.setToolTip(
                "Which decoded element to plot out of a multi-register tag (0 = first). Out-of-range "
                "for the bound tag's actual register count falls back to the last valid element."
            )
            install_wheel_guard(index_spin)
            table.setCellWidget(row, 3, index_spin)

            scale_combo = QComboBox()
            scale_combo.addItems(["Auto", "Raw", "Scaled"])
            scale_combo.setCurrentText(pen.scale_mode)
            scale_combo.setToolTip(
                "Auto: scaled if the bound tag has Tags-tab scaling enabled (index 0 only), else raw.\n"
                "Raw: always plot the raw decoded value.\n"
                "Scaled: always use the tag's scaling (only meaningful at index 0); if unavailable, "
                "nothing is plotted for that tick rather than silently showing a raw number instead."
            )
            install_wheel_guard(scale_combo)
            table.setCellWidget(row, 4, scale_combo)
            apply_dropdown_delegate(scale_combo, getattr(main_window, "_theme_mode", "light"))

            color_btn = ColorButton(pen.color)
            table.setCellWidget(row, 5, color_btn)

            self._rows.append({
                "enabled": enabled_box,
                "name": name_cell,
                "label": label_edit,
                "index": index_spin,
                "scale": scale_combo,
                "color": color_btn,
            })

        layout.addWidget(table)

        button_row = QHBoxLayout()
        button_row.addStretch()
        ok_btn = QPushButton("OK")
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(ok_btn)
        button_row.addWidget(cancel_btn)
        layout.addLayout(button_row)

    def apply_to(self, pens):
        for row, widgets in enumerate(self._rows):
            pen = pens[row]
            pen.enabled = widgets["enabled"].isChecked()
            tag = widgets["name"].current_tag()
            if tag:
                pen.name = tag["name"]
                pen.device = tag.get("device", "")
                pen.calc = tag.get("mode") == "Calc"
                pen.type = tag["type"]
                pen.address = tag["address"]
                pen.count = tag["count"]
                pen.format = tag["format"]
            else:
                pen.name = ""
                pen.device = ""
            pen.label = widgets["label"].text().strip()
            pen.index = widgets["index"].value()
            pen.scale_mode = widgets["scale"].currentText()
            pen.color = widgets["color"].color


class GraphPropertiesDialog(QDialog):
    """Axis, color, and grid configuration for the trend chart."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Graph Properties")
        s = settings

        layout = QVBoxLayout(self)

        colors_group = QGroupBox("Colors")
        colors_layout = QVBoxLayout(colors_group)

        bg_row = QHBoxLayout()
        bg_row.addWidget(QLabel("Background Color:"))
        self.bg_btn = ColorButton(s["background_color"])
        bg_row.addWidget(self.bg_btn)
        bg_row.addStretch()
        colors_layout.addLayout(bg_row)

        axis_row = QHBoxLayout()
        axis_row.addWidget(QLabel("Axis Line Color:"))
        self.axis_btn = ColorButton(s["axis_color"])
        axis_row.addWidget(self.axis_btn)
        axis_row.addStretch()
        colors_layout.addLayout(axis_row)

        grid_row = QHBoxLayout()
        self.grid_checkbox = QCheckBox("Show Grid Lines")
        self.grid_checkbox.setChecked(s["grid_visible"])
        grid_row.addWidget(self.grid_checkbox)
        grid_row.addWidget(QLabel("Grid Color:"))
        self.grid_btn = ColorButton(s["grid_color"])
        grid_row.addWidget(self.grid_btn)
        grid_row.addStretch()
        colors_layout.addLayout(grid_row)

        layout.addWidget(colors_group)

        x_axis_group = QGroupBox("X Axis")
        x_axis_layout = QHBoxLayout(x_axis_group)
        x_axis_layout.addWidget(QLabel("Title:"))
        self.x_title_edit = QLineEdit(s["x_title"])
        x_axis_layout.addWidget(self.x_title_edit)
        layout.addWidget(x_axis_group)

        axis_group = QGroupBox("Y Axis")
        axis_layout = QVBoxLayout(axis_group)

        title_row = QHBoxLayout()
        title_row.addWidget(QLabel("Title:"))
        self.title_edit = QLineEdit(s["y_title"])
        title_row.addWidget(self.title_edit)
        axis_layout.addLayout(title_row)

        self.auto_checkbox = QCheckBox("Auto Range")
        self.auto_checkbox.setChecked(s["y_auto"])
        self.auto_checkbox.toggled.connect(self._on_auto_toggled)
        axis_layout.addWidget(self.auto_checkbox)

        range_row = QHBoxLayout()
        range_row.addWidget(QLabel("Min:"))
        self.min_spin = QDoubleSpinBox()
        self.min_spin.setRange(-1e9, 1e9)
        self.min_spin.setValue(s["y_min"])
        range_row.addWidget(self.min_spin)
        range_row.addWidget(QLabel("Max:"))
        self.max_spin = QDoubleSpinBox()
        self.max_spin.setRange(-1e9, 1e9)
        self.max_spin.setValue(s["y_max"])
        range_row.addWidget(self.max_spin)
        axis_layout.addLayout(range_row)

        layout.addWidget(axis_group)

        self._on_auto_toggled(self.auto_checkbox.isChecked())

        button_row = QHBoxLayout()
        button_row.addStretch()
        ok_btn = QPushButton("OK")
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(ok_btn)
        button_row.addWidget(cancel_btn)
        layout.addLayout(button_row)

    def _on_auto_toggled(self, checked):
        self.min_spin.setEnabled(not checked)
        self.max_spin.setEnabled(not checked)

    def values(self):
        return {
            "background_color": self.bg_btn.color,
            "axis_color": self.axis_btn.color,
            "grid_visible": self.grid_checkbox.isChecked(),
            "grid_color": self.grid_btn.color,
            "x_title": self.x_title_edit.text().strip() or "Time",
            "y_auto": self.auto_checkbox.isChecked(),
            "y_min": self.min_spin.value(),
            "y_max": self.max_spin.value(),
            "y_title": self.title_edit.text().strip() or "Value",
        }


class DetachedPlaceholder(QWidget):
    """Sits in the Trend tab's place while the real widget is floating in its own window --
    a plain red X, so it's obvious at a glance the tab isn't just empty/broken."""

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#CC3333"), 3))
        w, h = self.width(), self.height()
        painter.drawLine(0, 0, w, h)
        painter.drawLine(w, 0, 0, h)
        painter.end()


class TrendWidget(QWidget):
    """SCADA-style trend tab: up to 20 live-polled pens plotted over time, live or historical."""

    # Emitted once per poll tick that actually produced at least one point, right after
    # the live series get their own points appended -- (epoch_ms, {pen.slot: value, ...})
    # for every active pen this tick. Purely additive/observational: nothing in this class
    # reads it back. Recording capture and the Record/Replay window's live preview
    # (gui/widgets/trend_recording.py) are the only subscribers.
    # `object` (not `dict`) -- PySide6 signals need a registered Qt/C++ meta-type per
    # argument, and a plain Python dict isn't one; `object` is the standard catch-all for
    # passing arbitrary Python values through a signal.
    # `object` for the timestamp, not `int` -- PySide6's `int` in a Signal maps to a
    # 32-bit C `int`, which any real millisecond-epoch timestamp (13 digits) always
    # overflows (confirmed: raises OverflowError on every single emit, independent
    # of whether anything is even connected). Every real poll tick hit this at the
    # very last line, after the chart/axis/scrollbar/stats already updated
    # correctly -- so the bug was completely invisible in a --windowed build with
    # no console to show the traceback, only surfacing as a background exception.
    sample_tick = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_window = parent
        # Pages: each has its own chart + pens; every page is polled while Trend runs.
        # self.pens/chart/axis_x/axis_y/chart_view/_cursor_line are the *shown* page's
        # (properties below), so the view code works on whichever page is open.
        self.pages = []
        self._page = None
        self._page_numbers = 0
        self.window_seconds = TIME_WINDOWS[0][1]
        self.running = False
        # Explicit state instead of recomputing "am I at the live edge" from the axis
        # position on every poll tick (the old approach) -- makes the Auto Scroll
        # checkbox an authoritative control instead of a passive readout that could
        # drift out of sync with it (e.g. a connection hiccup briefly missing the
        # distance tolerance would silently drop live-following with no visible sign).
        self._auto_scroll_enabled = True
        self._updating_auto_scroll_checkbox = False
        c = parent._colors() if parent is not None and hasattr(parent, "_colors") else {}
        is_dark = bool(parent) and getattr(parent, "_theme_mode", "light") == "dark"
        self.graph_settings = {
            "background_color": QColor(c.get("surface", "#FFFFFF")),
            "axis_color": QColor(c.get("text_secondary", "#333333")),
            "grid_visible": True,
            # High-contrast against the plot background specifically -- the generic border
            # token is too subtle here (thin grid lines need more contrast than a panel border).
            "grid_color": QColor("#FFFFFF" if is_dark else "#000000"),
            "x_title": "Time",
            "y_auto": True,
            "y_min": 0.0,
            "y_max": 100.0,
            "y_title": "Value",
        }

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self._poll_pens)

        self._log_file = None
        self._log_writer = None

        self._detach_window = None
        self._detach_placeholder = None
        self._detach_tab_index = None

        self._recording_window = None

        self._setup_ui()
        self._apply_graph_settings()

    # --- Pages ---

    pens = property(lambda self: self._page.pens)
    chart = property(lambda self: self._page.chart)
    axis_x = property(lambda self: self._page.axis_x)
    axis_y = property(lambda self: self._page.axis_y)
    chart_view = property(lambda self: self._page.chart_view)
    _cursor_line = property(lambda self: self._page.cursor_line)

    def _all_pens(self):
        return [pen for page in self.pages for pen in page.pens]

    def _build_page_chart(self, page):
        chart = QChart()
        chart.legend().setVisible(True)
        chart.legend().setAlignment(Qt.AlignBottom)
        chart.setMargins(QMargins(4, 4, 8, 0))
        chart.layout().setContentsMargins(0, 0, 0, 0)
        chart.setBackgroundRoundness(0)
        axis_x = QDateTimeAxis()
        axis_x.setFormat("HH:mm:ss")
        axis_x.setTitleText(self.graph_settings["x_title"])
        chart.addAxis(axis_x, Qt.AlignBottom)
        axis_y = QValueAxis()
        axis_y.setTitleText(self.graph_settings["y_title"])
        chart.addAxis(axis_y, Qt.AlignLeft)
        if self._page is not None:  # a new page opens on the current view range
            axis_x.setRange(self.axis_x.min(), self.axis_x.max())
        else:
            now = QDateTime.currentDateTime()
            axis_x.setRange(now.addSecs(-self.window_seconds), now)
        axis_y.setRange(self.graph_settings["y_min"], self.graph_settings["y_max"])

        view = QChartView(chart)
        view.setRenderHint(QPainter.Antialiasing)
        view.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        cursor_line = QGraphicsLineItem()
        cursor_line.setPen(QPen(QColor("#888888"), 1, Qt.DashLine))
        cursor_line.setZValue(100)
        chart.scene().addItem(cursor_line)
        cursor_line.setVisible(False)
        view.setMouseTracking(True)
        view.viewport().installEventFilter(self)
        page.chart, page.axis_x, page.axis_y, page.chart_view, page.cursor_line = chart, axis_x, axis_y, view, cursor_line

    def _add_page(self, name=None, show=True):
        if len(self.pages) >= MAX_PAGES:
            QMessageBox.information(self, "Trend Pages", f"A trend can have up to {MAX_PAGES} pages.")
            return None
        number = self._page_numbers
        self._page_numbers += 1
        existing = {p.name for p in self.pages}
        if not name:
            n = len(self.pages) + 1
            while f"Page {n}" in existing:
                n += 1
            name = f"Page {n}"
        page = TrendPage(name, number)
        self._build_page_chart(page)
        self.pages.append(page)
        self.page_stack.addWidget(page.chart_view)
        if self._page is not None:
            self._apply_graph_settings_to(page)
        self._rebuild_page_tabs(show_index=len(self.pages) - 1 if show else None)
        if show or self._page is None:
            self._show_page(page)
        return page

    def _rebuild_page_tabs(self, show_index=None):
        tabs = self.page_tabs
        tabs.blockSignals(True)
        while tabs.count():
            tabs.removeTab(0)
        for page in self.pages:
            tabs.addTab(page.name)
        tabs.addTab("+")
        tabs.setTabToolTip(tabs.count() - 1, "Add a page")
        current = show_index if show_index is not None else (self.pages.index(self._page) if self._page in self.pages else 0)
        tabs.setCurrentIndex(current)
        tabs.blockSignals(False)

    def _show_page(self, page):
        previous = self._page
        if previous is page:
            return
        if previous is not None:
            previous.cursor_line.setVisible(False)
            # Keep one shared view range across pages.
            page.axis_x.setRange(previous.axis_x.min(), previous.axis_x.max())
        self._page = page
        self._hover_x_ms = None
        self.page_stack.setCurrentWidget(page.chart_view)
        self._update_y_range()
        self._update_scrollbar()
        self._update_stats_table()
        self._update_legend_labels()

    def _on_page_tab_changed(self, index):
        if index == len(self.pages):  # the "+" tab
            if self._add_page() is None:
                self._rebuild_page_tabs()
            return
        if 0 <= index < len(self.pages):
            self._show_page(self.pages[index])

    def _show_page_tab_menu(self, pos):
        index = self.page_tabs.tabAt(pos)
        if not 0 <= index < len(self.pages):
            return
        page = self.pages[index]
        menu = QMenu(self)
        rename_action = menu.addAction("Rename Page...")
        delete_action = menu.addAction("Delete Page")
        delete_action.setEnabled(len(self.pages) > 1)
        chosen = menu.exec(self.page_tabs.mapToGlobal(pos))
        if chosen == rename_action:
            self._rename_page(page)
        elif chosen == delete_action:
            self._delete_page(page)

    def _rename_page(self, page):
        name, ok = QInputDialog.getText(self, "Rename Page", "Page name:", text=page.name)
        name = name.strip()
        if ok and name:
            page.name = name
            self._rebuild_page_tabs()

    def _delete_page(self, page, confirm=True):
        if len(self.pages) <= 1:
            return
        if confirm and any(p.is_active() for p in page.pens):
            reply = QMessageBox.question(self, "Delete Page",
                                         f"Delete '{page.name}' and its pens?", QMessageBox.Yes | QMessageBox.No,
                                         QMessageBox.No)
            if reply != QMessageBox.Yes:
                return
        index = self.pages.index(page)
        if page is self._page:
            self._show_page(self.pages[index - 1] if index > 0 else self.pages[1])
        self.pages.remove(page)
        self.page_stack.removeWidget(page.chart_view)
        page.chart_view.deleteLater()
        self._rebuild_page_tabs()

    PEN_FIELDS = ("enabled", "name", "device", "label", "type", "address", "count", "format", "index", "scale_mode", "calc")

    def to_data(self):
        """Pages and their configured pens (not the plotted points), for Save Session and
        the auto-saved workspace."""
        pages = []
        for page in self.pages:
            pens = []
            for i, pen in enumerate(page.pens):
                if not pen.name:
                    continue
                entry = {field: getattr(pen, field) for field in self.PEN_FIELDS}
                entry.update(slot=i, color=pen.color.name())
                pens.append(entry)
            pages.append({"name": page.name, "pens": pens})
        return {"pages": pages, "interval_ms": self.interval_input.value()}

    def apply_data(self, data):
        """Rebuild pages and pens from to_data() output (stops a running trend first)."""
        if not isinstance(data, dict) or not data.get("pages"):
            return
        if self.running:
            self._stop_trend()
        while len(self.pages) > 1:
            self._delete_page(self.pages[-1], confirm=False)
        first = self.pages[0]
        for pen in first.pens:
            pen.enabled, pen.name, pen.device = False, "", ""
        self._page = first
        self._sync_series()
        for k, page_data in enumerate(data["pages"][:MAX_PAGES]):
            page = first if k == 0 else self._add_page(page_data.get("name"), show=False)
            if page is None:
                break
            page.name = str(page_data.get("name") or page.name)
            for entry in page_data.get("pens") or []:
                slot = int(entry.get("slot", -1))
                if not 0 <= slot < MAX_PENS:
                    continue
                pen = page.pens[slot]
                for field in self.PEN_FIELDS:
                    if field in entry:
                        setattr(pen, field, entry[field])
                if entry.get("color"):
                    pen.color = QColor(entry["color"])
            self._page = page
            self._sync_series()
        interval = data.get("interval_ms")
        if isinstance(interval, int):
            self.interval_input.setValue(interval)
        self._page = None
        self._show_page(first)
        self._rebuild_page_tabs(show_index=0)

    def _button_style(self):
        if self.parent_window is not None and hasattr(self.parent_window, "_get_button_style"):
            return self.parent_window._get_button_style()
        return ""

    def _input_style(self):
        if self.parent_window is not None and hasattr(self.parent_window, "_get_input_style"):
            return self.parent_window._get_input_style()
        return ""

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)

        control_group = QGroupBox("Trend Controls")
        toolbar = QHBoxLayout(control_group)

        self.add_pen_btn = QPushButton("Add Pen")
        self.add_pen_btn.setStyleSheet(self._button_style())
        self.add_pen_btn.clicked.connect(self._open_add_pen_dialog)
        toolbar.addWidget(self.add_pen_btn)

        self.properties_btn = QPushButton("Graph Properties")
        self.properties_btn.setStyleSheet(self._button_style())
        self.properties_btn.clicked.connect(self._open_properties_dialog)
        toolbar.addWidget(self.properties_btn)

        toolbar.addSpacing(15)
        toolbar.addWidget(QLabel("Interval (ms):"))
        self.interval_input = QSpinBox()
        self.interval_input.setRange(200, 60000)
        self.interval_input.setValue(1000)
        self.interval_input.setStyleSheet(self._input_style())
        self.interval_input.valueChanged.connect(self._on_interval_changed)
        toolbar.addWidget(self.interval_input)

        self.start_btn = QPushButton("Start Trend")
        self.start_btn.setStyleSheet(self._button_style())
        self.start_btn.clicked.connect(self._start_trend)
        toolbar.addWidget(self.start_btn)

        self.stop_btn = QPushButton("Stop Trend")
        self.stop_btn.setStyleSheet(self._button_style())
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self._stop_trend)
        toolbar.addWidget(self.stop_btn)

        self.detach_btn = QPushButton("Detach")
        self.detach_btn.setStyleSheet(self._button_style())
        self.detach_btn.clicked.connect(self._detach)
        toolbar.addWidget(self.detach_btn)

        self.record_replay_btn = QPushButton("Record / Replay")
        self.record_replay_btn.setStyleSheet(self._button_style())
        self.record_replay_btn.clicked.connect(self._open_recording_window)
        toolbar.addWidget(self.record_replay_btn)

        toolbar.addStretch()

        self.log_btn = QPushButton("Log to CSV")
        self.log_btn.setStyleSheet(self._button_style())
        self.log_btn.clicked.connect(self._toggle_logging)
        toolbar.addWidget(self.log_btn)

        self.print_btn = QPushButton("Print")
        self.print_btn.setStyleSheet(self._button_style())
        self.print_btn.clicked.connect(self._print_graph)
        toolbar.addWidget(self.print_btn)

        layout.addWidget(control_group)

        # Pages: a tab per page ("+" adds one; right-click to rename/delete), each
        # showing its own chart in the stack below.
        self.page_tabs = QTabBar()
        self.page_tabs.setExpanding(False)
        self.page_tabs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.page_tabs.customContextMenuRequested.connect(self._show_page_tab_menu)
        self.page_tabs.tabBarDoubleClicked.connect(
            lambda i: self._rename_page(self.pages[i]) if 0 <= i < len(self.pages) else None)
        self.page_tabs.currentChanged.connect(self._on_page_tab_changed)
        self.page_stack = QStackedWidget()
        self._hover_x_ms = None
        now = QDateTime.currentDateTime()

        self.history_scrollbar = QScrollBar(Qt.Horizontal)
        self.history_scrollbar.setEnabled(False)
        self._updating_scrollbar = False
        self.history_scrollbar.valueChanged.connect(self._on_scrollbar_moved)

        # One row, above the graph, so the graph gets every pixel that's left.
        view_range_group = QGroupBox("View Range")
        bottom = QHBoxLayout(view_range_group)
        bottom.addWidget(QLabel("Time Window:"))
        self.window_combo = QComboBox()
        for label, seconds in TIME_WINDOWS:
            self.window_combo.addItem(label, seconds)
        self.window_combo.setCurrentIndex(0)
        self.window_combo.setStyleSheet(self._input_style())
        apply_dropdown_delegate(self.window_combo, getattr(self.parent_window, "_theme_mode", "light"))
        self.window_combo.currentIndexChanged.connect(self._on_window_changed)
        bottom.addWidget(self.window_combo)
        bottom.addSpacing(12)
        history_row = bottom

        history_row.addWidget(QLabel("From:"))
        self.from_datetime_edit = QDateTimeEdit(now.addSecs(-self.window_seconds))
        self.from_datetime_edit.setCalendarPopup(True)
        self.from_datetime_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.from_datetime_edit.setStyleSheet(self._input_style())
        history_row.addWidget(self.from_datetime_edit)

        history_row.addWidget(QLabel("To:"))
        self.to_datetime_edit = QDateTimeEdit(now)
        self.to_datetime_edit.setCalendarPopup(True)
        self.to_datetime_edit.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.to_datetime_edit.setStyleSheet(self._input_style())
        history_row.addWidget(self.to_datetime_edit)

        self.go_to_range_btn = QPushButton("Go")
        self.go_to_range_btn.setStyleSheet(self._button_style())
        self.go_to_range_btn.clicked.connect(self._go_to_range)
        history_row.addWidget(self.go_to_range_btn)

        bottom.addStretch()

        self.auto_scroll_checkbox = QCheckBox("Auto Scroll")
        self.auto_scroll_checkbox.setChecked(self._auto_scroll_enabled)
        self.auto_scroll_checkbox.toggled.connect(self._on_auto_scroll_toggled)
        bottom.addWidget(self.auto_scroll_checkbox)

        self.zoom_in_btn = QPushButton("Zoom In")
        self.zoom_in_btn.setStyleSheet(self._button_style())
        self.zoom_in_btn.clicked.connect(lambda: self._zoom(0.5))
        bottom.addWidget(self.zoom_in_btn)

        self.zoom_out_btn = QPushButton("Zoom Out")
        self.zoom_out_btn.setStyleSheet(self._button_style())
        self.zoom_out_btn.clicked.connect(lambda: self._zoom(2.0))
        bottom.addWidget(self.zoom_out_btn)

        # Hides the Min/Max/Average table to give the graph the whole height.
        self.stats_toggle_btn = QPushButton("▼ Hide Stats")
        self.stats_toggle_btn.setStyleSheet(self._button_style())
        self.stats_toggle_btn.clicked.connect(self._toggle_stats_table)
        bottom.addWidget(self.stats_toggle_btn)
        layout.addWidget(view_range_group)
        layout.addWidget(self.page_tabs)

        self.stats_table = QTableWidget(0, 5)
        self.stats_table.setHorizontalHeaderLabels(["Pen", "Value", "Minimum", "Maximum", "Average"])
        self.stats_table.verticalHeader().setVisible(False)
        self.stats_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.stats_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.stats_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)

        # Graph takes every pixel left; the stats table is only ever as tall as its rows
        # (see _fit_stats_table), and Hide Stats gives the graph the whole height.
        layout.addWidget(self.page_stack, 1)
        layout.addWidget(self.history_scrollbar)
        layout.addWidget(self.stats_table)
        self._fit_stats_table()

        self._add_page()

    def _toggle_stats_table(self):
        visible = self.stats_table.isHidden()
        self.stats_table.setVisible(visible)
        self.stats_toggle_btn.setText("▼ Hide Stats" if visible else "▶ Show Stats")

    def _fit_stats_table(self):
        """Cap the stats table at the height of its header + rows (at least one row,
        at most 6) so an almost-empty table doesn't take space from the graph."""
        table = self.stats_table
        row_h = table.verticalHeader().defaultSectionSize()
        rows = min(max(table.rowCount(), 1), 6)
        height = table.horizontalHeader().sizeHint().height() + rows * row_h + 2 * table.frameWidth() + 2
        table.setMinimumHeight(table.horizontalHeader().sizeHint().height() + row_h + 2 * table.frameWidth())
        table.setMaximumHeight(height)

    # --- Detach / re-dock ---

    def _detach(self):
        if self._detach_window is not None:
            return
        tab_widget = getattr(self.parent_window, "tab_widget", None)
        if tab_widget is None:
            return
        index = tab_widget.indexOf(self)
        if index < 0:
            return
        self._detach_tab_index = index

        self._detach_placeholder = DetachedPlaceholder()
        tab_widget.removeTab(index)
        tab_widget.insertTab(index, self._detach_placeholder, "Trend")

        window = QWidget()
        window.setWindowTitle("Trend - ModbusLens")
        window.setWindowFlag(Qt.Window, True)
        window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        window.resize(1000, 700)
        window.closeEvent = self._on_detach_window_close

        window_layout = QVBoxLayout(window)
        window_layout.setContentsMargins(0, 0, 0, 0)
        window_layout.addWidget(self)

        fixed_row = QHBoxLayout()
        fixed_row.addStretch()
        fixed_btn = QPushButton("Fixed")
        fixed_btn.setStyleSheet(self._button_style())
        fixed_btn.clicked.connect(self._redock)
        fixed_row.addWidget(fixed_btn)
        window_layout.addLayout(fixed_row)

        self._detach_window = window
        self.detach_btn.setEnabled(False)
        # QTabWidget.removeTab() hides whatever widget was in that tab -- reparenting it
        # into the new window doesn't undo that, so without this it floats invisibly.
        self.show()
        window.show()

    def _on_detach_window_close(self, event):
        self._redock(from_close_event=True)
        event.accept()

    def _redock(self, from_close_event=False):
        window = self._detach_window
        if window is None:
            return
        self._detach_window = None  # guard against the closeEvent this triggers below

        window.layout().removeWidget(self)

        tab_widget = getattr(self.parent_window, "tab_widget", None)
        if tab_widget is not None and self._detach_tab_index is not None:
            tab_widget.removeTab(self._detach_tab_index)
            tab_widget.insertTab(self._detach_tab_index, self, "Trend")
            tab_widget.setCurrentIndex(self._detach_tab_index)
            self.show()

        placeholder = self._detach_placeholder
        self._detach_placeholder = None
        if placeholder is not None and placeholder is not self:
            # removeTab dropped the widget from the tab bar without deleting it;
            # without this one orphaned QWidget leaks per detach/undock cycle.
            placeholder.deleteLater()
        self.detach_btn.setEnabled(True)
        if self.stats_table.isHidden():
            self._toggle_stats_table()  # always land back on the docked tab fully expanded

        if not from_close_event:
            window.close()
        window.deleteLater()

    # --- Record / Replay ---

    def _open_recording_window(self):
        """Lazily create the Record/Replay window once, then just re-show/raise it on
        every click -- same reuse pattern as NetworkDiagnosticsDialog, so repeated
        clicks never spawn duplicate windows (and an in-progress recording keeps
        running in the background if the window was merely hidden, not closed)."""
        if self._recording_window is None:
            self._recording_window = TrendRecordingWindow(self)
        self._recording_window.show()
        self._recording_window.raise_()
        self._recording_window.activateWindow()

    # --- Pen configuration ---

    def _open_add_pen_dialog(self):
        dialog = AddPenDialog(self.pens, self._get_eligible_tags(), self.parent_window, self)
        if dialog.exec() == QDialog.Accepted:
            dialog.apply_to(self.pens)
            self._sync_series()

    def _get_eligible_tags(self):
        getter = getattr(self.parent_window, "_get_monitoring_tags", None)
        if getter is None:
            return []
        return [tag for tag in getter() if tag["type"] in TAG_TYPES and tag["format"] in VALUE_FORMATS]

    def _sync_series(self):
        """Add/remove/restyle chart series so they match the current pen configuration."""
        show_device = len(getattr(self.parent_window, "tag_devices", [])) > 1
        for pen in self.pens:
            pen.show_device = show_device
            if pen.is_active():
                if pen.series is None:
                    series = QLineSeries()
                    series.setName(pen.display_name())
                    series.setPen(QPen(pen.color, 2))
                    self.chart.addSeries(series)
                    series.attachAxis(self.axis_x)
                    series.attachAxis(self.axis_y)
                    pen.series = series
                else:
                    pen.series.setName(pen.display_name())
                    pen.series.setPen(QPen(pen.color, 2))
            elif pen.series is not None:
                self.chart.removeSeries(pen.series)
                pen.series = None
        self._update_stats_table()

    def _has_active_pens(self):
        return any(pen.is_active() for pen in self._all_pens())

    # --- Graph properties ---

    def _open_properties_dialog(self):
        dialog = GraphPropertiesDialog(self.graph_settings, self)
        if dialog.exec() == QDialog.Accepted:
            self.graph_settings.update(dialog.values())
            self._apply_graph_settings()

    def _apply_graph_settings(self):
        for page in self.pages:
            self._apply_graph_settings_to(page)

    def _apply_graph_settings_to(self, page):
        shown = self._page
        self._page = page
        try:
            self._apply_graph_settings_page()
        finally:
            self._page = shown

    def _apply_graph_settings_page(self):
        s = self.graph_settings
        # QChart.setBackgroundBrush() alone only paints the chart's outer margin -- the plot
        # area itself (where the grid and series actually sit) is a separate layer that stays
        # on the QChartView's own white palette background unless explicitly given a brush too.
        self.chart.setBackgroundBrush(s["background_color"])
        self.chart.setPlotAreaBackgroundBrush(s["background_color"])
        self.chart.setPlotAreaBackgroundVisible(True)
        self.chart_view.setBackgroundBrush(s["background_color"])
        axis_pen = QPen(s["axis_color"])
        self.axis_x.setLinePen(axis_pen)
        self.axis_y.setLinePen(axis_pen)
        self.axis_x.setLabelsColor(s["grid_color"])
        self.axis_y.setLabelsColor(s["grid_color"])
        self.axis_x.setGridLineVisible(s["grid_visible"])
        self.axis_y.setGridLineVisible(s["grid_visible"])
        grid_pen = QPen(s["grid_color"])
        self.axis_x.setGridLinePen(grid_pen)
        self.axis_y.setGridLinePen(grid_pen)
        self.axis_x.setTitleText(s["x_title"])
        self.axis_y.setTitleText(s["y_title"])
        self.axis_x.setTitleBrush(s["grid_color"])
        self.axis_y.setTitleBrush(s["grid_color"])
        if not s["y_auto"]:
            self.axis_y.setRange(s["y_min"], s["y_max"])

    # --- Time window / zoom ---

    def _on_window_changed(self, _index):
        self.window_seconds = self.window_combo.currentData()
        self._apply_time_window(anchor_now=False)

    def _apply_time_window(self, anchor_now):
        """anchor_now=True snaps the view to end exactly at "now" and marks Auto
        Scroll on, so _poll_pens keeps advancing it every tick -- used by Start
        Trend and by checking the Auto Scroll box back on. anchor_now=False
        re-centers the window around wherever it currently is (Zoom In/Out, the
        Time Window dropdown) without moving to "now" -- manual navigation, so
        Auto Scroll goes off, same as dragging the history scrollbar away from
        its live end."""
        if anchor_now:
            now = QDateTime.currentDateTime()
            self.axis_x.setRange(now.addSecs(-self.window_seconds), now)
            self._set_auto_scroll(True)
        else:
            current_min = self.axis_x.min()
            current_max = self.axis_x.max()
            center = current_min.addMSecs(current_min.msecsTo(current_max) // 2)
            half = self.window_seconds * 1000 // 2
            self.axis_x.setRange(center.addMSecs(-half), center.addMSecs(half))
            self._set_auto_scroll(False)
        self._update_scrollbar()
        self._update_stats_table()

    def _zoom(self, factor):
        new_span = max(MIN_WINDOW_SECONDS, min(MAX_WINDOW_SECONDS, self.window_seconds * factor))
        self.window_seconds = int(new_span)
        self._apply_time_window(anchor_now=False)

    def _go_to_range(self):
        """Jump the view directly to a typed From/To range -- always manual
        navigation, so Auto Scroll goes off same as any other way of looking
        away from the live edge."""
        from_dt = self.from_datetime_edit.dateTime()
        to_dt = self.to_datetime_edit.dateTime()
        if from_dt >= to_dt:
            QMessageBox.warning(self, "Invalid Range", "'From' must be earlier than 'To'.")
            return

        # Clamp to the same MAX the _zoom path enforces -- an arbitrary typed
        # From/To range must not set a window wider than the scrollbar math and
        # _apply_time_window are tuned for.
        self.window_seconds = int(max(MIN_WINDOW_SECONDS, min(MAX_WINDOW_SECONDS, from_dt.secsTo(to_dt))))
        self.axis_x.setRange(from_dt, to_dt)
        self._set_auto_scroll(False)
        self._update_scrollbar()
        self._update_stats_table()

    # --- Auto Scroll ---

    def _set_auto_scroll(self, enabled):
        """Single point of truth for both the internal flag _poll_pens reads and
        the checkbox reflecting it -- guarded so programmatic updates here don't
        re-trigger _on_auto_scroll_toggled as if the user had clicked it."""
        self._auto_scroll_enabled = enabled
        self._updating_auto_scroll_checkbox = True
        try:
            self.auto_scroll_checkbox.setChecked(enabled)
        finally:
            self._updating_auto_scroll_checkbox = False

    def _on_auto_scroll_toggled(self, checked):
        if self._updating_auto_scroll_checkbox:
            return
        if checked:
            # Re-enabling from unchecked jumps straight back to the live edge and
            # resumes following, same as if the user had scrolled all the way
            # back themselves -- not just a passive flag flip.
            self._apply_time_window(anchor_now=True)
        else:
            self._auto_scroll_enabled = False

    # --- Start / stop ---

    def _start_trend(self):
        if not self._has_active_pens():
            QMessageBox.warning(self, "No Pens Configured", "Add at least one pen before starting the trend.")
            return
        if not self._check_connection():
            return

        self.running = True
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.add_pen_btn.setEnabled(False)
        self._apply_time_window(anchor_now=True)
        self.poll_timer.start(self.interval_input.value())

    def _stop_trend(self):
        self.running = False
        self.poll_timer.stop()
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.add_pen_btn.setEnabled(True)

    def _check_connection(self):
        if self._any_connected():
            return True
        QMessageBox.warning(self, "Not Connected", "Connect a device first (Overview tab, or Connect All).")
        return False

    def _on_interval_changed(self, value):
        if self.running:
            self.poll_timer.start(value)

    # --- Polling ---

    def _any_connected(self):
        any_connected = getattr(self.parent_window, "_any_device_connected", None)
        if any_connected is not None:
            return any_connected()
        modbus = getattr(self.parent_window, "modbus", None)
        return bool(modbus and modbus.is_connected())

    def _pen_client(self, pen, default):
        """(modbus, unit, link) a pen reads through: its own device's link + Unit ID, or the
        active device for a pen without one. modbus is None while that device is offline."""
        mw = self.parent_window
        if not pen.device or not hasattr(mw, "_device_client") or mw._device(pen.device) is None:
            return default, None, None
        client = mw._device_client(pen.device)
        if client is None:
            return None, None, None
        from device_links import DeviceView
        unit = mw._tag_device_unit(pen.device)
        return DeviceView(client, unit), unit, id(client)

    def _poll_pens(self):
        modbus = getattr(self.parent_window, "modbus", None)
        if not self._any_connected():
            self._stop_trend()
            QMessageBox.warning(self, "Trend Stopped", "Trend was stopped because no device is connected.")
            return

        now = QDateTime.currentDateTime()
        now_ms = now.toMSecsSinceEpoch()
        got_point = False
        log_timestamp = time.strftime("%Y-%m-%d %H:%M:%S")

        tick_values = {}
        for pen in self._all_pens():
            if not (pen.is_active() and pen.series is not None):
                continue
            if pen.calc:
                # A calculated tag's latest result (computed after each Tags poll cycle).
                manager = getattr(self.parent_window, "monitoring_manager", None)
                value = manager.calc_values.get((pen.device, pen.name)) if manager is not None else None
            else:
                pen_modbus, unit, link = self._pen_client(pen, modbus)
                if pen_modbus is None:
                    continue  # its device is offline
                value = self._read_pen_value(pen_modbus, pen, unit=unit, link=link)
            if value is None:
                continue
            pen.series.append(now_ms, value)
            self._trim_series(pen.series)
            got_point = True
            tick_values[pen.slot] = value
            self._log_pen_value(pen, log_timestamp, value)

        if got_point or self.running:
            self._update_y_range()
            if self._auto_scroll_enabled:
                self.axis_x.setRange(now.addSecs(-self.window_seconds), now)
            self._update_scrollbar()
            self._update_stats_table()
            if got_point:
                self.sample_tick.emit(now_ms, tick_values)

    def _read_pen_value(self, modbus, pen, unit=None, link=None):
        try:
            # pen.address is the same user-facing address a Tag shows (e.g. "1" with
            # 1-based addressing) -- it needs the same conversion Tags/Address Table
            # already apply before it's a real protocol offset, or this reads the wrong
            # register (off by one whenever 1-based addressing is on, which is the default).
            offset_converter = getattr(self.parent_window, "_tag_user_address_to_offset", None)
            address = offset_converter({"address": pen.address}) if offset_converter else pen.address

            # Tag Monitoring's poll worker may have already read this exact range within
            # the last moment (see SharedReadCache) -- reuse it instead of a second wire
            # round-trip for the same registers. Skips the interlock entirely on a hit,
            # same reasoning as the poll worker's own cache check: nothing touches the wire.
            block_end = address + pen.count - 1
            shared_cache = getattr(self.parent_window, "_shared_read_cache", None)
            data = shared_cache.get(pen.type, address, block_end, unit=unit, link=link) if shared_cache else None

            if data is None:
                # Join the same busy/overlap interlock Tags/Address Table reads and writes
                # use -- Tag Monitoring's poll worker runs its reads on a real background
                # thread now, so this GUI-thread poll and a worker-thread read of the same
                # register space can genuinely land on the wire at the same instant without
                # this. A busy tick is simply skipped, same as any other poll contention.
                request_range = {
                    "operation": "read", "space": pen.type,
                    "start": address, "end": block_end, "tag": f"Trend[{pen.name}]",
                }
                reserve_range = getattr(self.parent_window, "_reserve_range", None)
                release_range = getattr(self.parent_window, "_release_range", None)
                if reserve_range and not reserve_range(request_range):
                    return None

                try:
                    if pen.type == "Coil":
                        data = modbus.read_coils(address, pen.count)
                    elif pen.type == "Discrete Input":
                        data = modbus.read_discrete_inputs(address, pen.count)
                    elif pen.type == "Input Register":
                        data = modbus.read_input_registers(address, pen.count)
                    else:
                        data = modbus.read_registers(address, pen.count)
                finally:
                    if release_range:
                        release_range(request_range)

                if data is None:
                    return None
                if shared_cache:
                    shared_cache.put(pen.type, address, block_end, data, unit=unit, link=link)

            if pen.type in ("Coil", "Discrete Input"):
                first = data[0] if isinstance(data, list) else data
                return 1.0 if bool(first) else 0.0

            registers = data if isinstance(data, list) else [data]
            decoder = getattr(self.parent_window, "_decode_register_values", None)
            decoded = decoder(registers, pen.format) if decoder else registers
            if not isinstance(decoded, list):
                decoded = [decoded]
            # Out-of-range (e.g. the bound tag shrank since this pen was configured)
            # falls back to the last valid element rather than silently going blank.
            index = min(max(pen.index, 0), len(decoded) - 1) if decoded else 0

            # Tags-tab scaling is inherently single-value-per-tag (see
            # MonitoringManager._decode_numeric_value, which always uses element 0) --
            # so a "scaled" reading only ever means something at index 0. scale_mode is
            # this pen's explicit override of the old implicit "use scaling if the tag
            # happens to have it enabled" behavior, which Auto still reproduces exactly.
            if pen.scale_mode != "Raw" and index == 0:
                scaled = self._scaled_pen_value(pen, data)
                if scaled is not None:
                    return scaled
                if pen.scale_mode == "Scaled":
                    # Explicitly asked for scaled but none is configured/enabled right now --
                    # skip this tick (a gap in the line) rather than silently plotting a raw
                    # number under a "scaled" pen, which would look like a real reading in
                    # the wrong unit.
                    return None
            elif pen.scale_mode == "Scaled":
                return None  # Scaled only means anything at index 0 -- see above.

            value = decoded[index] if decoded else None
            return float(value) if value is not None else None
        except Exception:
            return None

    def _scaled_pen_value(self, pen, data):
        getter = getattr(self.parent_window, "_get_monitoring_tags", None)
        manager = getattr(self.parent_window, "monitoring_manager", None)
        if getter is None or manager is None:
            return None
        tag = next((t for t in getter() if t["name"] == pen.name
                    and (not pen.device or t.get("device", "") == pen.device)), None)
        if tag is None:
            return None
        config = manager.tag_scaling.get(tag["row"])
        if not config or not config.get("enabled"):
            return None
        result = manager.compute_engineering_value(tag, data)
        if not result:
            return None
        try:
            return float(result)
        except ValueError:
            return None

    @staticmethod
    def _trim_series(series):
        overflow = series.count() - MAX_POINTS_PER_PEN
        if overflow > 0:
            series.removePoints(0, overflow)

    def _update_y_range(self):
        if not self.graph_settings["y_auto"]:
            return

        values = [point.y() for pen in self.pens if pen.series is not None for point in pen.series.points()]
        if not values:
            return

        lo, hi = min(values), max(values)
        if lo == hi:
            lo -= 1
            hi += 1
        margin = (hi - lo) * 0.1
        self.axis_y.setRange(lo - margin, hi + margin)

    # --- History scrollbar ---

    def _data_time_bounds(self):
        starts, ends = [], []
        for pen in self.pens:
            if pen.series is None or pen.series.count() == 0:
                continue
            starts.append(pen.series.at(0).x())
            ends.append(pen.series.at(pen.series.count() - 1).x())
        if not starts:
            return None
        return min(starts), max(ends)

    def _update_scrollbar(self):
        bounds = self._data_time_bounds()
        if bounds is None:
            self.history_scrollbar.setEnabled(False)
            return

        data_start, data_end = bounds
        window_ms = self.window_seconds * 1000
        total_span = max(int(data_end - data_start), window_ms)

        self._updating_scrollbar = True
        try:
            self.history_scrollbar.setEnabled(True)
            self.history_scrollbar.setRange(0, max(0, total_span - window_ms))
            self.history_scrollbar.setPageStep(window_ms)
            current_min_ms = self.axis_x.min().toMSecsSinceEpoch()
            self.history_scrollbar.setValue(int(current_min_ms - data_start))
        finally:
            self._updating_scrollbar = False

    def _on_scrollbar_moved(self, value):
        if self._updating_scrollbar:
            return
        bounds = self._data_time_bounds()
        if bounds is None:
            return
        data_start, _ = bounds
        new_min = QDateTime.fromMSecsSinceEpoch(int(data_start) + value)
        new_max = new_min.addMSecs(self.window_seconds * 1000)
        self.axis_x.setRange(new_min, new_max)
        # Dragging all the way to the scrollbar's live end resumes Auto Scroll
        # (same as re-checking the box); anywhere short of that is the user
        # deliberately looking at history, same as any other manual navigation.
        self._set_auto_scroll(value >= self.history_scrollbar.maximum())
        self._update_stats_table()

    # --- Live stats table + hover crosshair ---

    def eventFilter(self, obj, event):
        if self._page is not None and obj is self.chart_view.viewport():
            if event.type() == QEvent.MouseMove:
                self._on_chart_hover(event.position())
            elif event.type() == QEvent.Leave:
                self._clear_hover()
        return super().eventFilter(obj, event)

    def _on_chart_hover(self, widget_pos):
        scene_pos = self.chart_view.mapToScene(widget_pos.toPoint())
        chart_pos = self.chart.mapFromScene(scene_pos)
        if not self.chart.plotArea().contains(chart_pos):
            self._clear_hover()
            return

        x_ms = self.chart.mapToValue(scene_pos).x()
        top = self.chart.mapToPosition(QPointF(x_ms, self.axis_y.max()))
        bottom = self.chart.mapToPosition(QPointF(x_ms, self.axis_y.min()))
        self._cursor_line.setLine(top.x(), top.y(), bottom.x(), bottom.y())
        self._cursor_line.setVisible(True)

        self._hover_x_ms = x_ms
        self._update_stats_table()
        self._update_legend_labels()

    def _clear_hover(self):
        self._cursor_line.setVisible(False)
        self._hover_x_ms = None
        self._update_stats_table()
        self._update_legend_labels()

    def _update_legend_labels(self):
        for pen in self.pens:
            if not pen.is_active() or pen.series is None:
                continue
            markers = self.chart.legend().markers(pen.series)
            if not markers:
                continue
            if self._hover_x_ms is not None and pen.series.count() > 0:
                value = self._nearest_value(pen.series, self._hover_x_ms)
                label = f"{pen.display_name()}: {value:g}" if value is not None else pen.display_name()
            else:
                label = pen.display_name()
            markers[0].setLabel(label)

    @staticmethod
    def _nearest_value(series, x_ms):
        best_value, best_dist = None, None
        for point in series.points():
            dist = abs(point.x() - x_ms)
            if best_dist is None or dist < best_dist:
                best_dist, best_value = dist, point.y()
        return best_value

    def _update_stats_table(self):
        xmin = self.axis_x.min().toMSecsSinceEpoch()
        xmax = self.axis_x.max().toMSecsSinceEpoch()
        active_pens = [pen for pen in self.pens if pen.is_active() and pen.series is not None]

        if self.stats_table.rowCount() != len(active_pens):
            self.stats_table.setRowCount(len(active_pens))
            self._fit_stats_table()
        for row, pen in enumerate(active_pens):
            in_view = [pt.y() for pt in pen.series.points() if xmin <= pt.x() <= xmax]

            if self._hover_x_ms is not None and pen.series.count() > 0:
                value = self._nearest_value(pen.series, self._hover_x_ms)
            elif in_view:
                value = in_view[-1]
            else:
                value = None

            name_item = QTableWidgetItem(pen.display_name())
            name_item.setBackground(pen.color)
            luminance = 0.299 * pen.color.red() + 0.587 * pen.color.green() + 0.114 * pen.color.blue()
            name_item.setForeground(QColor("#000000" if luminance > 140 else "#FFFFFF"))
            self.stats_table.setItem(row, 0, name_item)
            self.stats_table.setItem(row, 1, QTableWidgetItem("" if value is None else f"{value:g}"))
            self.stats_table.setItem(row, 2, QTableWidgetItem(f"{min(in_view):g}" if in_view else ""))
            self.stats_table.setItem(row, 3, QTableWidgetItem(f"{max(in_view):g}" if in_view else ""))
            self.stats_table.setItem(row, 4, QTableWidgetItem(f"{sum(in_view) / len(in_view):g}" if in_view else ""))

    # --- Logging ---

    def _toggle_logging(self):
        if self._log_writer is not None:
            self._log_file.close()
            self._log_file = None
            self._log_writer = None
            self.log_btn.setText("Log to CSV")
            return

        file_path, _ = QFileDialog.getSaveFileName(self, "Log Trend to CSV", "trend_log.csv", "CSV Files (*.csv)")
        if not file_path:
            return
        try:
            is_new_or_empty = True
            try:
                is_new_or_empty = os.path.getsize(file_path) == 0
            except OSError:
                pass
            self._log_file = open(file_path, "a", newline="", encoding="utf-8")
            self._log_writer = csv.writer(self._log_file)
            if is_new_or_empty:
                self._log_writer.writerow(["Timestamp", "Pen Name", "Type", "Address", "Value"])
                self._log_file.flush()
        except OSError as e:
            QMessageBox.warning(self, "Logging Failed", f"Could not open file for logging: {e}")
            return
        self.log_btn.setText("Stop Logging")

    def _log_pen_value(self, pen, timestamp, value):
        if not self._log_writer:
            return
        page = next((p.name for p in self.pages if pen in p.pens), "")
        name = f"{page}: {pen.display_name()}" if len(self.pages) > 1 else pen.display_name()
        self._log_writer.writerow([timestamp, name, pen.type, pen.address, value])
        self._log_file.flush()

    # --- Print ---

    def _print_graph(self):
        file_path, selected_filter = QFileDialog.getSaveFileName(
            self, "Print Graph", "trend.png", "PNG Image (*.png);;PDF Document (*.pdf)"
        )
        if not file_path:
            return

        want_pdf = file_path.lower().endswith(".pdf") or "PDF" in selected_filter
        try:
            if want_pdf:
                if not file_path.lower().endswith(".pdf"):
                    file_path += ".pdf"
                printer = QPrinter(QPrinter.HighResolution)
                printer.setOutputFormat(QPrinter.PdfFormat)
                printer.setOutputFileName(file_path)
                painter = QPainter(printer)
                self.chart_view.render(painter)
                painter.end()
            else:
                if not file_path.lower().endswith(".png"):
                    file_path += ".png"
                self.chart_view.grab().save(file_path, "PNG")
        except Exception as e:
            QMessageBox.warning(self, "Print Failed", f"Could not save graph: {e}")
