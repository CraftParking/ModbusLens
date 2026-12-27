"""Tags table, model/view edition.

Replaces the QTableWidget that carried a live QWidget in every cell (~132 Qt objects
per tag) with a QTableView + QAbstractTableModel over the TagStore, plus a single
cell delegate that creates editors on demand. The display layout -- group header
rows, tag rows, inline bit-child rows -- is owned by the model as a flat list of
entries; the TagStore remains the only copy of the tag DATA.

The model talks to the main window through a small set of hooks (attributes and
methods documented on ModbusGUI) instead of reaching into widget internals:

  Attributes read:  tag_store, monitoring_manager (tag_groups, tag_bits,
                    group_header_rows, tag_bit_rows, expanded_bit_tags),
                    tag_group_names, collapsed_groups, tag_address_one_based
  Methods called:   _colors(), _get_input_style(), _tag_device_entries(),
                    _tag_row_qualifies_for_bit_expansion(row),
                    _tag_count_editor_bounds(row),
                    _toggle_tag_group_collapsed(key), _move_tag_row(src, dst),
                    _on_tag_row_header_clicked(row), _remove_monitoring_tag(),
                    _copy_tag_rows(rows), _update_tag_name_column_width(),
                    and one hook per user edit (see TagTableModel.setData)
"""

from PySide6.QtCore import Signal, Qt, QAbstractTableModel, QModelIndex, QEvent
from PySide6.QtGui import QBrush, QColor, QFont, QPalette, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QAbstractItemDelegate, QAbstractItemView, QComboBox, QFrame, QHeaderView,
    QLineEdit, QSpinBox, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QTableView,
)

from modbus_meta import MULTI_WORD_FORMATS
from theme import apply_dropdown_delegate, cell_checkbox_rect, paint_cell_checkbox
from wheel_guard import install_wheel_guard
from widgets.tag_devices import ADD_DEVICE_SENTINEL, TAG_DEVICE_COLUMN, TAG_EXPRESSION_COLUMN

COLUMN_COUNT = 17
COLUMN_LABELS = [
    "Tag Name", "Group", "Mode", "Type", "Address", "Count", "Format",
    "Read Value", "Raw (Hex)", "Write Value", "Comment", "Timestamp",
    "Engineering Value", "Scale", "Enabled", "Device", "Expression",
]

MODES = ["Read", "Write", "Calc"]
TAG_TYPES = ["Coil", "Discrete Input", "Holding Register", "Input Register"]
FORMATS = [
    "Bool", "U16", "S16", "U16_BSWAP", "S16_BSWAP",
    *MULTI_WORD_FORMATS,
    "Hex",
]

ADD_GROUP_SENTINEL = "+ Add Group..."
UNGROUPED_LABEL = "(Ungrouped)"

ALARM_BG = QColor("#FFCDD2")
ALARM_FG = QColor("#B71C1C")
BIT_SET_BG = QColor("#2E7D32")

READONLY_COLUMNS = (7, 8, 11, 12)
CALC_DISABLED_COLUMNS = (3, 4, 5, 6, 9)
TAG_EDITABLE_COLUMNS = (0, 1, 2, 3, 4, 5, 6, 9, 10, 15, TAG_EXPRESSION_COLUMN)
CHECK_COLUMNS = (13, 14)

PLACEHOLDER_ROLE = Qt.ItemDataRole.UserRole + 11
BORDER_COLOR_ROLE = Qt.ItemDataRole.UserRole + 12
GROUP_HEADER_ROLE = Qt.ItemDataRole.UserRole + 10

MODE_TOOLTIP = "Read: polled continuously. Write: value sent on demand. " \
    "Calc: an expression over other tags' values."
CALC_TOOLTIP = "Calculated tag: an expression over other tags' values, e.g. P1 + P2 + P3"
SCALE_TOOLTIP = "Enable engineering-unit scaling for this tag"
ENABLED_TOOLTIP = (
    "When unchecked, this tag is skipped by continuous polling (Tags monitoring's read "
    "cycle and the write-mode value refresh) without deleting the row. Manual actions "
    "(Write Selected, one-shot write via Enter) still work regardless of this."
)
EXPRESSION_TOOLTIP = (
    "Calculated tag expression: numbers, + - * / and ( ), and other tags' names.\n"
    "A plain name is a tag on this tag's device; [DEVICE NAME].TAG is another device's tag.\n"
    "Evaluated after every Tags poll cycle -- no extra bus traffic."
)
BIT_NAME_TOOLTIP = "e.g. Running, Ready, Fault, At Speed, Auto/Manual..."
BIT_WRITE_TOOLTIP = "Type 1/0 (or true/false) and press Enter to write just this bit"

DEFAULT_ROW_HEIGHT = 30


