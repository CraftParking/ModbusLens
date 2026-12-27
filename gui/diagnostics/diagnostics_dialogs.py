import csv
import time

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTextEdit, QWidget,
    QTableWidget, QTableWidgetItem, QHeaderView, QLineEdit, QComboBox, QMenu, QApplication,
    QFileDialog, QMessageBox, QGroupBox,
)
from PySide6.QtGui import QColor, QShortcut, QKeySequence
from PySide6.QtCore import Qt, QTimer

from theme import apply_dropdown_delegate
from zoom import install_ctrl_wheel_zoom
from diagnostics.frame_viewer import FrameViewerPanel
from gui.csv_sanitize import sanitize_csv_row

MAX_RAW_DATA_ROWS = 1000  # oldest rows are dropped past this so the table can't grow unbounded

DEFAULT_LOG_FONT_PX = 10
DEFAULT_RAW_TABLE_FONT_PX = 11

RAW_DATA_COLUMNS = [
    "Time", "Operation", "Value", "Raw (Hex)", "TX Bytes", "RX Bytes", "Status", "Exception", "Latency (ms)",
    "Device",
]
STATUS_COLUMN = 6
EXCEPTION_COLUMN = 7
# Appended last so every existing column index stays put; shown second (after Time) and
# only while there are 2+ devices -- same as the Tags table's Device column.
DEVICE_COLUMN = 9
ALL_DEVICES = "All devices"


def _format_wire_bytes(data):
    """The literal bytes that went over the wire, captured via pymodbus's trace_packet hook --
    the actual ground truth, one level below even the raw register/coil values above."""
    if not data:
        return ""
    return data.hex(" ").upper()


def _format_raw_value(data):
    """Plain decimal rendering of a raw register/coil read or write result."""
    if data is None:
        return ""
    if isinstance(data, list):
        return ", ".join(str(v) for v in data)
    return str(data)


def _format_raw_hex(data):
    """Hex rendering of the same data -- bits as 1/0, registers as 0xNNNN."""
    if data is None:
        return ""
    values = data if isinstance(data, list) else [data]
    if all(isinstance(v, bool) for v in values):
        return ", ".join("1" if v else "0" for v in values)
    try:
        return ", ".join(f"0x{int(v) & 0xFFFF:04X}" for v in values)
    except (TypeError, ValueError):
        return ", ".join(str(v) for v in values)


