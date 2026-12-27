import os
import sys
import tempfile
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_TMP = tempfile.mkdtemp(prefix="mbl_disabled_rows_")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [str(_ROOT), str(_ROOT / "gui"), str(_ROOT / "gui" / "widgets"), str(_ROOT / "tests")]

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QStyle, QStyleFactory, QStyleOptionViewItem, QWidget

import theme
from test_tags_table_model import make_model
from tags_table_view import TagCellDelegate


def _use_theme(mw, mode):
    colors = theme.get_colors(mode)
    mw._theme_mode = mode
    mw._colors = lambda: colors
    return colors


def _pixels(image, rect):
    return [image.pixelColor(x, y) for x in range(rect.left(), rect.right() + 1)
            for y in range(rect.top(), rect.bottom() + 1)]


class _NoStrikeDelegate(TagCellDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        option.font.setStrikeOut(False)


class DisabledTagRowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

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

    def _assert_disabled_roles(self, model, row, column, colors):
        index = model.index(row, column)
        font = index.data(Qt.ItemDataRole.FontRole)
        foreground = index.data(Qt.ItemDataRole.ForegroundRole)
        self.assertIsNotNone(font)
        self.assertTrue(font.strikeOut())
        self.assertEqual(foreground, QColor(colors["text_disabled"]))

    def _assert_normal_roles(self, model, row, column):
        index = model.index(row, column)
        font = index.data(Qt.ItemDataRole.FontRole)
        if font is not None:
            self.assertFalse(font.strikeOut())
        self.assertIsNone(index.data(Qt.ItemDataRole.ForegroundRole))

    def test_disabled_and_enabled_roles_in_both_themes(self):
        for mode in ("light", "dark"):
            with self.subTest(mode=mode):
                mw, model = make_model(rows=1)
                colors = _use_theme(mw, mode)
                mw.tag_store.update(0, enabled=False)
                for column in (0, 7, 13):
                    self._assert_disabled_roles(model, 0, column, colors)
                self._assert_normal_roles(model, 0, 14)
                mw.tag_store.update(0, enabled=True)
                self._assert_normal_roles(model, 0, 0)
                self._assert_normal_roles(model, 0, 14)

    def test_toggling_refreshes_group_child_and_bit_rows_but_not_header(self):
        mw, model = make_model(rows=1)
        colors = _use_theme(mw, "dark")
        mw.tag_store.update(0, tag_type="Holding Register", value_format="Bool", mode="Write")
        model.insert_row(0, ("header", "Motors"))
        model.insert_row(2, ("bit", 1, 0))
        mw.monitoring_manager.tag_bit_rows[2] = {"parent_row": 1, "bit_index": 0}
        changes = []
        model.dataChanged.connect(
            lambda top_left, bottom_right, _roles: changes.append((top_left.row(), bottom_right.row()))
        )
        self.assertTrue(model.setData(
            model.index(1, 14), Qt.CheckState.Unchecked, Qt.ItemDataRole.CheckStateRole))
        self._assert_disabled_roles(model, 1, 0, colors)
        self._assert_disabled_roles(model, 2, 0, colors)
        self.assertIn((1, 1), changes)
        self.assertIn((2, 2), changes)
        self.assertNotIn((0, 0), changes)
        header_font = model.index(0, 0).data(Qt.ItemDataRole.FontRole)
        self.assertTrue(header_font.bold())
        self.assertFalse(header_font.strikeOut())
        self.assertEqual(
            model.index(0, 0).data(Qt.ItemDataRole.ForegroundRole),
            QColor(colors["text"]),
        )
        self.assertTrue(model.index(1, 9).flags() & Qt.ItemFlag.ItemIsEditable)
        self.assertTrue(model.index(2, 9).flags() & Qt.ItemFlag.ItemIsEditable)
        changes.clear()
        self.assertTrue(model.setData(
            model.index(1, 14), Qt.CheckState.Checked, Qt.ItemDataRole.CheckStateRole))
        self._assert_normal_roles(model, 1, 0)
        self._assert_normal_roles(model, 2, 0)
        self.assertIn((1, 1), changes)
        self.assertIn((2, 2), changes)

    def test_selected_disabled_rows_use_readable_selection_colors(self):
        for mode in ("light", "dark"):
            theme.apply_theme(self.app, mode)
            colors = theme.get_colors(mode)
            mw, model = make_model(rows=1)
            _use_theme(mw, mode)
            mw.tag_store.update(0, enabled=False)
            delegate = TagCellDelegate(model)
            host = QWidget()
            host.setPalette(self.app.palette())
            for active in (False, True):
                with self.subTest(mode=mode, active=active):
                    palette = QPalette(self.app.palette())
                    palette.setCurrentColorGroup(
                        QPalette.ColorGroup.Active if active else QPalette.ColorGroup.Inactive)
                    host.setPalette(palette)
                    option = QStyleOptionViewItem()
                    option.widget = host
                    option.rect = QRect(0, 0, 100, 30)
                    option.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected
                    if active:
                        option.state |= QStyle.StateFlag.State_Active
                    delegate.initStyleOption(option, model.index(0, 0))
                    key = "selection_text" if active else "selection_inactive_text"
                    expected = QColor(colors[key])
                    self.assertTrue(option.font.strikeOut())
                    self.assertEqual(option.palette.color(QPalette.ColorRole.Text), expected)
                    self.assertEqual(option.palette.color(QPalette.ColorRole.HighlightedText), expected)
                    background_key = "selection_bg" if active else "selection_inactive_bg"
                    self.assertEqual(
                        option.palette.color(QPalette.ColorRole.Highlight),
                        QColor(colors[background_key]),
                    )
                    self.assertEqual(option.backgroundBrush.color(), QColor(colors[background_key]))
            option = QStyleOptionViewItem()
            option.widget = host
            option.rect = QRect(0, 0, 100, 30)
            option.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected
            delegate.initStyleOption(option, model.index(0, 14))
            self.assertFalse(option.font.strikeOut())
            self.assertNotEqual(
                option.palette.color(QPalette.ColorRole.Text),
                QColor(colors["text_disabled"]),
            )
            host.close()

    def test_disabled_scale_is_dimmed_but_enabled_checkbox_stays_normal(self):
        for mode in ("light", "dark"):
            theme.apply_theme(self.app, mode)
            colors = theme.get_colors(mode)
            mw, model = make_model(rows=1)
            _use_theme(mw, mode)
            mw.tag_store.update(0, enabled=False)
            mw.monitoring_manager.tag_scaling[0] = {}
            delegate = TagCellDelegate(model)
            host = QWidget()
            host.setPalette(self.app.palette())
            for column in (13, 14):
                with self.subTest(mode=mode, column=column):
                    option = QStyleOptionViewItem()
                    option.widget = host
                    option.rect = QRect(0, 0, 48, 32)
                    delegate.initStyleOption(option, model.index(0, column))
                    option.state |= QStyle.StateFlag.State_Enabled
                    image = QImage(option.rect.size(), QImage.Format_ARGB32_Premultiplied)
                    image.fill(QColor(colors["surface"]))
                    painter = QPainter(image)
                    delegate.paint(painter, option, model.index(0, column))
                    painter.end()
                    pixels = _pixels(image, theme.cell_checkbox_rect(option.rect))
                    if column == 13:
                        self.assertIn(QColor(colors["disabled_selection"]), pixels)
                        self.assertIn(QColor(colors["text_disabled"]), pixels)
                        self.assertNotIn(QColor(colors["accent"]), pixels)
                    else:
                        self.assertIn(QColor(colors["surface_alt"]), pixels)
                        self.assertIn(QColor(colors["text_secondary"]), pixels)
            host.close()

    def test_windows_style_dark_theme_render(self):
        styles = {name.casefold(): name for name in QStyleFactory.keys()}
        style_name = styles.get("windowsvista") or styles.get("windows")
        if style_name is None:
            self.skipTest("No Windows QStyle is available")
        theme.apply_theme(self.app, "dark")
        self.app.setStyle(style_name)
        colors = theme.get_colors("dark")
        mw, model = make_model(rows=1)
        _use_theme(mw, "dark")
        mw.tag_store.update(0, enabled=False)
        host = QWidget()
        host.setPalette(self.app.palette())
        index = model.index(0, 0)

        def render(delegate, state):
            option = QStyleOptionViewItem()
            option.widget = host
            option.rect = QRect(0, 0, 160, 30)
            option.state = state
            image = QImage(option.rect.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(QColor(colors["surface"]))
            painter = QPainter(image)
            delegate.paint(painter, option, index)
            painter.end()
            return image

        delegate = TagCellDelegate(model)
        option = QStyleOptionViewItem()
        option.widget = host
        delegate.initStyleOption(option, index)
        self.assertTrue(option.font.strikeOut())
        self.assertEqual(
            index.data(Qt.ItemDataRole.ForegroundRole),
            QColor(colors["text_disabled"]),
        )
        normal = render(delegate, QStyle.StateFlag.State_Enabled)
        no_strike = render(_NoStrikeDelegate(model), QStyle.StateFlag.State_Enabled)
        differences = sum(
            normal.pixelColor(x, y) != no_strike.pixelColor(x, y)
            for x in range(normal.width()) for y in range(normal.height())
        )
        self.assertGreater(differences, 0)
        normal_pixels = _pixels(normal, normal.rect())
        self.assertIn(QColor(colors["text_disabled"]), normal_pixels)
        selected = render(
            delegate,
            QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_Active,
        )
        self.assertIn(QColor(colors["selection_text"]), _pixels(selected, selected.rect()))
        host.close()


if __name__ == "__main__":
    unittest.main()