def default_format_for(tag_type):
    return "Bool" if tag_type in ("Coil", "Discrete Input") else "U16"


class TagTableModel(QAbstractTableModel):
    """The Tags table's data model: a flat display layout over the TagStore.

    Layout entries, one per display row:
      None                      -- a tag row rendering TagStore position i
      ("header", group_key)     -- a group header row ("" = Ungrouped)
      ("bit", parent_row, bit)  -- an inline bit-child row of an expanded Bool tag
    """

    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self._mw = main_window
        self._entries = []
        self._row_pos = []          # store position per display row (-1 for header/bit)
        self.bit_cells = {}         # bit-child row -> {"read_value","write_value","timestamp","read_set"}
        self.alarm_rows = set()     # tag rows whose Read Value is in alarm
        self.read_tooltips = {}     # tag row -> Read Value tooltip (calc errors)
        self.expression_tooltips = {}  # tag row -> Expression tooltip
        self.expression_errors = set()  # tag rows whose expression failed to compile
        self._editor_index = None   # (row, column) of the currently open cell editor
        self._tag_count = 0         # running count of tag rows (store positions 0..n-1)

    # ------------------------------------------------------------------ layout

    def insert_row(self, row, kind=None):
        """Open a new display row at `row`. `kind` is None for a tag row, or a
        ("header", group_key) / ("bit", parent_row, bit_index) entry."""
        appending_tag = kind is None and row == len(self._entries)
        self.beginInsertRows(QModelIndex(), row, row)
        self._entries.insert(row, kind)
        if kind is None:
            # Appending (the bulk import / rebuild path) never moves existing store
            # positions -- O(1). A mid-table tag insert shifts later ones, so recompute.
            pos = self._tag_count if appending_tag \
                else sum(1 for p in self._row_pos[:row] if p >= 0)
            self._row_pos.insert(row, pos)
            self._tag_count += 1
            if not appending_tag:
                self._recompute_positions()
        else:
            self._row_pos.insert(row, -1)
        self._shift_state_keys_from(row, +1)
        self.endInsertRows()

    def remove_row(self, row):
        was_tag = self._entries[row] is None
        self.beginRemoveRows(QModelIndex(), row, row)
        del self._entries[row]
        del self._row_pos[row]
        if was_tag:
            self._tag_count -= 1
            self._recompute_positions()
        self._drop_state_key(row)
        self._shift_state_keys_from(row + 1, -1)
        if self._editor_index and self._editor_index[0] == row:
            self._editor_index = None
        self.endRemoveRows()

    def reset_layout(self):
        self.beginResetModel()
        self._entries.clear()
        self._row_pos.clear()
        self._tag_count = 0
        self.bit_cells.clear()
        self.alarm_rows.clear()
        self.read_tooltips.clear()
        self.expression_tooltips.clear()
        self.expression_errors.clear()
        self._editor_index = None
        self.endResetModel()

    def _recompute_positions(self):
        pos = 0
        for i, entry in enumerate(self._entries):
            if entry is None:
                self._row_pos[i] = pos
                pos += 1
            else:
                self._row_pos[i] = -1

    def _shift_state_keys_from(self, row, delta):
        """Keep the per-row display state keyed by the same row indices the layout
        just shifted (mirrors MonitoringManager.handle_row_inserted/handle_row_removed)."""
        self.alarm_rows = {(r + delta if r >= row else r) for r in self.alarm_rows}
        for mapping in (self.read_tooltips, self.expression_tooltips, self.bit_cells):
            shifted = {(r + delta if r >= row else r): v for r, v in mapping.items()}
            mapping.clear()
            mapping.update(shifted)
        self.expression_errors = {(r + delta if r >= row else r) for r in self.expression_errors}

    def _drop_state_key(self, row):
        self.alarm_rows.discard(row)
        self.expression_errors.discard(row)
        self.read_tooltips.pop(row, None)
        self.expression_tooltips.pop(row, None)
        self.bit_cells.pop(row, None)

    def kind(self, row):
        if 0 <= row < len(self._entries):
            entry = self._entries[row]
            if entry is None:
                return "tag"
            return "header" if entry[0] == "header" else "bit"
        return None

    def is_header_row(self, row):
        return self.kind(row) == "header"

    def is_bit_row(self, row):
        return self.kind(row) == "bit"

    def header_group(self, row):
        entry = self._entries[row]
        return entry[1] if entry and entry[0] == "header" else None

    def bit_info(self, row):
        entry = self._entries[row]
        return {"parent_row": entry[1], "bit_index": entry[2]} if entry and entry[0] == "bit" else None

    def pos_of_row(self, row):
        return self._row_pos[row]

    def row_of_pos(self, pos):
        return self._row_pos.index(pos)

    def tag_rows(self):
        return [r for r, p in enumerate(self._row_pos) if p >= 0]

    def record(self, row):
        return self._mw.tag_store.record_at(self._row_pos[row])

    def row_enabled(self, row):
        entry = self._entries[row]
        if entry is None:
            return self.record(row).enabled
        if entry[0] == "bit":
            return self._mw.tag_store.record_at(self._row_pos[entry[1]]).enabled
        return True

    # ------------------------------------------------- live display state

    def set_live_cell(self, row, column, text, bit_set=None):
        """A poll/calc result arrives for one display cell. Tag-row cells are
        written into the store record; bit-child cells into the model's own
        ephemeral cell dict. Emits dataChanged for exactly this cell."""
        kind = self.kind(row)
        if kind == "bit":
            cells = self.bit_cells.setdefault(
                row, {"read_value": "", "write_value": "", "timestamp": "", "read_set": False})
            if column == 7:
                cells["read_value"] = text
                if bit_set is not None:
                    cells["read_set"] = bit_set
            elif column == 9:
                cells["write_value"] = text
            elif column == 11:
                cells["timestamp"] = text
            else:
                return
        elif kind == "tag":
            field = {7: "read_value", 8: "raw_hex", 9: "write_value", 11: "timestamp",
                     12: "engineering_value"}.get(column)
            if field is None:
                return
            self._mw.tag_store.update(self._row_pos[row], **{field: text})
        else:
            return
        self.refresh_cell(row, column)

    def set_alarm(self, row, in_alarm):
        if in_alarm:
            self.alarm_rows.add(row)
        else:
            self.alarm_rows.discard(row)
        self.refresh_cell(row, 7)

    def set_read_tooltip(self, row, text):
        if text:
            self.read_tooltips[row] = text
        else:
            self.read_tooltips.pop(row, None)
        self.refresh_cell(row, 7)

    def set_expression_tooltip(self, row, text, is_error=False):
        if text:
            self.expression_tooltips[row] = text
        else:
            self.expression_tooltips.pop(row, None)
        if is_error:
            self.expression_errors.add(row)
        else:
            self.expression_errors.discard(row)
        self.refresh_cell(row, TAG_EXPRESSION_COLUMN)

    def editor_active(self, row, column):
        """True while the user is editing exactly this cell -- live updates must
        not stomp on a value being typed (same rule the old code applied via
        the read_value QLineEdit's hasFocus())."""
        return self._editor_index == (row, column)

    # ------------------------------------------------------------- refresh

    def refresh_cell(self, row, column):
        self.dataChanged.emit(self.index(row, column), self.index(row, column))

    def refresh_row(self, row):
        self.dataChanged.emit(self.index(row, 0), self.index(row, COLUMN_COUNT - 1))

    def refresh_enabled_row(self, row):
        self.refresh_row(row)
        for bit_row, entry in enumerate(self._entries):
            if entry and entry[0] == "bit" and entry[1] == row:
                self.refresh_row(bit_row)

    def refresh_all(self):
        if self._entries:
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(self._entries) - 1, COLUMN_COUNT - 1))

    def refresh_vertical_headers(self):
        if self._entries:
            self.headerDataChanged.emit(Qt.Orientation.Vertical, 0, len(self._entries) - 1)

    # ------------------------------------------------------------ Qt model

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._entries)

    def columnCount(self, parent=QModelIndex()):
        return COLUMN_COUNT

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal:
            if role == Qt.ItemDataRole.DisplayRole and 0 <= section < COLUMN_COUNT:
                if section == 4:
                    one_based = getattr(self._mw, "tag_address_one_based", True)
                    return f"Address ({'1-based' if one_based else '0-based'})"
                return COLUMN_LABELS[section]
            if role == Qt.ItemDataRole.ToolTipRole and section == 4:
                return ("1-based: address 1 is sent as protocol offset 0.\n"
                        "0-based: address 0 is sent as protocol offset 0.")
            return None
        if orientation == Qt.Orientation.Vertical and role == Qt.ItemDataRole.DisplayRole \
                and 0 <= section < len(self._entries):
            mgr = self._mw.monitoring_manager
            if section in mgr.tag_bit_rows:
                return "\u21b3"
            if self._mw._tag_row_qualifies_for_bit_expansion(section):
                arrow = "\u25bc" if section in mgr.expanded_bit_tags else "\u25b6"
                return f"{arrow} {section + 1}"
            return str(section + 1)
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row, column = index.row(), index.column()
        entry = self._entries[row]

        if entry and entry[0] == "header":
            return self._header_row_data(row, entry[1], role)

        if entry and entry[0] == "bit":
            return self._bit_row_data(row, entry, column, role)

        rec = self.record(row)
        return self._tag_row_data(rec, row, column, role)

    def _header_row_data(self, row, group_key, role):
        if role == Qt.ItemDataRole.DisplayRole:
            mgr = self._mw.monitoring_manager
            tag_count = sum(1 for g in mgr.tag_groups.values() if g == group_key)
            arrow = "\u25b6" if group_key in self._mw.collapsed_groups else "\u25bc"
            plural = "" if tag_count == 1 else "s"
            display_name = group_key or UNGROUPED_LABEL
            return f"{arrow}  {display_name}  ({tag_count} tag{plural})"
        if role == Qt.ItemDataRole.FontRole:
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.ItemDataRole.ForegroundRole:
            return QColor(self._mw._colors().get("text", "#000"))
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        if role == GROUP_HEADER_ROLE:
            return group_key
        return None

    def _bit_row_data(self, row, entry, column, role):
        parent_row, bit_index = entry[1], entry[2]
        mgr = self._mw.monitoring_manager
        cells = self.bit_cells.get(row, {})
        parent = self._mw.tag_store.record_at(self._row_pos[parent_row])
        writable = parent.tag_type == "Holding Register"

        if role == Qt.ItemDataRole.DisplayRole:
            if column == 0:
                return mgr.tag_bits.get(parent_row, {}).get(str(bit_index), "")
            if column == 7:
                return cells.get("read_value", "-")
            if column == 9:
                return cells.get("write_value", "") if writable else None
            if column == 11:
                return cells.get("timestamp", "")
            return None
        if role == Qt.ItemDataRole.EditRole:
            if column == 0:
                return mgr.tag_bits.get(parent_row, {}).get(str(bit_index), "")
            if column == 9:
                return cells.get("write_value", "")
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == 0:
                return BIT_NAME_TOOLTIP
            if column == 9 and writable:
                return BIT_WRITE_TOOLTIP
            return None
        if role == PLACEHOLDER_ROLE and column == 0:
            return f"Bit {bit_index}"
        if role == Qt.ItemDataRole.FontRole and not parent.enabled:
            font = QFont()
            font.setStrikeOut(True)
            return font
        if role == Qt.ItemDataRole.ForegroundRole and not parent.enabled:
            colors = self._mw._colors()
            return QColor(colors.get("text_disabled", colors.get("disabled_text", "#888888")))
        if role == Qt.ItemDataRole.BackgroundRole and column == 7 and cells.get("read_set"):
            return BIT_SET_BG
        return None

    def _tag_row_data(self, rec, row, column, role):
        is_calc = rec.mode == "Calc"

        if role == Qt.ItemDataRole.DisplayRole:
            if column in CHECK_COLUMNS:
                return None
            if column == 1:
                return rec.group or ""
            return {
                0: rec.tag_name,
                2: rec.mode,
                3: rec.tag_type,
                4: int(rec.address),
                5: int(rec.count),
                6: rec.value_format or default_format_for(rec.tag_type),
                7: rec.read_value,
                8: rec.raw_hex,
                9: rec.write_value,
                10: rec.comment,
                11: rec.timestamp,
                12: rec.engineering_value,
                TAG_DEVICE_COLUMN: rec.device or "",
                TAG_EXPRESSION_COLUMN: rec.expression,
            }.get(column)
        if role == Qt.ItemDataRole.EditRole:
            if column == 1:
                return rec.group or ""
            if column in CHECK_COLUMNS:
                return None
            if column == 4:
                return int(rec.address)
            if column == 5:
                return int(rec.count)
            return {
                0: rec.tag_name,
                2: rec.mode,
                3: rec.tag_type,
                6: rec.value_format or default_format_for(rec.tag_type),
                9: rec.write_value,
                10: rec.comment,
                TAG_DEVICE_COLUMN: rec.device or "",
                TAG_EXPRESSION_COLUMN: rec.expression,
            }.get(column)

        if role == Qt.ItemDataRole.CheckStateRole and column in CHECK_COLUMNS:
            if column == 13:
                if row in self._mw.monitoring_manager.tag_scaling:
                    return Qt.CheckState.Checked
                return Qt.CheckState.Unchecked
            return Qt.CheckState.Checked if rec.enabled else Qt.CheckState.Unchecked

        if role == Qt.ItemDataRole.ToolTipRole:
            if column == 2:
                return CALC_TOOLTIP if is_calc else MODE_TOOLTIP
            if column == 7:
                return self.read_tooltips.get(row) or None
            if column == 13:
                return None if is_calc else SCALE_TOOLTIP
            if column == 14:
                return ENABLED_TOOLTIP
            if column == TAG_EXPRESSION_COLUMN:
                if is_calc:
                    return self.expression_tooltips.get(row) or EXPRESSION_TOOLTIP
                return None
            return None

        if role == PLACEHOLDER_ROLE:
            if column == TAG_EXPRESSION_COLUMN:
                return "e.g. P1 + P2 + P3"
            return None

        if role == BORDER_COLOR_ROLE and column == TAG_EXPRESSION_COLUMN \
                and row in self.expression_errors:
            return QColor("#C62828")

        if role == Qt.ItemDataRole.ForegroundRole and not rec.enabled and column != 14:
            colors = self._mw._colors()
            return QColor(colors.get("text_disabled", colors.get("disabled_text", "#888888")))
        if role == Qt.ItemDataRole.ForegroundRole and is_calc \
                and (column in CALC_DISABLED_COLUMNS or column == 13):
            return QColor("#888888")

        if role == Qt.ItemDataRole.BackgroundRole and column == 7 and row in self.alarm_rows:
            return ALARM_BG
        if role == Qt.ItemDataRole.ForegroundRole and column == 7 and row in self.alarm_rows:
            return ALARM_FG
        if role == Qt.ItemDataRole.FontRole:
            font = None
            if column == 7 and row in self.alarm_rows:
                font = QFont()
                font.setBold(True)
            if not rec.enabled and column != 14:
                if font is None:
                    font = QFont()
                font.setStrikeOut(True)
            if font is not None:
                return font

        return None

    def flags(self, index):
        if not index.isValid():
            return Qt.ItemFlag.ItemIsEnabled
        row, column = index.row(), index.column()
        entry = self._entries[row]

        if entry and entry[0] == "header":
            return Qt.ItemFlag.ItemIsEnabled

        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

        # Monitoring locks the tag *configuration* columns (0-6) without disabling the
        # table itself -- Write Value edits stay available, same as the old
        # _set_tag_editor_enabled widget pass. Headers stay clickable (collapse/expand).
        locked = bool(getattr(self._mw, "_tag_config_locked", False))

        if entry and entry[0] == "bit":
            if column == 0 and not locked:
                return flags | Qt.ItemFlag.ItemIsEditable
            if column == 9:
                parent = self._mw.tag_store.record_at(self._row_pos[entry[1]])
                if parent.tag_type == "Holding Register":
                    return flags | Qt.ItemFlag.ItemIsEditable
            return flags

        rec = self.record(row)
        is_calc = rec.mode == "Calc"
        if column in CHECK_COLUMNS:
            if column == 13 and is_calc:
                return flags
            return flags | Qt.ItemFlag.ItemIsUserCheckable
        if column in READONLY_COLUMNS:
            return flags
        if column == TAG_EXPRESSION_COLUMN:
            return (flags | Qt.ItemFlag.ItemIsEditable) if is_calc else flags
        if is_calc and column in CALC_DISABLED_COLUMNS:
            return flags
        if column not in TAG_EDITABLE_COLUMNS:
            return flags
        if locked and column < 7:
            return flags
        return flags | Qt.ItemFlag.ItemIsEditable

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid():
            return False
        row, column = index.row(), index.column()
        entry = self._entries[row]

        if entry and entry[0] == "header":
            return False

        if entry and entry[0] == "bit":
            parent_row, bit_index = entry[1], entry[2]
            if column == 0:
                name = str(value or "").strip()
                names = self._mw.monitoring_manager.tag_bits.setdefault(parent_row, {})
                if name:
                    names[str(bit_index)] = name
                else:
                    names.pop(str(bit_index), None)
                    if not names:
                        self._mw.monitoring_manager.tag_bits.pop(parent_row, None)
                self._mw._bit_name_edited(row, name)
                self.refresh_cell(row, 0)
                return True
            if column == 9:
                cells = self.bit_cells.setdefault(
                    row, {"read_value": "", "write_value": "", "timestamp": "", "read_set": False})
                cells["write_value"] = str(value or "")
                self.refresh_cell(row, 9)
                return True
            return False

        pos = self._row_pos[row]
        store = self._mw.tag_store

        if role == Qt.ItemDataRole.CheckStateRole:
            checked = value in (Qt.CheckState.Checked, True, 2)
            if column == 14:
                store.update(pos, enabled=checked)
                self.refresh_enabled_row(row)
                self._mw._tag_enabled_toggled(row, checked)
                return True
            if column == 13:
                self._mw._tag_scale_toggled(row, checked)
                self.refresh_cell(row, 13)
                return True
            return False

        if role not in (Qt.ItemDataRole.EditRole, Qt.ItemDataRole.DisplayRole):
            return False

        value = "" if value is None else value

        if column == 0:
            if not self._mw._tag_name_edited(row, str(value)):
                return False
            old_name = store.record_at(pos).tag_name
            store.update(pos, tag_name=str(value))
            self.refresh_cell(row, 0)
            self._mw._note_tag_name_changed(old_name, str(value))
            return True
        if column == 1:
            self._mw._tag_group_selected(row, value)
            return True
        if column == 2:
            store.update(pos, mode=str(value))
            self.refresh_row(row)
            self._mw._tag_mode_selected(row, str(value))
            return True
        if column == 3:
            store.update(pos, tag_type=str(value))
            self.refresh_row(row)
            self._mw._tag_type_selected(row, str(value))
            return True
        if column == 4:
            store.update(pos, address=int(value))
            self.refresh_cell(row, 4)
            self._mw._tag_address_committed(row, int(value))
            return True
        if column == 5:
            store.update(pos, count=int(value))
            self.refresh_cell(row, 5)
            self._mw._tag_count_committed(row, int(value))
            return True
        if column == 6:
            store.update(pos, value_format=str(value))
            self.refresh_row(row)
            self._mw._tag_format_selected(row, str(value))
            return True
        if column == 9:
            store.update(pos, write_value=str(value))
            self.refresh_cell(row, 9)
            return True
        if column == 10:
            store.update(pos, comment=str(value))
            self.refresh_cell(row, 10)
            return True
        if column == TAG_DEVICE_COLUMN:
            if value != ADD_DEVICE_SENTINEL:
                store.update(pos, device=value or None)
                self.refresh_cell(row, TAG_DEVICE_COLUMN)
            self._mw._tag_device_selected(row, value)
            return True
        if column == TAG_EXPRESSION_COLUMN:
            store.update(pos, expression=str(value))
            self.refresh_cell(row, TAG_EXPRESSION_COLUMN)
            self._mw._tag_expression_edited(row, str(value))
            return True
        return False


