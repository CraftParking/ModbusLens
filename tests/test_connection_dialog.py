"""Device Settings must actually open, and carry the per-connection polling fields.

Regression: the dialog read current.poll_interval_ms from the main window, which never
had that attribute, so clicking Device Settings raised AttributeError and nothing opened."""
import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_dialog_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui")]


class ConnectionDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication, QMessageBox
        for fn in ("warning", "critical", "information", "question"):
            setattr(QMessageBox, fn, staticmethod(lambda *a, **k: QMessageBox.Ok))
        import theme
        cls.app = QApplication.instance() or QApplication([])
        theme.apply_theme(cls.app, theme.resolve_mode(theme.load_saved_mode(), cls.app))
        from gui.main_window import ModbusGUI
        # This window must never own devices.json (it would save its test devices there and
        # leak them into other test classes); the app's own switch decides that in __init__.
        os.environ["MODBUSLENS_NO_DEVICE_FILE"] = "1"
        try:
            cls.win = ModbusGUI()
        finally:
            os.environ.pop("MODBUSLENS_NO_DEVICE_FILE", None)

    @classmethod
    def tearDownClass(cls):
        cls.win.close()

    def _open(self, device, edit=None):
        from PySide6.QtWidgets import QDialog
        import gui.main_window as mw
        seen = {}

        def fake_exec(dialog):
            seen["interval"] = dialog.poll_interval_input.value()
            seen["gap"] = dialog.min_gap_input.value()
            if edit:
                edit(dialog)
                return QDialog.Accepted
            return QDialog.Rejected

        original = mw.ConnectionSettingsDialog.exec
        mw.ConnectionSettingsDialog.exec = fake_exec
        try:
            self.win._show_connection_settings(device=device)
        finally:
            mw.ConnectionSettingsDialog.exec = original
        return seen

    def test_opens_and_shows_auto_for_unset_values(self):
        name = self.win.tag_devices[0]["name"]
        seen = self._open(name)
        self.assertEqual(seen, {"interval": -1, "gap": -1})  # -1 = Auto

    def test_shows_a_devices_saved_values_and_saves_edits(self):
        from device_links import normalize_connection
        self.assertTrue(self.win._add_device_record({
            "name": "Meter P", "unit": 9,
            "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": 5999,
                           "poll_interval_ms": 250, "min_gap_ms": 12}}))
        seen = self._open("Meter P")
        self.assertEqual(seen, {"interval": 250, "gap": 12})

        def edit(dialog):
            dialog.poll_interval_input.setValue(400)
            dialog.min_gap_input.setValue(-1)

        self._open("Meter P", edit)
        conn = normalize_connection(self.win._device("Meter P")["connection"])
        self.assertEqual((conn["poll_interval_ms"], conn["min_gap_ms"]), (400, None))
        # a different device is not affected by that edit
        other = normalize_connection(self.win.tag_devices[0]["connection"])
        self.assertNotEqual(other["poll_interval_ms"], 400)


if __name__ == "__main__":
    unittest.main()
