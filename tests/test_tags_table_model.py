"""Unit tests for the Tags-table model/view (gui/tags_table_view.py).

These run the TagTableModel, TagCellDelegate and TagTableView against a light
fake main window (real TagStore, no ModbusGUI), so layout, roles, flags, edits
and live updates are covered without constructing the full application window.
Offscreen Qt required (LD_LIBRARY_PATH/FONTCONFIG_PATH for the sandbox Qt libs).
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gui"))

from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit

from tag_store import TagRecord, TagStore
from tags_table_view import (
    CHECK_COLUMNS, COLUMN_COUNT, READONLY_COLUMNS, TAG_EXPRESSION_COLUMN,
    TagCellDelegate, TagTableModel, TagTableView, _WriteLineEdit,
)


class FakeManager:
    def __init__(self):
        self.tag_groups = {}
        self.tag_bits = {}
        self.tag_scaling = {}
        self.group_header_rows = {}
        self.tag_bit_rows = {}
        self.expanded_bit_tags = set()


class FakeMainWindow:
    def __init__(self):
        self.tag_store = TagStore()
        self.monitoring_manager = FakeManager()
        self.tag_group_names = ["Motors"]
        self.collapsed_groups = set()
        self.tag_address_one_based = True
        self.calls = []

    def _colors(self):
        return {"text": "#000000", "accent": "#0078D7"}

    def _get_input_style(self):
        return ""

    def _tag_device_entries(self):
        return [("Dev A (Unit 1)", "Dev A")]

    def _tag_row_qualifies_for_bit_expansion(self, row):
        if self._model.is_header_row(row) or self._model.is_bit_row(row):
            return False
        rec = self.tag_store.record_at(self._model.pos_of_row(row))
        return rec is not None and (rec.tag_type in ("Coil", "Discrete Input") or \
            (rec.value_format or "U16").upper() == "BOOL")

    def _tag_count_editor_bounds(self, row):
        return (1, 125, 1)

    def _note_tag_name_changed(self, old_name, new_name):
        self.calls.append(("name_width", old_name, new_name))

    def _on_tag_row_header_clicked(self, row):
        self.calls.append(("header_clicked", row))

    def _toggle_tag_group_collapsed(self, key):
        self.calls.append(("toggle_group", key))

    def _move_tag_row(self, src, dst):
        self.calls.append(("move", src, dst))

    def _remove_monitoring_tag(self):
        self.calls.append(("remove",))

    def _copy_tag_rows(self, rows):
        self.calls.append(("copy", rows))

    def __getattr__(self, name):
        if name.startswith("_tag_") or name.startswith("_bit_"):
            def hook(*args):
                self.calls.append((name,) + args)
                if name in ("_tag_name_edited",):
                    return True
                return None
            return hook
        raise AttributeError(name)


def make_model(rows=1):
    mw = FakeMainWindow()
    mw._model = None
    for i in range(rows):
        mw.tag_store.add(TagRecord(tag_name=f"T{i + 1}"))
    model = TagTableModel(mw)
    for pos in range(len(mw.tag_store)):
        model.insert_row(model.rowCount(), None)
    mw._model = model
    return mw, model


class TestTagTableModelLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tag_rows_get_sequential_store_positions(self):
        mw, model = make_model(rows=3)
        self.assertEqual(model.rowCount(), 3)
        self.assertEqual([model.pos_of_row(r) for r in range(3)], [0, 1, 2])
        self.assertEqual(model.row_of_pos(2), 2)
        self.assertEqual(model.kind(0), "tag")

    def test_header_row_is_skipped_by_position_map(self):
        mw, model = make_model(rows=2)
        model.insert_row(0, ("header", "Motors"))
        self.assertEqual(model.rowCount(), 3)
        self.assertEqual(model.kind(0), "header")
        self.assertEqual(model.header_group(0), "Motors")
        self.assertEqual(model.pos_of_row(1), 0)
        self.assertEqual(model.pos_of_row(2), 1)
        self.assertEqual([model.pos_of_row(r) for r in (0, 1, 2)], [-1, 0, 1])

    def test_bit_row_kinds(self):
        mw, model = make_model(rows=1)
        model.insert_row(1, ("bit", 0, 3))
        self.assertEqual(model.kind(1), "bit")
        self.assertEqual(model.bit_info(1), {"parent_row": 0, "bit_index": 3})
        self.assertEqual(model.tag_rows(), [0])

    def test_remove_row_repositions(self):
        mw, model = make_model(rows=3)
        model.remove_row(1)
        mw.tag_store.remove_rows([1])
        self.assertEqual(model.rowCount(), 2)
        self.assertEqual([model.pos_of_row(r) for r in (0, 1)], [0, 1])
        self.assertEqual(mw.tag_store.record_at(1).tag_name, "T3")

    def test_reset_layout_clears_everything(self):
        mw, model = make_model(rows=2)
        model.insert_row(0, ("header", "Motors"))
        model.alarm_rows.add(1)
        model.reset_layout()
        self.assertEqual(model.rowCount(), 0)
        self.assertEqual(model.alarm_rows, set())

    def test_vertical_header_labels(self):
        mw, model = make_model(rows=2)
        model.insert_row(1, ("bit", 0, 0))
        mw.monitoring_manager.tag_bit_rows[1] = {"parent_row": 0, "bit_index": 0}
        self.assertEqual(model.headerData(0, Qt.Orientation.Vertical), "\u25b6 1")
        self.assertEqual(model.headerData(1, Qt.Orientation.Vertical), "\u21b3")
        self.assertEqual(model.headerData(2, Qt.Orientation.Vertical), "\u25b6 3")


class TestTagTableModelData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tag_cell_values(self):
        mw, model = make_model(rows=1)
        rec = mw.tag_store.record_at(0)
        rec.value_format = None
        rec.tag_type = "Coil"
        model.refresh_row(0)
        self.assertEqual(model.index(0, 0).data(), "T1")
        self.assertEqual(model.index(0, 2).data(), "Read")
        self.assertEqual(model.index(0, 3).data(), "Coil")
        self.assertEqual(model.index(0, 6).data(), "Bool")
        self.assertEqual(model.index(0, 4).data(), 1)
        self.assertEqual(model.index(0, TAG_EXPRESSION_COLUMN).data(), "")

    def test_format_default_u16_for_register(self):
        mw, model = make_model(rows=1)
        rec = mw.tag_store.record_at(0)
        rec.tag_type = "Holding Register"
        rec.value_format = None
        self.assertEqual(model.index(0, 6).data(), "U16")

    def test_check_states(self):
        mw, model = make_model(rows=1)
        self.assertEqual(model.index(0, 14).data(Qt.ItemDataRole.CheckStateRole),
                         Qt.CheckState.Checked)
        self.assertIsNone(model.index(0, 14).data(Qt.ItemDataRole.DisplayRole))

    def test_header_row_display(self):
        mw, model = make_model(rows=1)
        mw.monitoring_manager.tag_groups[0] = "Motors"
        model.insert_row(0, ("header", "Motors"))
        self.assertEqual(model.index(0, 0).data(), "\u25bc  Motors  (1 tag)")
        mw.monitoring_manager.tag_groups[0] = ""
        model.insert_row(0, ("header", ""))
        self.assertEqual(model.index(0, 0).data(), "\u25bc  (Ungrouped)  (1 tag)")

    def test_bit_row_name_and_placeholder(self):
        mw, model = make_model(rows=1)
        mw.tag_store.record_at(0).tag_type = "Coil"
        model.insert_row(1, ("bit", 0, 5))
        self.assertEqual(model.index(1, 0).data(PLACEHOLDER := Qt.ItemDataRole.UserRole + 11), "Bit 5")
        self.assertEqual(model.index(1, 7).data(), "-")
        self.assertIsNone(model.index(1, 4).data())

    def test_column_count_and_labels(self):
        mw, model = make_model(rows=1)
        self.assertEqual(model.columnCount(), COLUMN_COUNT)
        self.assertEqual(model.headerData(0, Qt.Orientation.Horizontal), "Tag Name")
        self.assertEqual(model.headerData(4, Qt.Orientation.Horizontal), "Address (1-based)")


class TestTagTableModelFlags(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_readonly_columns(self):
        mw, model = make_model(rows=1)
        for col in READONLY_COLUMNS:
            flags = model.index(0, col).flags()
            self.assertFalse(flags & Qt.ItemFlag.ItemIsEditable, f"col {col}")

    def test_checkable_columns(self):
        mw, model = make_model(rows=1)
        for col in CHECK_COLUMNS:
            flags = model.index(0, col).flags()
            self.assertTrue(flags & Qt.ItemFlag.ItemIsUserCheckable, f"col {col}")
            self.assertFalse(flags & Qt.ItemFlag.ItemIsEditable, f"col {col}")

    def test_expression_only_for_calc(self):
        mw, model = make_model(rows=1)
        self.assertFalse(model.index(0, TAG_EXPRESSION_COLUMN).flags()
                         & Qt.ItemFlag.ItemIsEditable)
        mw.tag_store.record_at(0).mode = "Calc"
        model.refresh_row(0)
        self.assertTrue(model.index(0, TAG_EXPRESSION_COLUMN).flags()
                        & Qt.ItemFlag.ItemIsEditable)

    def test_calc_disables_columns(self):
        mw, model = make_model(rows=1)
        mw.tag_store.record_at(0).mode = "Calc"
        model.refresh_row(0)
        for col in (3, 4, 5, 6, 9, 13):
            index = model.index(0, col)
            flags = index.flags()
            self.assertFalse(flags & Qt.ItemFlag.ItemIsUserCheckable, f"col {col}")
            self.assertFalse(flags & Qt.ItemFlag.ItemIsEditable, f"col {col}")
            grey = index.data(Qt.ItemDataRole.ForegroundRole)
            self.assertIsNotNone(grey, f"col {col}")

    def test_header_rows_not_editable_or_selectable(self):
        mw, model = make_model(rows=1)
        model.insert_row(0, ("header", "Motors"))
        flags = model.index(0, 0).flags()
        self.assertFalse(flags & Qt.ItemFlag.ItemIsEditable)
        self.assertFalse(flags & Qt.ItemFlag.ItemIsSelectable)

    def test_bit_row_write_only_when_parent_writable(self):
        mw, model = make_model(rows=1)
        mw.tag_store.record_at(0).tag_type = "Coil"
        model.insert_row(1, ("bit", 0, 0))
        self.assertFalse(model.index(1, 9).flags() & Qt.ItemFlag.ItemIsEditable)
        mw.tag_store.record_at(0).tag_type = "Holding Register"
        model.refresh_row(0)
        self.assertTrue(model.index(1, 9).flags() & Qt.ItemFlag.ItemIsEditable)


class TestTagTableModelEdits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_set_data_name_writes_store_and_calls_hook(self):
        mw, model = make_model(rows=1)
        self.assertTrue(model.setData(model.index(0, 0), "Pump"))
        self.assertEqual(mw.tag_store.record_at(0).tag_name, "Pump")
        self.assertIn(("_tag_name_edited", 0, "Pump"), mw.calls)
        self.assertIn(("name_width", "T1", "Pump"), mw.calls)

    def test_set_data_name_revert_returns_false(self):
        mw, model = make_model(rows=1)
        mw_calls = mw.calls

        def reject(row, name):
            mw_calls.append(("_tag_name_edited", row, name))
            return False

        mw._tag_name_edited = reject
        self.assertFalse(model.setData(model.index(0, 0), "bad"))
        self.assertEqual(mw.tag_store.record_at(0).tag_name, "T1")

    def test_set_data_address_commits(self):
        mw, model = make_model(rows=1)
        self.assertTrue(model.setData(model.index(0, 4), 4096))
        self.assertEqual(mw.tag_store.record_at(0).address, 4096)
        self.assertIn(("_tag_address_committed", 0, 4096), mw.calls)

    def test_enabled_check_toggle(self):
        mw, model = make_model(rows=1)
        self.assertTrue(model.setData(model.index(0, 14), Qt.CheckState.Unchecked,
                                      Qt.ItemDataRole.CheckStateRole))
        self.assertFalse(mw.tag_store.record_at(0).enabled)
        self.assertIn(("_tag_enabled_toggled", 0, False), mw.calls)

    def test_scale_toggle_calls_hook_only(self):
        mw, model = make_model(rows=1)
        self.assertTrue(model.setData(model.index(0, 13), Qt.CheckState.Checked,
                                      Qt.ItemDataRole.CheckStateRole))
        self.assertIn(("_tag_scale_toggled", 0, True), mw.calls)

    def test_group_selection_delegates_to_hook(self):
        mw, model = make_model(rows=1)
        self.assertTrue(model.setData(model.index(0, 1), "Motors"))
        self.assertIn(("_tag_group_selected", 0, "Motors"), mw.calls)

    def test_mode_selection_writes_store_then_hook(self):
        mw, model = make_model(rows=1)
        self.assertTrue(model.setData(model.index(0, 2), "Calc"))
        self.assertEqual(mw.tag_store.record_at(0).mode, "Calc")
        self.assertIn(("_tag_mode_selected", 0, "Calc"), mw.calls)

    def test_comment_and_expression(self):
        mw, model = make_model(rows=1)
        mw.tag_store.record_at(0).mode = "Calc"
        self.assertTrue(model.setData(model.index(0, 10), "hello"))
        self.assertEqual(mw.tag_store.record_at(0).comment, "hello")
        self.assertTrue(model.setData(model.index(0, TAG_EXPRESSION_COLUMN), "P1+1"))
        self.assertEqual(mw.tag_store.record_at(0).expression, "P1+1")
        self.assertIn(("_tag_expression_edited", 0, "P1+1"), mw.calls)

    def test_bit_name_edit_updates_manager(self):
        mw, model = make_model(rows=1)
        model.insert_row(1, ("bit", 0, 2))
        self.assertTrue(model.setData(model.index(1, 0), "Fault"))
        self.assertEqual(mw.monitoring_manager.tag_bits[0]["2"], "Fault")

    def test_bit_write_cell_stores_without_firing(self):
        mw, model = make_model(rows=1)
        model.insert_row(1, ("bit", 0, 2))
        self.assertTrue(model.setData(model.index(1, 9), "1"))
        self.assertEqual(model.bit_cells[1]["write_value"], "1")
        self.assertNotIn(("_bit_write_enter",), [c[:1] for c in mw.calls])

    def test_device_selection(self):
        mw, model = make_model(rows=1)
        self.assertTrue(model.setData(model.index(0, 15), "Dev A"))
        self.assertEqual(mw.tag_store.record_at(0).device, "Dev A")
        self.assertIn(("_tag_device_selected", 0, "Dev A"), mw.calls)


class TestLiveCells(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_live_cell_updates_store(self):
        mw, model = make_model(rows=1)
        model.set_live_cell(0, 7, "123")
        model.set_live_cell(0, 8, "0x007B")
        model.set_live_cell(0, 11, "10:00:00")
        rec = mw.tag_store.record_at(0)
        self.assertEqual(rec.read_value, "123")
        self.assertEqual(rec.raw_hex, "0x007B")
        self.assertEqual(rec.timestamp, "10:00:00")

    def test_live_cell_ignores_editable_columns(self):
        mw, model = make_model(rows=1)
        model.set_live_cell(0, 10, "nope")
        self.assertEqual(mw.tag_store.record_at(0).comment, "")

    def test_alarm_state_roles(self):
        mw, model = make_model(rows=1)
        model.set_alarm(0, True)
        self.assertEqual(model.index(0, 7).data(Qt.ItemDataRole.BackgroundRole).name().upper(),
                         "#FFCDD2")
        model.set_alarm(0, False)
        self.assertIsNone(model.index(0, 7).data(Qt.ItemDataRole.BackgroundRole))

    def test_read_tooltip(self):
        mw, model = make_model(rows=1)
        model.set_read_tooltip(0, "Calculation error: bad ref")
        self.assertEqual(model.index(0, 7).data(Qt.ItemDataRole.ToolTipRole),
                         "Calculation error: bad ref")
        model.set_read_tooltip(0, "")
        self.assertIsNone(model.index(0, 7).data(Qt.ItemDataRole.ToolTipRole))

    def test_bit_row_live_cells(self):
        mw, model = make_model(rows=1)
        model.insert_row(1, ("bit", 0, 0))
        model.set_live_cell(1, 7, "True", bit_set=True)
        model.set_live_cell(1, 11, "10:00:00")
        self.assertEqual(model.index(1, 7).data(), "True")
        self.assertEqual(model.index(1, 11).data(), "10:00:00")
        self.assertEqual(model.index(1, 7).data(Qt.ItemDataRole.BackgroundRole).name().upper(),
                         "#2E7D32")

    def test_state_keys_shift_on_row_insert(self):
        mw, model = make_model(rows=2)
        model.alarm_rows.add(1)
        model.read_tooltips[1] = "err"
        model.insert_row(0, ("header", "Motors"))
        self.assertIn(2, model.alarm_rows)
        self.assertEqual(model.read_tooltips.get(2), "err")

    def test_state_keys_shift_on_row_remove(self):
        mw, model = make_model(rows=3)
        model.alarm_rows.add(2)
        model.remove_row(0)
        self.assertIn(1, model.alarm_rows)


class TestDelegateAndView(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _show_view(self, model, mw):
        view = TagTableView(model, mw)
        view.resize(1000, 300)
        view.show()
        view.activateWindow()
        view.setFocus()
        self.app.processEvents()
        return view

    def test_line_editor_for_name(self):
        mw, model = make_model(rows=1)
        delegate = TagCellDelegate(model)
        editor = delegate.createEditor(None, None, model.index(0, 0))
        self.assertIsInstance(editor, QLineEdit)
        self.assertEqual(editor.text(), "T1")

    def test_view_binds_model_and_tracks_editor(self):
        mw, model = make_model(rows=1)
        view = TagTableView(model, mw)
        self.assertEqual(view.model(), model)
        self.assertEqual(view.rowHeight(0), 30)
        self.assertIsNone(view.editor_index())
        delegate = view._delegate
        editor = delegate.createEditor(view.viewport(), None, model.index(0, 0))
        self.assertEqual(view.editor_index(), (0, 0))
        from PySide6.QtWidgets import QAbstractItemDelegate
        delegate.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)
        self.assertIsNone(view.editor_index())

    def test_set_model_data_combo_uses_data_payload(self):
        mw, model = make_model(rows=1)
        delegate = TagCellDelegate(model)
        editor = delegate.createEditor(None, None, model.index(0, 1))
        index = editor.findData("Motors")
        editor.setCurrentIndex(index)
        delegate.setModelData(editor, model, model.index(0, 1))
        self.assertIn(("_tag_group_selected", 0, "Motors"), mw.calls)

    def test_enabled_checkbox_uses_painted_center_hitbox(self):
        mw, model = make_model(rows=1)
        view = self._show_view(model, mw)
        try:
            index = model.index(0, 14)
            rect = view.visualRect(index)
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
            self.app.processEvents()
            self.assertFalse(mw.tag_store.record_at(0).enabled)
            left = rect.topLeft() + QPoint(8, rect.height() // 2)
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=left)
            self.app.processEvents()
            self.assertFalse(mw.tag_store.record_at(0).enabled)
        finally:
            view.close()
            self.app.processEvents()

    def test_scale_checkbox_uses_painted_center_hitbox(self):
        mw, model = make_model(rows=1)
        calls = []
        mw._tag_scale_toggled = lambda row, checked: calls.append((row, checked))
        view = self._show_view(model, mw)
        try:
            rect = view.visualRect(model.index(0, 13))
            QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
            self.app.processEvents()
            self.assertEqual(calls, [(0, True)])
        finally:
            view.close()
            self.app.processEvents()

    def test_tag_enter_commits_before_write_hook(self):
        mw, model = make_model(rows=1)
        mw.tag_store.record_at(0).write_value = "1"
        calls = []
        mw._tag_write_enter = lambda row: calls.append((row, mw.tag_store.record_at(0).write_value))
        view = self._show_view(model, mw)
        try:
            index = model.index(0, 9)
            view.setCurrentIndex(index)
            view.edit(index)
            self.app.processEvents()
            editor = QApplication.focusWidget()
            self.assertIsInstance(editor, _WriteLineEdit)
            editor.setText("2")
            QTest.keyClick(editor, Qt.Key.Key_Return)
            self.app.processEvents()
            self.assertEqual(calls, [(0, "2")])
            self.assertEqual(mw.tag_store.record_at(0).write_value, "2")
        finally:
            view.close()
            self.app.processEvents()

    def test_bit_enter_commits_before_write_hook(self):
        mw, model = make_model(rows=1)
        mw.tag_store.record_at(0).tag_type = "Holding Register"
        mw.tag_store.record_at(0).value_format = "Bool"
        model.insert_row(1, ("bit", 0, 0))
        calls = []
        mw._bit_write_enter = lambda row, text: calls.append((row, text))
        view = self._show_view(model, mw)
        try:
            index = model.index(1, 9)
            view.setCurrentIndex(index)
            view.edit(index)
            self.app.processEvents()
            editor = QApplication.focusWidget()
            self.assertIsInstance(editor, _WriteLineEdit)
            editor.setText("1")
            QTest.keyClick(editor, Qt.Key.Key_Return)
            self.app.processEvents()
            self.assertEqual(calls, [(1, "1")])
            self.assertEqual(model.bit_cells[1]["write_value"], "1")
        finally:
            view.close()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