class _WriteLineEdit(QLineEdit):
    """A QLineEdit that announces Enter explicitly: a one-shot write must fire on
    Enter only, never on a focus-out commit (the default delegate commits both)."""
    enter_pressed = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.enter_pressed.emit()
        super().keyPressEvent(event)


class TagCellDelegate(QStyledItemDelegate):
    """One delegate for the whole Tags table: creates a QLineEdit/QComboBox/QSpinBox
    editor on demand for the editable cells, centers the Scale/Enabled checkboxes,
    paints the expression-error border, and reports the open editor back to the
    model so live poll updates skip the cell the user is typing in."""

    def __init__(self, model, parent=None):
        super().__init__(parent)
        self._model = model
        self._editor_index = None

    def createEditor(self, parent, option, index):
        self._editor_index = (index.row(), index.column())
        self._model._editor_index = self._editor_index
        column = index.column()
        mw = self._model._mw

        if column in (1, 2, 3, 6, TAG_DEVICE_COLUMN):
            editor = QComboBox(parent)
            editor.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            if column == 1:
                editor.addItem(UNGROUPED_LABEL, "")
                for name in mw.tag_group_names:
                    editor.addItem(name, name)
                editor.addItem(ADD_GROUP_SENTINEL, ADD_GROUP_SENTINEL)
            elif column == TAG_DEVICE_COLUMN:
                for text, data in mw._tag_device_entries():
                    editor.addItem(text, data)
            else:
                items = MODES if column == 2 else TAG_TYPES if column == 3 else FORMATS
                editor.addItems(items)
                if column == 2:
                    editor.setItemData(2, CALC_TOOLTIP, Qt.ItemDataRole.ToolTipRole)
            current = index.data(Qt.ItemDataRole.EditRole)
            if column in (1, TAG_DEVICE_COLUMN):
                pos = editor.findData(current)
                editor.setCurrentIndex(pos if pos >= 0 else 0)
            else:
                pos = editor.findText(current if current is not None else "")
                if column == 6 and pos < 0 and current:
                    editor.addItem(str(current))
                    pos = editor.count() - 1
                editor.setCurrentIndex(pos if pos >= 0 else 0)
            editor.setStyleSheet(mw._get_input_style())
            theme_mode = getattr(mw, "_theme_mode", None)
            if theme_mode is not None:
                apply_dropdown_delegate(editor, theme_mode)
            install_wheel_guard(editor)
            editor.currentIndexChanged.connect(
                lambda _i, ed=editor, idx=index: self._commit_and_close(ed, idx))
            return editor

        if column in (4, 5):
            editor = QSpinBox(parent)
            editor.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            if column == 4:
                one_based = getattr(mw, "tag_address_one_based", True)
                editor.setRange(1 if one_based else 0, 65536 if one_based else 65535)
            else:
                minimum, maximum, step = mw._tag_count_editor_bounds(index.row())
                editor.setRange(minimum, maximum)
                editor.setSingleStep(step)
            value = index.data(Qt.ItemDataRole.EditRole)
            editor.setValue(int(value) if value is not None else editor.minimum())
            editor.setStyleSheet(mw._get_input_style())
            install_wheel_guard(editor)
            editor.editingFinished.connect(
                lambda ed=editor, idx=index: self._commit_spin(ed, idx))
            return editor

        if column == 9:
            editor = _WriteLineEdit(parent)
            editor.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
            editor.setText(str(index.data(Qt.ItemDataRole.EditRole) or ""))
            editor.setStyleSheet(mw._get_input_style())
            self.enter_pressed = (editor, index)
            editor.enter_pressed.connect(lambda ed=editor, idx=index: self._enter_pressed(idx))
            return editor

        editor = QLineEdit(parent)
        editor.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        placeholder = index.data(PLACEHOLDER_ROLE)
        if placeholder:
            editor.setPlaceholderText(placeholder)
        editor.setText(str(index.data(Qt.ItemDataRole.EditRole) or ""))
        editor.setStyleSheet(mw._get_input_style())
        return editor

    def _commit_and_close(self, editor, index):
        self.commitData.emit(editor)
        self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def _commit_spin(self, editor, index):
        self.commitData.emit(editor)

    def _enter_pressed(self, index):
        editor = self._find_editor()
        model = self._model
        if editor is not None:
            self.setModelData(editor, model, index)
        row, column = index.row(), index.column()
        if column == 9:
            if model.kind(row) == "bit":
                cells = model.bit_cells.setdefault(
                    row, {"read_value": "", "write_value": "", "timestamp": "", "read_set": False})
                mw = model._mw
                mw._bit_write_enter(row, cells.get("write_value", ""))
            else:
                model._mw._tag_write_enter(row)
        if editor is not None:
            self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def _find_editor(self):
        widget = QApplication.focusWidget()
        return widget if isinstance(widget, _WriteLineEdit) else None

    def setEditorData(self, editor, index):
        # Editors were fully populated in createEditor; the default implementation
        # would clobber the combo's findData()-based selection with DisplayRole text.
        return

    def setModelData(self, editor, model, index):
        column = index.column()
        if isinstance(editor, QComboBox):
            if column in (1, TAG_DEVICE_COLUMN):
                model.setData(index, editor.currentData())
            else:
                model.setData(index, editor.currentText())
        elif isinstance(editor, QSpinBox):
            model.setData(index, editor.value())
        elif isinstance(editor, QLineEdit):
            model.setData(index, editor.text())

    def updateEditorGeometry(self, editor, option, index):
        editor.setGeometry(option.rect)

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.column() == 14 or self._model.row_enabled(index.row()):
            return
        if not option.state & QStyle.StateFlag.State_Selected:
            return
        colors = self._model._mw._colors()
        active = bool(option.state & QStyle.StateFlag.State_Active)
        option.palette.setCurrentColorGroup(
            QPalette.ColorGroup.Active if active else QPalette.ColorGroup.Inactive)
        key = "selection_text" if active else "selection_inactive_text"
        background_key = "selection_bg" if active else "selection_inactive_bg"
        color = QColor(colors.get(key, colors.get("selection_text", "#FFFFFF")))
        background = QColor(colors.get(background_key, colors.get("selection_bg", "#007ACC")))
        option.palette.setColor(QPalette.ColorRole.Highlight, background)
        option.backgroundBrush = QBrush(background)
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText,
                     QPalette.ColorRole.HighlightedText):
            option.palette.setColor(role, color)

    @staticmethod
    def _checkbox_rect(option):
        return cell_checkbox_rect(option.rect)

    def editorEvent(self, event, model, option, index):
        if index.column() in CHECK_COLUMNS and index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            if event.type() == QEvent.Type.MouseButtonRelease:
                if event.button() == Qt.MouseButton.LeftButton \
                        and self._checkbox_rect(option).contains(event.position().toPoint()):
                    checked = index.data(Qt.ItemDataRole.CheckStateRole)
                    state = Qt.CheckState.Unchecked if checked == Qt.CheckState.Checked \
                        else Qt.CheckState.Checked
                    return model.setData(index, state, Qt.ItemDataRole.CheckStateRole)
                return False
        return super().editorEvent(event, model, option, index)

    def paint(self, painter, option, index):
        if index.column() in CHECK_COLUMNS and index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            style = option.widget.style() if option.widget else QApplication.style()
            painter.save()
            style.drawPrimitive(
                QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, painter, option.widget)
            checkbox_enabled = bool(opt.state & QStyle.StateFlag.State_Enabled)
            if index.column() != 14:
                checkbox_enabled = checkbox_enabled and self._model.row_enabled(index.row())
            paint_cell_checkbox(
                painter, self._checkbox_rect(option), index.data(Qt.ItemDataRole.CheckStateRole),
                self._model._mw._colors(), checkbox_enabled,
            )
            painter.restore()
            return
        if index.column() == TAG_EXPRESSION_COLUMN:
            border = index.data(BORDER_COLOR_ROLE)
            if border is not None:
                super().paint(painter, option, index)
                painter.save()
                painter.setPen(border)
                painter.drawRect(option.rect.adjusted(0, 0, -1, -1))
                painter.restore()
                return
        super().paint(painter, option, index)


