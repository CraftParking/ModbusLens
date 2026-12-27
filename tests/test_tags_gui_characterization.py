"""Characterization tests of the CURRENT Tags-table GUI behavior (offscreen Qt).

These lock behavior BEFORE the model/view swap: row capture round-trip, CSV
export -> import equality, grouped order, inline bit rows expand/collapse,
scaling/alarm surviving a regroup, Remove All clearing bit-row state, and the
0/1-based address conversion.

Run (this sandbox needs the Qt system libs on LD_LIBRARY_PATH, see PROGRESS.md):
  QT_QPA_PLATFORM=offscreen python3 -m unittest tests.test_tags_gui_characterization
"""
import csv
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_char_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui")]


def _make_app():
    from PySide6.QtWidgets import QApplication
    import theme
    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app, theme.resolve_mode(theme.load_saved_mode(), app))
    return app


class TagsTableCharacterization(unittest.TestCase):
    app = None
    win = None

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QMessageBox
        cls.QMB = QMessageBox
        # Modal dialogs must never block an unattended run: record and auto-answer.
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        for fn in ("warning", "critical", "information"):
            setattr(QMessageBox, fn, staticmethod(lambda *a, **k: QMessageBox.Ok))
        cls.app = _make_app()
        from gui.main_window import ModbusGUI
        cls.win = ModbusGUI()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.app.processEvents()

    def _table(self):
        return self.win.monitoring_tag_table

    def _names_in_row_order(self):
        model = self.win._tag_model
        return [model.record(row).tag_name for row in model.tag_rows()]

    def _table_row_of_tag(self, name):
        model = self.win._tag_model
        for row in model.tag_rows():
            if model.record(row).tag_name == name:
                return row
        return -1

    def _reset(self, tags=()):
        if self.win.monitoring_active:
            self.win.monitoring_active = False
        self._table().clearSpans()
        self.win._tag_model.reset_layout()
        mgr = self.win.monitoring_manager
        for d in (mgr.tag_alarms, mgr.tag_scaling, mgr.tag_groups, mgr.group_header_rows,
                  mgr.tag_bits, mgr.tag_bit_rows, mgr.expanded_bit_tags):
            d.clear()
        self.win._bit_child_last_raw.clear()
        self.win._highlighted_tag_rows.clear()
        self.win.tag_store.clear()
        self.win.tag_group_names.clear()
        self.win.collapsed_groups.clear()
        for t in tags:
            self.win._add_monitoring_tag(**t)

    def test_add_and_capture_round_trip(self):
        self._reset()
        self.win._add_monitoring_tag(
            tag_name="VFD Speed", mode="Write", tag_type="Holding Register", address=101,
            count=2, value_format="F32", comment="pump", device="Device 1", write_value="12.5",
            group="Motors",
        )
        data = self.win._capture_tag_row(0)
        self.assertEqual(data["tag_name"], "VFD Speed")
        self.assertEqual(data["mode"], "Write")
        self.assertEqual(data["tag_type"], "Holding Register")
        self.assertEqual(data["address"], 101)
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["value_format"], "F32")
        self.assertEqual(data["comment"], "pump")
        self.assertEqual(data["write_value"], "12.5")
        self.assertEqual(data["group"], "Motors")
        self.assertEqual(data["device"], "Device 1")
        self.assertTrue(data["enabled"])

    def test_csv_export_import_equality(self):
        self._reset([
            dict(tag_name="T1", tag_type="Holding Register", address=10, count=1),
            dict(tag_name="T2", tag_type="Coil", address=3, count=1, group="Bits"),
        ])
        self.win.tag_group_names.append("Bits")
        self.win.monitoring_manager.tag_scaling[0] = {
            "enabled": True, "mode": "linear", "raw_min": 0.0, "raw_max": 100.0,
            "scaled_min": 0.0, "scaled_max": 50.0, "value_type": "Real",
        }
        self.win.monitoring_manager.tag_bits[1] = {"0": "Run"}
        first = self.win._build_tag_export_rows()
        self.assertEqual(len(first), 2)
        # Round-trip through an actual CSV serialization, like a file on disk.
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=self.win.TAG_ROW_FIELDS)
        writer.writeheader()
        writer.writerows(first)
        rows = list(csv.DictReader(io.StringIO(buf.getvalue())))
        self.win._apply_imported_tag_rows(rows)
        second = self.win._build_tag_export_rows()
        self.assertEqual(first, second)
        # With a group registered, the rebuild inserts an Ungrouped header row too:
        # [""-header, T1, Bits-header, T2] -- so the config follows to new table rows.
        self.assertEqual(self._names_in_row_order(), ["T1", "T2"])
        self.assertEqual(self.win.monitoring_manager.tag_scaling[self._table_row_of_tag("T1")], {
            "enabled": True, "mode": "linear", "raw_min": 0.0, "raw_max": 100.0,
            "scaled_min": 0.0, "scaled_max": 50.0, "value_type": "Real",
        })
        self.assertEqual(self.win.monitoring_manager.tag_bits[self._table_row_of_tag("T2")], {"0": "Run"})

    def test_csv_expression_round_trip(self):
        from PySide6.QtWidgets import QFileDialog
        self._reset([
            dict(tag_name="v1", mode="Read", tag_type="Holding Register", address=1),
            dict(tag_name="Calc1", mode="Calc", tag_type="Holding Register", address=2, expression="-v1*2"),
        ])
        self.win._tag_device_filter = None
        first = self.win._build_tag_export_rows()
        self.assertEqual(first[1]["Expression"], "-v1*2")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tags.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")), \
                    patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                self.win._export_tags_csv()
                self.assertIn("'-v1*2", path.read_text(encoding="utf-8"))
                self.win._import_tags_csv()
        second = self.win._build_tag_export_rows()
        self.assertEqual(second, first)
        self.assertEqual(second[1]["Expression"], "-v1*2")

    def test_grouped_order_ungrouped_first(self):
        self._reset([
            dict(tag_name="A1", group="Alpha"),
            dict(tag_name="U1"),
            dict(tag_name="A2", group="Alpha"),
            dict(tag_name="B1", group="Beta"),
        ])
        # Groups are registered by the "+ Add Group..." flow or by imports, not by
        # _add_monitoring_tag itself (verified against current behavior).
        self.win.tag_group_names.extend(["Alpha", "Beta"])
        self.win._rebuild_tag_table_grouped()
        mgr = self.win.monitoring_manager
        # Every cluster gets a header, Ungrouped included: [""-hdr, U1, Alpha-hdr,
        # A1, A2, Beta-hdr, B1].
        headers = sorted(mgr.group_header_rows)
        self.assertEqual(len(headers), 3)
        self.assertEqual([mgr.group_header_rows[r] for r in headers], ["", "Alpha", "Beta"])
        self.assertEqual(self._names_in_row_order(), ["U1", "A1", "A2", "B1"])

    def test_clicking_group_header_collapses_and_expands(self):
        """A REAL mouse click on a group header row (not a direct call) must collapse
        the group's tag rows, and a second click must bring them back."""
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        self._reset([
            dict(tag_name="A1", tag_type="Holding Register", address=1, group="G1"),
            dict(tag_name="A2", tag_type="Holding Register", address=2, group="G1"),
            dict(tag_name="B1", tag_type="Holding Register", address=3, group="G2"),
        ])
        self.win.tag_group_names.extend(["G1", "G2"])
        self.win._rebuild_tag_table_grouped()
        self.app.processEvents()
        table = self._table()
        headers = self.win.monitoring_manager.group_header_rows
        header_row = [r for r, g in headers.items() if g == "G1"][0]

        def visible_tags():
            return [self.win._tag_model.record(r).tag_name for r in self.win._tag_model.tag_rows()
                    if not table.isRowHidden(r)]

        self.assertEqual(sorted(visible_tags()), ["A1", "A2", "B1"])
        pos = table.visualRect(table.model().index(header_row, 1)).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=pos)
        self.app.processEvents()
        self.assertEqual(visible_tags(), ["B1"])
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=pos)
        self.app.processEvents()
        self.assertEqual(sorted(visible_tags()), ["A1", "A2", "B1"])

    def test_bit_rows_expand_collapse(self):
        self._reset([
            dict(tag_name="CW", mode="Read", tag_type="Holding Register", address=5,
                 count=1, value_format="Bool"),
            dict(tag_name="after"),
        ])
        mgr = self.win.monitoring_manager
        self.assertTrue(self.win._tag_row_qualifies_for_bit_expansion(0))
        base_rows = self._table().rowCount()
        self.win._insert_bit_child_rows(0)
        self.assertEqual(self._table().rowCount(), base_rows + 16)
        self.assertIn(0, mgr.expanded_bit_tags)
        self.assertEqual(len(mgr.tag_bit_rows), 16)
        # Child row 1 belongs to parent 0, bit 0.
        self.assertEqual(mgr.tag_bit_rows[1], {"parent_row": 0, "bit_index": 0})
        # Write-mode is derived from the parent's Type, not stored on the child.
        self.win._remove_bit_child_rows(0)
        self.assertEqual(self._table().rowCount(), base_rows)
        self.assertNotIn(0, mgr.expanded_bit_tags)
        self.assertEqual(mgr.tag_bit_rows, {})

    def test_scaling_alarm_survive_regroup(self):
        self._reset([dict(tag_name="S1"), dict(tag_name="S2", group="G")])
        self.win.tag_group_names.extend(["G", "G2"])
        mgr = self.win.monitoring_manager
        mgr.tag_scaling[0] = {"enabled": True, "mode": "multiply", "factor": 0.5, "value_type": "Real"}
        mgr.tag_alarms[0] = {"kind": "gt", "value": 100}
        mgr.tag_bits[1] = {"1": "Ready"}
        # Group reassignment goes through the store now (it is the group authority);
        # mgr.tag_groups stays in sync as the row-keyed view of it.
        self.win.tag_store.update(0, group="G2")
        self.win.monitoring_manager.tag_groups[0] = "G2"
        self.win._rebuild_tag_table_grouped()
        # S1 (now G2) lands after G's block; its config must follow to the new row.
        self.assertEqual(self._names_in_row_order(), ["S2", "S1"])
        s1_row = self._table_row_of_tag("S1")
        s2_row = self._table_row_of_tag("S2")
        self.assertEqual(mgr.tag_scaling[s1_row], {"enabled": True, "mode": "multiply", "factor": 0.5, "value_type": "Real"})
        self.assertEqual(mgr.tag_alarms[s1_row], {"kind": "gt", "value": 100})
        self.assertEqual(mgr.tag_bits[s2_row], {"1": "Ready"})

    def test_remove_all_clears_bit_state(self):
        self._reset([
            dict(tag_name="CW", mode="Read", tag_type="Holding Register", address=5,
                 count=1, value_format="Bool"),
        ])
        mgr = self.win.monitoring_manager
        self.win._insert_bit_child_rows(0)
        self.assertTrue(mgr.expanded_bit_tags)
        self.win._remove_all_monitoring_tags()
        self.assertEqual(self._table().rowCount(), 0)
        self.assertEqual(mgr.tag_bits, {})
        self.assertEqual(mgr.tag_bit_rows, {})
        self.assertEqual(mgr.expanded_bit_tags, set())
        self.assertEqual(self.win._bit_child_last_raw, {})

    def test_address_mode_conversion(self):
        self._reset()
        self.win.tag_address_one_based = True
        self.assertEqual(self.win._tag_user_address_to_offset({"address": 101}), 100)
        with self.assertRaises(ValueError):
            self.win._tag_user_address_to_offset({"address": 0})
        self.win.tag_address_one_based = False
        self.assertEqual(self.win._tag_user_address_to_offset({"address": 100}), 100)
        self.assertEqual(self.win._tag_user_address_to_offset({"address": 0}), 0)
        self.win.tag_address_one_based = True

    def test_write_summary_counts_successes_only(self):
        self._reset()
        # No connection: every write must be refused by name, none counted. The confirm
        # dialog is suppressed the same way gui_write_test.py suppresses it (its instance
        # box.exec() is not covered by the static QMessageBox patches).
        logs = []
        self.win._log = logs.append
        self.win.monitoring_active = False
        self.win.tag_devices.clear()
        self.win._connected_devices = set()
        self.win._write_confirm_suppressed = True
        self.win._add_monitoring_tag(tag_name="W", mode="Write", tag_type="Holding Register",
                                     address=50, count=1, value_format="U16", device="Device 1",
                                     write_value="1")
        self.win._write_tag_rows([0])
        joined = "\n".join(logs)
        self.assertIn("not connected", joined)
        self.assertNotIn("Successfully wrote", joined)


if __name__ == "__main__":
    unittest.main()
