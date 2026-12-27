import csv
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_csv_injection_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui")]

from PySide6.QtWidgets import QFileDialog, QMessageBox


def read_rows(path):
    with open(path, "r", newline="", encoding="utf-8-sig") as handle:
        return list(csv.reader(handle))


class CsvSanitizerTests(unittest.TestCase):
    def test_formula_strings_are_escaped(self):
        from gui.csv_sanitize import sanitize_csv_cell
        values = ("=1+1", "+1+1", "-1+1", "@SUM(1,1)", "  =1+1", "\t=1+1", "\r\n@SUM(1,1)", "\x00=1+1", "\u00a0=1+1")
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(sanitize_csv_cell(value), "'" + value)

    def test_safe_values_are_unchanged(self):
        from gui.csv_sanitize import sanitize_csv_cell
        values = ("normal", "", "text =1+1", "'=1+1", -1, 0, 1.5, None, False)
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(sanitize_csv_cell(value), value)

    def test_import_strips_only_one_export_escape(self):
        from gui.csv_sanitize import unsanitize_csv_cell
        cases = {
            "'-v1*2": "-v1*2",
            "'  =1+1": "  =1+1",
            "'normal": "'normal",
            "''-v1*2": "''-v1*2",
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(unsanitize_csv_cell(value), expected)


class CsvWriterIntegrationTests(unittest.TestCase):
    def test_shared_export_sanitizes_rows(self):
        import gui.csv_export as csv_export
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "shared.csv")
            with patch.object(csv_export.QFileDialog, "getSaveFileName", return_value=(path, "")):
                result = csv_export.export_rows_csv(None, "Export", "shared", ["Value"], [["=1+1"], ["normal"], [-1]])
            self.assertEqual(result, path)
            self.assertEqual(read_rows(path), [["Value"], ["'=1+1"], ["normal"], ["-1"]])

    def test_tags_export_sanitizes_rows(self):
        import gui.main_window as main_window
        dummy = SimpleNamespace(
            monitoring_tag_table=SimpleNamespace(rowCount=lambda: 1),
            _build_tag_export_rows=lambda: [{"Tag Name": "=1+1", "Value": 42}],
            TAG_ROW_FIELDS=["Tag Name", "Value"],
            _log=lambda message: None,
        )
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "tags.csv")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(path, "")), \
                    patch.object(QMessageBox, "information"), patch.object(QMessageBox, "warning"), \
                    patch.object(QMessageBox, "critical"):
                main_window.ModbusGUI._export_tags_csv(dummy)
            rows = read_rows(path)
        self.assertEqual(rows[0], ["Tag Name", "Value"])
        self.assertEqual(rows[1], ["'=1+1", "42"])

    def test_monitoring_log_sanitizes_rows(self):
        from gui.monitoring.monitoring_manager import MonitoringManager
        manager = MonitoringManager(None)
        manager._log_file = io.StringIO()
        manager._log_writer = csv.writer(manager._log_file)
        tag = {"name": "=1+1", "mode": "Read", "type": "Holding Register", "address": 1, "device": "Meter"}
        manager._log_row(tag, "12:00:00", "=2+2", "ABCD")
        rows = list(csv.reader(io.StringIO(manager._log_file.getvalue())))
        self.assertEqual(rows[0][1], "'=1+1")
        self.assertEqual(rows[0][5], "'=2+2")
        self.assertEqual(rows[0][7], "Meter")

    def test_trend_log_sanitizes_rows(self):
        from gui.widgets.trend_widget import TrendWidget
        output = io.StringIO()
        dummy = SimpleNamespace(_log_file=output, _log_writer=csv.writer(output), pages=[])
        pen = SimpleNamespace(display_name=lambda: "=1+1", type="Holding Register", address=7)
        TrendWidget._log_pen_value(dummy, pen, "12:00:00", 12.5)
        rows = list(csv.reader(io.StringIO(output.getvalue())))
        self.assertEqual(rows[0][1], "'=1+1")
        self.assertEqual(rows[0][4], "12.5")

    def test_diagnostics_export_sanitizes_rows(self):
        import gui.diagnostics.diagnostics_dialogs as dialogs
        values = ["=1+1"] + ["normal"] * (len(dialogs.RAW_DATA_COLUMNS) - 1)

        class Table:
            def rowCount(self):
                return 1

            def isRowHidden(self, row):
                return False

            def columnCount(self):
                return len(values)

            def item(self, row, column):
                value = values[column]
                return SimpleNamespace(text=lambda: value)

        parent = SimpleNamespace(raw_data_table=Table(), _log=lambda message: None)
        dummy = SimpleNamespace(parent=parent)
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "diagnostics.csv")
            with patch.object(dialogs.QFileDialog, "getSaveFileName", return_value=(path, "")), \
                    patch.object(dialogs.QMessageBox, "information"), patch.object(dialogs.QMessageBox, "warning"), \
                    patch.object(dialogs.QMessageBox, "critical"):
                dialogs.DiagnosticsDialogs._export_raw_data_csv(dummy)
            rows = read_rows(path)
        self.assertEqual(rows[1][0], "'=1+1")
        self.assertEqual(rows[1][1], "normal")


if __name__ == "__main__":
    unittest.main()
