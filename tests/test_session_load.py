import copy
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_session_test_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui", "widgets")]

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from device_manager import DeviceManagerMixin
from gui.main_window import ModbusGUI


class SessionLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.old_env = {key: os.environ.get(key) for key in (
            "APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME", "XDG_CONFIG_HOME", "HOME",
        )}
        self.tempdir = tempfile.TemporaryDirectory()
        os.environ.update(
            APPDATA=self.tempdir.name,
            LOCALAPPDATA=self.tempdir.name,
            XDG_DATA_HOME=self.tempdir.name,
            XDG_CONFIG_HOME=self.tempdir.name,
            HOME=self.tempdir.name,
        )
        DeviceManagerMixin._devices_file_owner = None
        self.window = ModbusGUI()
        self.window._stop_monitoring()
        device = self.window.tag_devices[0]["name"]
        self.window._add_monitoring_tag(
            tag_name="Before",
            mode="Read",
            tag_type="Holding Register",
            address="10",
            count=1,
            value_format="U16",
            device=device,
        )
        self.window.address_table_widget.count_input.setValue(7)

    def tearDown(self):
        self.window._stop_monitoring()
        self.window.close()
        self.app.processEvents()
        self.tempdir.cleanup()
        for key, value in self.old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def load_data(self, data):
        path = os.path.join(self.tempdir.name, "session.mlsession")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(data, stream)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(path, "")), \
                patch.object(QMessageBox, "critical") as critical, \
                patch.object(QMessageBox, "warning") as warning, \
                patch.object(QMessageBox, "information") as information:
            self.window._load_session()
        return critical, warning, information

    def test_malformed_session_restores_the_previous_session(self):
        before = copy.deepcopy(self.window._build_session_data())
        data = {
            "version": 1,
            "devices": [],
            "tags": [1],
            "address_table": {"count": 99},
        }

        critical, warning, information = self.load_data(data)

        critical.assert_called_once()
        warning.assert_not_called()
        information.assert_not_called()
        after = copy.deepcopy(self.window._build_session_data())
        self.assertEqual(str(after["tags"][0]["Address"]), str(before["tags"][0]["Address"]))
        after["tags"][0]["Address"] = before["tags"][0]["Address"]
        self.assertEqual(after, before)

    def test_non_object_device_entries_are_rejected(self):
        before = copy.deepcopy(self.window._build_session_data())

        critical, warning, information = self.load_data({"version": 1, "devices": [None], "tags": []})

        critical.assert_called_once()
        warning.assert_not_called()
        information.assert_not_called()
        after = self.window._build_session_data()
        self.assertEqual(after["devices"], before["devices"])
        self.assertEqual(after["tags"][0]["Tag Name"], "Before")
        self.assertEqual(after["address_table"], before["address_table"])

    def test_valid_session_still_loads(self):
        data = copy.deepcopy(self.window._build_session_data())
        data["tags"][0]["Tag Name"] = "After"
        data["address_table"]["count"] = 12

        critical, warning, information = self.load_data(data)

        critical.assert_not_called()
        warning.assert_not_called()
        information.assert_called_once()
        self.assertEqual(self.window._build_session_data()["tags"][0]["Tag Name"], "After")
        self.assertEqual(self.window.address_table_widget.count_input.value(), 12)


if __name__ == "__main__":
    unittest.main()
