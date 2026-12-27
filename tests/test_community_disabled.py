import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_community_disabled_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui")]

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QToolTip
from PySide6.QtTest import QTest
import gui.widgets.device_profiles as device_profiles


class CommunityDisabledTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        QToolTip.hideText()
        self.panel = device_profiles.DeviceProfilesPanel()

    def tearDown(self):
        QToolTip.hideText()
        self.panel.close()

    def test_community_controls_are_greyed_out_with_development_tooltip(self):
        for button in (self.panel.community_btn, self.panel.share_btn):
            with self.subTest(button=button.text()):
                self.assertTrue(button.isEnabled())
                self.assertTrue(button.property("communityUnderDevelopment"))
                self.assertEqual(button.toolTip(), "Community is under development.")
                self.assertIn("#888", button.styleSheet())
                self.assertFalse(button.isCheckable())
        with patch.object(self.panel, "_selected_profile", return_value={"name": "Example"}):
            self.panel._update_button_states()
        self.assertTrue(self.panel.share_btn.property("communityUnderDevelopment"))
        self.assertTrue(self.panel.local_btn.isEnabled())
        self.assertTrue(self.panel.mbmap_btn.isEnabled())

    def test_community_hover_shows_development_tooltip(self):
        self.panel.show()
        self.app.processEvents()
        QTest.mouseMove(self.panel.community_btn, QPoint(10, 10))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not QToolTip.isVisible():
            self.app.processEvents()
            QTest.qWait(20)
        self.assertTrue(QToolTip.isVisible())
        self.assertEqual(QToolTip.text(), "Community is under development.")

    def test_community_mode_does_not_fetch_or_change_selection(self):
        with patch.object(self.panel, "_fetch_community_index") as fetch:
            self.panel.community_btn.click()
        fetch.assert_not_called()
        self.assertTrue(self.panel.local_btn.isChecked())
        self.assertFalse(self.panel.community_btn.isChecked())

    def test_community_network_entry_points_are_guarded(self):
        self.panel._community_profiles = [{"file": "example.json", "name": "Example"}]
        with patch.object(device_profiles, "_HttpFetchWorker") as worker:
            self.panel._fetch_community_index()
            self.panel._view_community_profile("example.json")
        worker.assert_not_called()

    def test_submission_credential_and_handlers_are_removed(self):
        for name in ("COMMUNITY_FORM_ENDPOINT", "COMMUNITY_FORM_API_KEY", "COMMUNITY_FORM_KEY_URL", "_live_form_key"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(device_profiles, name))
        for name in ("_with_community_key", "_post_submission", "_on_share_submitted", "_on_share_failed"):
            with self.subTest(name=name):
                self.assertFalse(hasattr(self.panel, name))
        self.assertFalse(Path(_ROOT, "community-form.json").exists())

    def test_existing_local_profiles_remain_listed(self):
        path = device_profiles.profiles_dir() / "existing.json"
        path.write_text(json.dumps({"name": "Existing", "source": "community", "tags": []}), encoding="utf-8")
        self.panel.refresh_local_profiles()
        profile = next(profile for profile in self.panel._profiles if profile["_path"] == path)
        self.assertEqual(profile["name"], "Existing")
        self.assertEqual(profile["source"], "community")

    def test_local_and_mbmap_remain_available(self):
        with patch.object(self.panel, "_fetch_mbmap_index") as fetch:
            self.panel._set_mode("mbmap")
        fetch.assert_called_once()
        self.assertTrue(self.panel.mbmap_btn.isChecked())
        self.assertTrue(self.panel.local_btn.isEnabled())
        self.assertTrue(self.panel.mbmap_btn.isEnabled())


if __name__ == "__main__":
    unittest.main()
