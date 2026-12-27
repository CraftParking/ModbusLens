"""The datasheet links of an .mbmap map end up on the View Profile > Datasheet page."""
import os
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_sources_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui")]

import json

import mbmap


def _doc(sources):
    doc = {"mbmap": 2, "vendor": "Acme", "model": "X1", "address_base": 0,
           "registers": [{"name": "R", "area": "holding", "address": 1, "type": "uint16"}]}
    if sources is not None:
        doc["sources"] = sources
    return doc


class CleanSourcesTests(unittest.TestCase):
    def test_keeps_the_documented_fields(self):
        src = {"title": "EM530 protocol", "version": "1.3", "date": "2024-02-13",
               "url": "https://example.com/a.pdf", "note": "tables 4.1-4.24",
               "accessed": "2026-11-14", "sha256": "ab" * 32}
        self.assertEqual(mbmap.clean_sources(_doc([src])), [src])

    def test_only_http_links_survive(self):
        out = mbmap.clean_sources(_doc([
            {"title": "A", "url": "javascript:alert(1)"},
            {"title": "B", "url": "file:///C:/Windows/system.ini"},
            {"title": "C", "url": "HTTP://example.com/c"},
        ]))
        self.assertEqual([("url" in s, s["title"]) for s in out], [(False, "A"), (False, "B"), (True, "C")])

    def test_junk_is_skipped_not_fatal(self):
        self.assertEqual(mbmap.clean_sources(_doc(None)), [])
        self.assertEqual(mbmap.clean_sources(_doc("not a list")), [])
        self.assertEqual(mbmap.clean_sources(_doc([None, 5, "x", {}, {"title": "  "}, {"note": "n"}])), [])
        self.assertEqual(len(mbmap.clean_sources(_doc([{"title": str(i)} for i in range(50)]))), mbmap.MAX_SOURCES)

    def test_profile_carries_sources_and_round_trips_as_json(self):
        data = json.dumps(_doc([{"title": "T", "url": "https://example.com/t.pdf"}])).encode()
        profile, _ = mbmap.load_profile(data)
        self.assertEqual(profile["mbmap"]["sources"], [{"title": "T", "url": "https://example.com/t.pdf"}])
        self.assertEqual(json.loads(json.dumps(profile))["mbmap"]["sources"], profile["mbmap"]["sources"])


class DatasheetPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        import theme
        cls.app = QApplication.instance() or QApplication([])
        theme.apply_theme(cls.app, theme.resolve_mode(theme.load_saved_mode(), cls.app))

    def _dialog(self, profile):
        from widgets.device_profiles import CreateProfileDialog
        import theme
        colors = theme.get_colors("light")
        return CreateProfileDialog(colors, "", preset=profile, view_only=True,
                                   live_tag_names=set(), input_style="")

    def _texts(self, dialog):
        from PySide6.QtWidgets import QLabel, QPushButton
        page = dialog.stack.widget(2)
        return ([w.text() for w in page.findChildren(QLabel)],
                [w.text() for w in page.findChildren(QPushButton)])

    def test_page_lists_each_document_with_open_and_copy(self):
        data = json.dumps(_doc([
            {"title": "Doc one", "version": "2", "url": "https://example.com/1.pdf", "note": "tables 1-3"},
            {"title": "Doc two", "url": "https://example.com/2.pdf"},
        ])).encode()
        profile, _ = mbmap.load_profile(data)
        labels, buttons = self._texts(self._dialog(profile))
        joined = "\n".join(labels).replace(chr(0x200B), "")  # drop the invisible wrap points
        self.assertIn("Doc one", joined)
        self.assertIn("Doc two", joined)
        self.assertIn("https://example.com/1.pdf", joined)
        self.assertIn("tables 1-3", joined)
        self.assertEqual(buttons.count("Open datasheet"), 2)
        self.assertEqual(buttons.count("Copy link"), 2)

    def test_profile_without_sources_says_so(self):
        labels, buttons = self._texts(self._dialog({"name": "Hand made", "tags": []}))
        self.assertTrue(any("No datasheet is recorded" in t for t in labels))
        self.assertEqual(buttons, [])

    def test_long_url_can_wrap_and_copy_gives_the_original(self):
        from widgets import device_profiles as dp
        url = "https://library.example.com/d/3AXD50000027537?lang=en&rev=A"
        shown = dp._breakable(url, "/?&=_.-")
        self.assertNotEqual(shown, url)                      # has break points
        self.assertEqual(shown.replace(dp._ZWSP, ""), url)   # but nothing else changed
        self.assertEqual(dp._breakable("ab" * 32, step=16).replace(dp._ZWSP, ""), "ab" * 32)
        profile, _ = mbmap.load_profile(json.dumps(_doc([{"title": "T", "url": url}])).encode())
        from PySide6.QtWidgets import QScrollArea
        scroll = self._dialog(profile).stack.widget(2).findChild(QScrollArea)
        self.assertEqual(scroll.horizontalScrollBarPolicy().name, "ScrollBarAlwaysOff")

    def test_title_and_link_text_are_clickable_and_open_the_document(self):
        from unittest import mock
        from PySide6.QtWidgets import QLabel
        from widgets import device_profiles as dp
        url = "https://example.com/1.pdf"
        profile, _ = mbmap.load_profile(json.dumps(_doc([{"title": "Doc one", "url": url}])).encode())
        dialog = self._dialog(profile)
        links = [w for w in dialog.stack.widget(2).findChildren(QLabel) if "<a href=" in w.text()]
        self.assertEqual(len(links), 2)  # the title and the url line
        for label in links:
            self.assertTrue(label.textInteractionFlags() & dp.Qt.LinksAccessibleByMouse)
            self.assertIn(url, label.text())
            with mock.patch.object(dp.QDesktopServices, "openUrl") as opened:
                label.linkActivated.emit(url)
                opened.assert_called_once()

    def test_a_non_http_href_is_not_opened_even_if_a_label_emits_it(self):
        from unittest import mock
        from PySide6.QtWidgets import QLabel
        from widgets import device_profiles as dp
        profile, _ = mbmap.load_profile(json.dumps(_doc([{"title": "D", "url": "https://example.com/d.pdf"}])).encode())
        label = [w for w in self._dialog(profile).stack.widget(2).findChildren(QLabel) if "<a href=" in w.text()][0]
        with mock.patch.object(dp.QDesktopServices, "openUrl") as opened:
            label.linkActivated.emit("file:///C:/Windows/system.ini")
            opened.assert_not_called()

    def test_non_http_url_is_never_opened(self):
        from unittest import mock
        from widgets import device_profiles as dp
        with mock.patch.object(dp.QDesktopServices, "openUrl") as opened:
            dp.CreateProfileDialog._open_source_url("file:///C:/Windows/system.ini")
            dp.CreateProfileDialog._open_source_url("javascript:alert(1)")
            opened.assert_not_called()
            dp.CreateProfileDialog._open_source_url("https://example.com/x.pdf")
            opened.assert_called_once()


class EditKeepsProvenanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_editing_an_mbmap_profile_keeps_its_sources(self):
        from pathlib import Path
        from types import SimpleNamespace
        from unittest import mock
        from widgets import device_profiles as dp
        profile, _ = mbmap.load_profile(json.dumps(_doc([{"title": "T"}])).encode(), source_path="maps/a.mbmap.json")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x1.json"
            path.write_text(json.dumps(profile), encoding="utf-8")
            dialog = mock.Mock()
            dialog.exec.return_value = dp.QDialog.Accepted
            for getter in ("profile_name", "manufacturer", "device_type", "author"):
                getattr(dialog, getter).return_value = "X1"
            dialog.selected_tags.return_value = profile["tags"]
            panel = SimpleNamespace(
                _selected_profile=lambda: dict(profile, _path=path), parent_window=object(),
                _colors=dict, _button_style=str, _input_style=str,
                refresh_local_profiles=lambda **_: None)
            new_path = Path(folder) / "new.json"
            with mock.patch.object(dp, "CreateProfileDialog", return_value=dialog), \
                    mock.patch.object(dp, "_without_device_fields", return_value=[]), \
                    mock.patch.object(dp, "unique_profile_path", return_value=new_path):
                dp.DeviceProfilesPanel._edit_selected(panel)
            saved = json.loads(new_path.read_text(encoding="utf-8"))
        for key in ("source", "source_file", "mbmap"):
            self.assertEqual(saved.get(key), profile[key])


if __name__ == "__main__":
    unittest.main()
