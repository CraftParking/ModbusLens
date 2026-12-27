import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_overview_card_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui", "widgets")]

from PySide6.QtWidgets import QApplication, QToolButton, QWidget

from widgets.overview_widget import DeviceCard, OverviewWidget


class FakeMainWindow(QWidget):
    def _colors(self):
        return {
            "heading": "#ffffff",
            "text": "#ffffff",
            "text_dim": "#aaaaaa",
            "text_secondary": "#aaaaaa",
            "border_light": "#333333",
            "accent": "#0078d7",
            "border": "#555555",
            "surface": "#222222",
        }

    def _get_groupbox_style(self):
        return ""

    def _get_button_style(self, small=False):
        return ""

    def _get_input_style(self):
        return ""

    def _start_monitoring(self):
        pass

    def _stop_monitoring(self):
        pass


class OverviewCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        colors = {
            "heading": "#ffffff",
            "text_dim": "#aaaaaa",
            "border_light": "#333333",
            "accent": "#0078d7",
            "border": "#555555",
            "surface": "#222222",
            "text": "#ffffff",
        }
        self.card = DeviceCard("device", colors, "")
        self.card.show()
        self.app.processEvents()

    def tearDown(self):
        self.card.close()
        self.app.processEvents()

    def test_menu_button_is_visible_and_keeps_its_actions(self):
        button = self.card.findChild(QToolButton)
        self.assertIsNotNone(button)
        self.assertGreaterEqual(button.width(), 32)
        self.assertGreaterEqual(button.height(), 32)
        self.assertIn("font-size: 24px", button.styleSheet())
        self.assertEqual(
            [action.text() for action in button.menu().actions()],
            ["Edit Device...", "Remove Device..."],
        )


class OverviewCardLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.main_window = FakeMainWindow()
        self.overview = OverviewWidget(self.main_window)
        self.overview.setParent(None)
        self.overview.resize(1500, 800)
        self.overview.show()
        self.app.processEvents()
        self.overview.empty_label.hide()
        colors = self.main_window._colors()
        self.overview.cards = {
            f"device-{index}": DeviceCard(f"device-{index}", colors, "")
            for index in range(7)
        }
        self.overview._layout_cards(list(self.overview.cards))
        self.app.processEvents()

    def tearDown(self):
        self.overview.timer.stop()
        self.overview.close()
        self.main_window.close()
        self.app.processEvents()

    def test_cards_share_available_width_and_keep_last_row_width_consistent(self):
        columns = self.overview._columns
        cards = list(self.overview.cards.values())
        first_row = cards[:columns]
        self.assertGreater(columns, 1)
        self.assertTrue(all(card.width() > DeviceCard.WIDTH for card in first_row))
        occupied_width = sum(card.width() for card in first_row)
        occupied_width += self.overview.grid.horizontalSpacing() * (columns - 1)
        self.assertAlmostEqual(occupied_width, self.overview.container.width(), delta=2)
        self.assertEqual(cards[-1].width(), first_row[0].width())


if __name__ == "__main__":
    unittest.main()