class TagTableView(QTableView):
    """QTableView for the Tags table: keeps the row-header drag-reorder, the
    Delete/Ctrl+C shortcuts, and the group-header click-to-collapse of the old
    QTableWidget -- with no per-cell widgets anywhere."""

    def __init__(self, model, main_window, parent=None):
        super().__init__(parent)
        self.main_window = main_window
        self.setModel(model)

        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
        )

        header = self.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionsMovable(True)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        vheader = self.verticalHeader()
        vheader.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        vheader.setDefaultSectionSize(DEFAULT_ROW_HEIGHT)
        vheader.setSectionsMovable(True)
        vheader.sectionMoved.connect(self._on_row_header_moved)
        vheader.sectionClicked.connect(
            lambda logical_index: main_window._on_tag_row_header_clicked(logical_index))

        self._drop_indicator = QFrame(self.viewport())
        self._drop_indicator.setStyleSheet(
            f"background-color: {main_window._colors()['accent']};")
        self._drop_indicator.setFixedHeight(2)
        self._drop_indicator.hide()
        vheader.installEventFilter(self)

        self._delete_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Delete), self)
        self._delete_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._delete_shortcut.activated.connect(main_window._remove_monitoring_tag)

        self._copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self)
        self._copy_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._copy_shortcut.activated.connect(
            lambda: main_window._copy_tag_rows(main_window._get_selected_tag_rows()))

        self.clicked.connect(self._on_index_clicked)

        delegate = TagCellDelegate(model, self)
        self.setItemDelegate(delegate)
        self._delegate = delegate
        delegate.closeEditor.connect(self._on_editor_closed)

    # --- editor tracking (the model's "don't stomp on a focused cell" rule) ---

    def editor_index(self):
        return self._delegate._editor_index

    def rowCount(self):
        """Compat with the call sites that used QTableWidget.rowCount(): the model
        owns the row count; the view just forwards."""
        return self.model().rowCount()

    def columnCount(self):
        return self.model().columnCount()

    def setCurrentCell(self, row, column):
        self.setCurrentIndex(self.model().index(row, column))

    def _on_editor_closed(self, editor, hint):
        self._delegate._editor_index = None
        self.model()._editor_index = None

    # --- group header rows: click anywhere on the spanned row toggles collapse ---

    def _on_index_clicked(self, index):
        model = self.model()
        if model.is_header_row(index.row()):
            group_key = model.header_group(index.row())
            if group_key is not None:
                self.main_window._toggle_tag_group_collapsed(group_key)

    # --- row-header drag reorder (ported from the old TagTableWidget) ---

    def eventFilter(self, watched, event):
        if watched is self.verticalHeader():
            if event.type() == QEvent.Type.MouseMove and event.buttons() & Qt.MouseButton.LeftButton:
                self._update_drop_indicator(event.position().toPoint().y())
            elif event.type() in (QEvent.Type.MouseButtonRelease, QEvent.Type.Leave):
                self._drop_indicator.hide()
        return super().eventFilter(watched, event)

    def _update_drop_indicator(self, header_y):
        row_count = self.model().rowCount()
        if row_count == 0:
            self._drop_indicator.hide()
            return
        row = self.rowAt(header_y)
        if row == -1:
            last_row = row_count - 1
            y = self.rowViewportPosition(last_row) + self.rowHeight(last_row)
        else:
            row_top = self.rowViewportPosition(row)
            row_bottom = row_top + self.rowHeight(row)
            y = row_bottom if (header_y - row_top) > (row_bottom - row_top) / 2 else row_top
        self._drop_indicator.setGeometry(0, max(0, y - 1), self.viewport().width(), 2)
        self._drop_indicator.show()
        self._drop_indicator.raise_()

    def _on_row_header_moved(self, logical_index, old_visual_index, new_visual_index):
        self._drop_indicator.hide()
        header = self.verticalHeader()
        header.blockSignals(True)
        try:
            header.moveSection(new_visual_index, old_visual_index)
        finally:
            header.blockSignals(False)
        self.main_window._move_tag_row(old_visual_index, new_visual_index)