class DiagnosticsDialogs:
    """Handles diagnostics dialogs/tabs and their management."""

    def __init__(self, parent_window):
        self.parent = parent_window
        self.logs_dialog = None
        self.filter_text = ""
        self.filter_status = "All"
        self.filter_device = None  # None = all devices, else a device name

    def _log_text_style(self, font_px=DEFAULT_LOG_FONT_PX):
        c = self.parent._colors()
        return f"""
            QTextEdit {{
                background-color: {c["surface"]};
                color: {c["text"]};
                border: 1px solid {c["border"]};
                font-family: 'Consolas', 'Monaco', monospace;
                font-size: {font_px}px;
            }}
        """

    def _raw_table_style(self, font_px=DEFAULT_RAW_TABLE_FONT_PX):
        c = self.parent._colors()
        return f"""
            QTableWidget {{
                background-color: {c["surface"]};
                color: {c["text"]};
                gridline-color: {c["pressed"]};
                border: 1px solid {c["border"]};
                font-family: 'Consolas', 'Monaco', monospace;
                font-size: {font_px}px;
            }}
            QHeaderView::section {{
                background-color: {c["header_bg"]};
                color: {c["text"]};
                border: 1px solid {c["border"]};
                padding: 4px;
                font-weight: bold;
                font-size: {font_px}px;
            }}
        """

    def setup_diagnostics_widgets(self):
        """Initialize diagnostics widgets early to ensure they exist when needed."""
        # Initialize diagnostics log output widget
        if not hasattr(self.parent, 'diagnostics_log_output'):
            self.parent.diagnostics_log_output = QTextEdit()
            self.parent.diagnostics_log_output.setReadOnly(True)
            self.parent.diagnostics_log_output.setStyleSheet(self._log_text_style())
            install_ctrl_wheel_zoom(
                self.parent.diagnostics_log_output, DEFAULT_LOG_FONT_PX,
                lambda px: self.parent.diagnostics_log_output.setStyleSheet(self._log_text_style(px)),
            )

        # Initialize the Raw Data transaction table
        if not hasattr(self.parent, 'raw_data_table'):
            table = QTableWidget()
            table.setColumnCount(len(RAW_DATA_COLUMNS))
            table.setHorizontalHeaderLabels(RAW_DATA_COLUMNS)
            # Interactive (not Stretch) since TX/RX Bytes need room to vary with frame size --
            # forcing every column to share the width equally would crush the hex dumps.
            table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
            column_widths = [70, 170, 130, 130, 190, 190, 70, 220, 90, 110]
            for col, width in enumerate(column_widths):
                table.setColumnWidth(col, width)
            table.horizontalHeader().moveSection(DEVICE_COLUMN, 1)
            table.setColumnHidden(DEVICE_COLUMN, True)  # until there are 2+ devices
            table.setEditTriggers(QTableWidget.NoEditTriggers)
            table.setSelectionBehavior(QTableWidget.SelectRows)
            table.setAlternatingRowColors(True)
            table.setStyleSheet(self._raw_table_style())
            table.setContextMenuPolicy(Qt.CustomContextMenu)
            table.customContextMenuRequested.connect(self._show_raw_data_context_menu)
            # currentCellChanged (not itemClicked) so arrow-key navigation updates the
            # Frame Viewer too, not just mouse clicks.
            table.currentCellChanged.connect(self._on_raw_data_selection_changed)
            # Ctrl+C copies the current selection as text, same as the context menu's
            # "Copy Row(s) as Text" -- WidgetWithChildrenShortcut since the table itself
            # (not a child editor) normally holds focus here, unlike the Tags table.
            self._raw_data_copy_shortcut = QShortcut(QKeySequence.Copy, table)
            self._raw_data_copy_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            self._raw_data_copy_shortcut.activated.connect(lambda: self._copy_selected_raw_data_rows(table))
            self.parent.raw_data_table = table

            def _restyle_raw_table(px, table=table):
                table.setStyleSheet(self._raw_table_style(px))
                table.resizeRowsToContents()

            install_ctrl_wheel_zoom(table, DEFAULT_RAW_TABLE_FONT_PX, _restyle_raw_table)

    def show_diagnostics_logs(self):
        """Show diagnostics dialog with system logs."""
        if not self.logs_dialog:
            self.logs_dialog = QDialog(self.parent)
            self.logs_dialog.setWindowTitle("Diagnostics - System Logs")
            self.logs_dialog.setGeometry(200, 200, 800, 600)

            layout = QVBoxLayout(self.logs_dialog)

            # Use the pre-initialized diagnostics log output widget
            if hasattr(self.parent, 'diagnostics_log_output'):
                # Remove from its current parent if it has one
                if self.parent.diagnostics_log_output.parent():
                    self.parent.diagnostics_log_output.setParent(None)
                layout.addWidget(self.parent.diagnostics_log_output)
            else:
                # Fallback: create new widget if initialization failed
                self.parent.diagnostics_log_output = QTextEdit()
                self.parent.diagnostics_log_output.setReadOnly(True)
                self.parent.diagnostics_log_output.setStyleSheet(self._log_text_style())
                layout.addWidget(self.parent.diagnostics_log_output)

            # Buttons
            button_layout = QHBoxLayout()
            clear_btn = QPushButton("Clear Log")
            clear_btn.setStyleSheet(self.parent._get_button_style())
            clear_btn.clicked.connect(self.clear_diagnostics_logs)
            button_layout.addWidget(clear_btn)

            close_btn = QPushButton("Close")
            close_btn.setStyleSheet(self.parent._get_button_style())
            close_btn.clicked.connect(self.logs_dialog.hide)
            button_layout.addWidget(close_btn)

            layout.addLayout(button_layout)

        self.logs_dialog.show()
        self.logs_dialog.raise_()
        self.logs_dialog.activateWindow()

    def build_raw_data_tab(self, advanced_diagnostics):
        """Build the Raw Data tab widget: one row per Modbus transaction, showing the
        untouched register/coil bytes behind every read/write (independent of how a Tag or
        Address Table row happens to decode them), whether it succeeded, and its latency."""
        tab = QWidget()
        layout = QVBoxLayout(tab)

        # Header with advanced toggle
        header_layout = QHBoxLayout()

        title_label = QLabel("Raw Modbus Data")
        title_label.setStyleSheet(f"font-size: 14px; font-weight: bold; color: {self.parent._colors()['heading']};")
        header_layout.addWidget(title_label)

        header_layout.addStretch()
        layout.addLayout(header_layout)

        # Filter row: text search (matches tag name/address in Operation and Value) + status
        filter_group = QGroupBox("Filter")
        filter_layout = QHBoxLayout(filter_group)
        filter_layout.addWidget(QLabel("Filter:"))
        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText("Filter by tag name or address...")
        self.filter_input.setStyleSheet(self.parent._get_input_style())
        self.filter_input.setText(self.filter_text)
        self.filter_input.textChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(self.filter_input, 1)

        self.filter_status_combo = QComboBox()
        self.filter_status_combo.setStyleSheet(self.parent._get_input_style())
        self.filter_status_combo.addItems(["All", "Success", "Failed"])
        self.filter_status_combo.setCurrentText(self.filter_status)
        self.filter_status_combo.currentTextChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(self.filter_status_combo)
        apply_dropdown_delegate(self.filter_status_combo, getattr(self.parent, "_theme_mode", "light"))

        self.filter_device_combo = QComboBox()
        self.filter_device_combo.setStyleSheet(self.parent._get_input_style())
        self.filter_device_combo.setMinimumWidth(140)
        self.filter_device_combo.setToolTip("Show only this device's transactions")
        self.filter_device_combo.currentIndexChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(self.filter_device_combo)
        apply_dropdown_delegate(self.filter_device_combo, getattr(self.parent, "_theme_mode", "light"))
        layout.addWidget(filter_group)

        # Use the pre-initialized raw data table
        if not hasattr(self.parent, 'raw_data_table'):
            self.setup_diagnostics_widgets()
        if self.parent.raw_data_table.parent():
            self.parent.raw_data_table.setParent(None)
        layout.addWidget(self.parent.raw_data_table)
        self.refresh_device_filter()

        # Buttons
        button_layout = QHBoxLayout()

        # Statistics button
        stats_btn = QPushButton("Show Statistics")
        stats_btn.setStyleSheet(self.parent._get_button_style())
        stats_btn.clicked.connect(
            lambda: advanced_diagnostics.show_statistics_dialog(getattr(self.parent, 'modbus', None), self.parent)
        )
        button_layout.addWidget(stats_btn)

        clear_btn = QPushButton("Clear Data")
        clear_btn.setStyleSheet(self.parent._get_button_style())
        clear_btn.clicked.connect(self.clear_diagnostics_raw_data)
        button_layout.addWidget(clear_btn)

        export_btn = QPushButton("Export CSV")
        export_btn.setStyleSheet(self.parent._get_button_style())
        export_btn.clicked.connect(self._export_raw_data_csv)
        button_layout.addWidget(export_btn)

        button_layout.addStretch()

        # Lets the user collapse the Frame Viewer to give the table the full tab height
        # when they just want to scan through transactions.
        self.toggle_frame_viewer_btn = QPushButton("Hide Frame Viewer")
        self.toggle_frame_viewer_btn.setStyleSheet(self.parent._get_button_style())
        self.toggle_frame_viewer_btn.clicked.connect(self._toggle_frame_viewer)
        button_layout.addWidget(self.toggle_frame_viewer_btn)

        layout.addLayout(button_layout)

        # Frame Viewer panel — below the buttons, shows decoded TX/RX frames
        self.frame_viewer = FrameViewerPanel(self.parent)
        layout.addWidget(self.frame_viewer)

        return tab

    def _on_filter_changed(self, _value=None):
        self.filter_text = self.filter_input.text().strip().lower()
        self.filter_status = self.filter_status_combo.currentText()
        combo = getattr(self, "filter_device_combo", None)
        if combo is not None and combo.count():
            self.filter_device = combo.currentData()
        self._apply_raw_data_filter()

    def refresh_device_filter(self, renamed=None):
        """Re-sync the Device filter + column with the device list (called whenever it
        changes): both are shown only with 2+ devices. Keeps the current choice across a
        rename; falls back to All devices if that device was removed."""
        devices = [d["name"] for d in getattr(self.parent, "tag_devices", [])]
        if renamed and self.filter_device in renamed:
            self.filter_device = renamed[self.filter_device]
        if self.filter_device not in devices:
            self.filter_device = None
        multi = len(devices) > 1
        table = getattr(self.parent, "raw_data_table", None)
        if table is not None:
            if renamed:
                for row in range(table.rowCount()):
                    item = table.item(row, DEVICE_COLUMN)
                    if item is not None and item.text() in renamed:
                        item.setText(renamed[item.text()])
            table.setColumnHidden(DEVICE_COLUMN, not multi)
        combo = getattr(self, "filter_device_combo", None)
        if combo is not None:
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(ALL_DEVICES, None)
            for name in devices:
                combo.addItem(name, name)
            combo.setCurrentIndex(max(combo.findData(self.filter_device), 0))
            combo.setVisible(multi)
            combo.blockSignals(False)
        self._apply_raw_data_filter()

    def _row_matches_filter(self, table, row):
        if self.filter_status != "All" and table.item(row, STATUS_COLUMN).text() != self.filter_status:
            return False
        if self.filter_device is not None:
            item = table.item(row, DEVICE_COLUMN)
            if item is None or item.text() != self.filter_device:
                return False
        if self.filter_text:
            # Search Operation (tag name/address), Value, and Exception -- "did this tag
            # show up", "did this value show up", or "did this exception show up" are all
            # reasonable things to filter for.
            haystack = " ".join((
                table.item(row, 1).text(), table.item(row, 2).text(), table.item(row, EXCEPTION_COLUMN).text(),
            )).lower()
            if self.filter_text not in haystack:
                return False
        return True

    def _apply_raw_data_filter(self):
        table = getattr(self.parent, 'raw_data_table', None)
        if table is None:
            return
        for row in range(table.rowCount()):
            table.setRowHidden(row, not self._row_matches_filter(table, row))

    def add_raw_data_row(self, timestamp, title, data, elapsed_ms, error_text, tx_bytes=None, rx_bytes=None,
                          exception_text="", exception_tooltip="", device=""):
        """Append one transaction row to the Raw Data table. exception_text is the decoded
        Modbus exception description (e.g. "Illegal Data Address - ...") when the device
        itself replied with an exception response -- left blank for a plain communications
        failure (timeout, no response), so the Exception column distinguishes "the device
        refused this" from "nothing answered at all" at a glance, not just a shared red
        Failed status for both. exception_tooltip, when given, is the fuller name/meaning/
        possible-causes explainer shown on hover, so the Exception cell itself can stay a
        short one-line label."""
        table = getattr(self.parent, 'raw_data_table', None)
        if table is None:
            return

        success = data is not None
        value_text = _format_raw_value(data) if success else (error_text or "ERROR")
        hex_text = _format_raw_hex(data) if success else ""
        tx_text = _format_wire_bytes(tx_bytes)
        rx_text = _format_wire_bytes(rx_bytes)
        status_text = "Success" if success else "Failed"
        latency_text = f"{elapsed_ms:.2f}" if elapsed_ms is not None else ""
        c = self.parent._colors()
        status_color = QColor(c["log_connect"]) if success else QColor(c["log_error"])
        warning_color = QColor(c["log_warning"])

        scrollbar = table.verticalScrollBar()
        # Only follow new rows if already scrolled to the bottom -- otherwise a scroll-up
        # to inspect an earlier transaction gets yanked back down on the next poll tick.
        was_at_bottom = scrollbar.value() >= scrollbar.maximum() - 2

        row = table.rowCount()
        table.insertRow(row)
        columns = (
            timestamp, title, value_text, hex_text, tx_text, rx_text, status_text, exception_text, latency_text,
            device or "",
        )
        for col, text in enumerate(columns):
            item = QTableWidgetItem(text)
            if col == STATUS_COLUMN:
                item.setForeground(status_color)
            elif col == EXCEPTION_COLUMN and exception_text:
                item.setForeground(warning_color)
                if exception_tooltip:
                    item.setToolTip(exception_tooltip)
            table.setItem(row, col, item)

        table.setRowHidden(row, not self._row_matches_filter(table, row))

        overflow = table.rowCount() - MAX_RAW_DATA_ROWS
        if overflow > 0:
            if table.currentRow() == 0:
                # The selected transaction is the one falling off: clear the selection
                # (the Frame Viewer keeps showing it) rather than letting it roll onto
                # the next row on every new transaction.
                table.blockSignals(True)
                table.clearSelection()
                table.setCurrentCell(-1, -1)
                table.blockSignals(False)
            table.removeRow(0)  # oldest row falls off the front, not the one just added

        if was_at_bottom:
            table.scrollToBottom()

    def _show_raw_data_context_menu(self, pos):
        table = getattr(self.parent, 'raw_data_table', None)
        if table is None:
            return

        rows = sorted({index.row() for index in table.selectedIndexes()})
        clicked_row = table.rowAt(pos.y())
        if clicked_row >= 0 and clicked_row not in rows:
            # Right-clicking a row that isn't already selected should act on that row,
            # not whatever was selected before -- same convention as most desktop tables.
            table.selectRow(clicked_row)
            rows = [clicked_row]
        if not rows:
            return

        menu = QMenu(table)
        copy_text_action = menu.addAction("Copy Row(s) as Text")
        copy_bytes_action = menu.addAction("Copy Row(s) as Hex Bytes (TX/RX)")
        chosen = menu.exec(table.viewport().mapToGlobal(pos))
        if chosen == copy_text_action:
            self._copy_raw_data_rows(table, rows, as_bytes=False)
        elif chosen == copy_bytes_action:
            self._copy_raw_data_rows(table, rows, as_bytes=True)

    def _on_raw_data_selection_changed(self, current_row, current_column, previous_row, previous_column):
        """Update the integrated frame viewer whenever the current row changes -- via a
        mouse click or via arrow-key/Home/End/PageUp/PageDown keyboard navigation."""
        if current_row < 0:
            return
        table = getattr(self.parent, 'raw_data_table', None)
        if table is None:
            return
        row = current_row
        transport = "tcp"
        # Decode with the framing of the device this row went to -- devices can sit on
        # different links (one serial, one Modbus TCP...).
        device_item = table.item(row, DEVICE_COLUMN)
        device = self.parent._device(device_item.text()) if device_item and hasattr(self.parent, "_device") else None
        if device is not None:
            conn = device["connection"]
            if conn.get("mode") == "serial":
                transport = "ascii" if conn.get("serial_framer") == "ascii" else "rtu"
            elif conn.get("tcp_framer") == "rtu":
                # RTU over TCP: the wire bytes are plain RTU frames (no MBAP header).
                transport = "rtu"
        elif getattr(self.parent, 'modbus', None) is not None:
            if self.parent.modbus.mode == "serial":
                transport = "ascii" if self.parent.modbus.serial_framer == "ascii" else "rtu"
            elif getattr(self.parent.modbus, "tcp_framer", "socket") == "rtu":
                transport = "rtu"
        # Update the Frame Viewer first -- when it's visible, its TX/RX field tables
        # change height with every row (different frames decode to different field
        # counts), which resizes the table's viewport on the very next layout pass.
        # Scrolling before that resize just gets overridden by it, which is why
        # autoscroll looked like it "did nothing" whenever the panel was shown.
        self.frame_viewer.update_from_row(table, row, transport)

        item = table.item(row, 0)
        if item is not None:
            # Deferred to let the layout pass triggered by the frame viewer's new
            # content actually finish before we scroll, instead of scrolling against
            # stale geometry.
            QTimer.singleShot(0, lambda item=item: table.scrollToItem(item))

    def _toggle_frame_viewer(self):
        """Collapse/expand the Frame Viewer panel so the user can see the full Raw Data
        table without it, without losing their place -- the last decoded frame is kept,
        just hidden, so re-showing it doesn't require re-selecting a row."""
        visible = not self.frame_viewer.isVisible()
        self.frame_viewer.setVisible(visible)
        self.toggle_frame_viewer_btn.setText("Hide Frame Viewer" if visible else "Show Frame Viewer")

    def _copy_selected_raw_data_rows(self, table):
        rows = sorted({index.row() for index in table.selectedIndexes()})
        if not rows:
            return
        self._copy_raw_data_rows(table, rows, as_bytes=False)

    @staticmethod
    def _copy_raw_data_rows(table, rows, as_bytes):
        """as_bytes=False copies every column, tab-separated -- a full record of the
        transaction, pasteable straight into a spreadsheet. as_bytes=True copies just the
        literal TX/RX wire bytes each row already carries (see _trace_packet in
        core/modbus_client.py) -- the actual frame bytes, for pasting into a hex viewer or
        a bug report, without the decoded columns in the way."""
        lines = []
        for row in rows:
            if as_bytes:
                tx = table.item(row, 4).text()
                rx = table.item(row, 5).text()
                lines.append(f"TX: {tx}\nRX: {rx}")
            else:
                lines.append("\t".join(table.item(row, col).text() for col in range(table.columnCount())))
        QApplication.clipboard().setText("\n".join(lines))

    def _export_raw_data_csv(self):
        """Export the currently visible Raw Data rows (respects the text/status filter) to
        CSV -- mirrors the Tags tab's existing Export CSV, which this table never had."""
        table = getattr(self.parent, 'raw_data_table', None)
        if table is None:
            return
        rows = [row for row in range(table.rowCount()) if not table.isRowHidden(row)]
        if not rows:
            QMessageBox.warning(self.parent, "No Data", "No raw data rows to export.")
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self.parent, "Export Raw Data CSV", f"raw_data_{time.strftime('%Y%m%d_%H%M%S')}.csv", "CSV Files (*.csv)"
        )
        if not file_path:
            return

        try:
            with open(file_path, 'w', newline='', encoding='utf-8') as csvfile:
                writer = csv.writer(csvfile)
                writer.writerow(RAW_DATA_COLUMNS)
                for row in rows:
                    writer.writerow(sanitize_csv_row([table.item(row, col).text() for col in range(table.columnCount())]))
        except OSError as e:
            self.parent._log(f"Error exporting raw data CSV: {e}")
            QMessageBox.critical(self.parent, "Error", f"Failed to export raw data: {e}")
            return

        self.parent._log(f"Exported {len(rows)} raw data rows to {file_path}")
        QMessageBox.information(self.parent, "Export Complete", f"Successfully exported {len(rows)} rows to CSV file!")

    def clear_diagnostics_logs(self):
        """Clear all diagnostics logs."""
        if hasattr(self.parent, 'diagnostics_log_output'):
            self.parent.diagnostics_log_output.clear()
        self.parent._log("Diagnostics logs cleared")

    def clear_diagnostics_log(self):
        """Clear communication log."""
        if hasattr(self.parent, 'diagnostics_log_output'):
            self.parent.diagnostics_log_output.clear()

    def clear_diagnostics_raw_data(self):
        """Clear raw data."""
        if hasattr(self, 'frame_viewer'):
            self.frame_viewer.clear()
        if hasattr(self.parent, 'raw_data_table'):
            self.parent.raw_data_table.setRowCount(0)

    def clear_all_diagnostics_logs(self):
        """Clear all diagnostics data."""
        self.clear_diagnostics_log()
        self.clear_diagnostics_raw_data()
