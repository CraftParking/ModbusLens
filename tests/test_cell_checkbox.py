import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parent.parent
_TMP = tempfile.mkdtemp(prefix="mbl_cell_checkbox_")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [str(_ROOT), str(_ROOT / "gui"), str(_ROOT / "gui" / "widgets"), str(_ROOT / "tests")]

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QMessageBox, QStyle, QStyleOptionViewItem, QWidget

import theme
from test_tags_table_model import make_model
from tags_table_view import CHECK_COLUMNS, TagCellDelegate
from widgets.overview_widget import DeviceCard
from widgets.trend_widget import AddPenDialog, DEFAULT_PEN_COLORS, MAX_PENS, TrendPen


def _center_rect(image):
    rect = QRect(0, 0, 16, 16)
    rect.moveCenter(image.rect().center())
    return rect.intersected(image.rect())


def _pixels(image, rect):
    return [image.pixelColor(x, y) for x in range(rect.left(), rect.right() + 1)
            for y in range(rect.top(), rect.bottom() + 1)]


class CellCheckboxRenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        for name in ("warning", "critical", "information"):
            setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))

    def setUp(self):
        self._palette = QPalette(self.app.palette())
        self._stylesheet = self.app.styleSheet()
        self._style = self.app.style().objectName()
        self._scheme = self.app.styleHints().colorScheme()

    def tearDown(self):
        self.app.setStyle(self._style)
        self.app.setPalette(self._palette)
        self.app.setStyleSheet(self._stylesheet)
        if hasattr(self.app.styleHints(), "setColorScheme"):
            self.app.styleHints().setColorScheme(self._scheme)
        self.app.processEvents()

    def _render_tags(self, delegate, model, host, column, checked, colors):
        mw = model._mw
        if column == 13:
            if checked:
                mw.monitoring_manager.tag_scaling[0] = {}
            else:
                mw.monitoring_manager.tag_scaling.pop(0, None)
        else:
            mw.tag_store.update(0, enabled=checked)
        index = model.index(0, column)
        option = QStyleOptionViewItem()
        option.widget = host
        option.rect = QRect(0, 0, 48, 32)
        delegate.initStyleOption(option, index)
        option.state |= QStyle.StateFlag.State_Enabled
        image = QImage(option.rect.size(), QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(colors["surface"]))
        painter = QPainter(image)
        delegate.paint(painter, option, index)
        painter.end()
        return image

    def _render_widget(self, widget, checked, colors):
        widget.setEnabled(True)
        widget.blockSignals(True)
        widget.setChecked(checked)
        widget.blockSignals(False)
        self.app.processEvents()
        image = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
        image.fill(QColor(colors["surface"]))
        painter = QPainter(image)
        try:
            widget.render(painter, QPoint(0, 0))
        finally:
            painter.end()
        return image

    def _assert_render_pair(self, label, colors, unchecked, checked):
        for state, image in ((False, unchecked), (True, checked)):
            with self.subTest(label=label, checked=state):
                rect = _center_rect(image)
                pixels = _pixels(image, rect)
                background = image.pixelColor(0, 0)
                self.assertTrue(
                    any(pixel != background for pixel in pixels),
                    f"{label} has no checkbox contrast",
                )
                expected_fill = QColor(colors["accent"] if state else colors["surface_alt"])
                expected_border = QColor(colors["accent"] if state else colors["text_secondary"])
                self.assertTrue(expected_fill in pixels, f"{label} fill {expected_fill.name()}")
                self.assertTrue(expected_border in pixels, f"{label} border {expected_border.name()}")
        rect = _center_rect(checked).intersected(_center_rect(unchecked))
        checked_pixels = _pixels(checked, rect)
        unchecked_pixels = _pixels(unchecked, rect)
        mark = QColor(colors["selection_text"])
        new_mark_pixels = sum(
            checked_pixel == mark and unchecked_pixel != mark
            for checked_pixel, unchecked_pixel in zip(checked_pixels, unchecked_pixels)
        )
        with self.subTest(label=label, check_mark=True):
            self.assertGreater(new_mark_pixels, 0, label)

    def test_cell_checkboxes_are_visible_and_use_theme_colors(self):
        from gui.main_window import ModbusGUI

        for mode in ("light", "dark"):
            theme.apply_theme(self.app, mode)
            colors = theme.get_colors(mode)
            host = QWidget()
            host.setPalette(self.app.palette())
            card = DeviceCard("device", colors, "")
            pens = [TrendPen(i, DEFAULT_PEN_COLORS[i]) for i in range(MAX_PENS)]
            dialog = AddPenDialog(pens, [], SimpleNamespace(_theme_mode=mode))
            win = ModbusGUI()
            win._c = colors
            win._theme_mode = mode
            for index in range(win.tab_widget.count()):
                if win.tab_widget.tabText(index) == "Address Table":
                    win.tab_widget.setCurrentIndex(index)
                    break
            address = win.address_table_widget
            address.function_combo.setCurrentText("Write Single Coil (5)")
            address.address_input.setValue(1)
            address.count_input.setValue(1)
            address.create_address_table()
            card.show()
            dialog.show()
            win.show()
            self.app.processEvents()
            try:
                for column in CHECK_COLUMNS:
                    mw, model = make_model(rows=1)
                    mw._colors = lambda colors=colors: colors
                    delegate = TagCellDelegate(model)
                    unchecked = self._render_tags(delegate, model, host, column, False, colors)
                    checked = self._render_tags(delegate, model, host, column, True, colors)
                    self._assert_render_pair(f"tags-{mode}-{column}", colors, unchecked, checked)
                widgets = {
                    "address": address.table.cellWidget(0, 1),
                    "overview": card.select_checkbox,
                    "trend": dialog._rows[0]["enabled"],
                }
                for name, widget in widgets.items():
                    unchecked = self._render_widget(widget, False, colors)
                    checked = self._render_widget(widget, True, colors)
                    self._assert_render_pair(f"{name}-{mode}", colors, unchecked, checked)
            finally:
                win.close()
                dialog.close()
                card.close()
                host.close()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
