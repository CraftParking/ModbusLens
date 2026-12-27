import json
import os
import sys
import tempfile
import unittest
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_overlaps_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui", "widgets")]

from register_overlaps import find_register_overlaps, format_overlap_report


def _row(name, address, count=1, value_format="U16", area="Holding Register", device="Meter", **extra):
    row = {
        "Tag Name": name,
        "Type": area,
        "Address": address,
        "Count": count,
        "Format": value_format,
        "Device": device,
        "Bit Names": "",
        "Comment": "",
    }
    row.update(extra)
    return row


class RegisterOverlapTests(unittest.TestCase):
    def test_exact_duplicates_are_reported_with_device_area_range_and_formats(self):
        rows = [_row("A", 10), _row("B", 10, value_format="S16")]
        overlaps = find_register_overlaps(rows, one_based=True)
        self.assertEqual(len(overlaps), 1)
        overlap = overlaps[0]
        self.assertEqual(overlap["device"], "Meter")
        self.assertEqual(overlap["area"], "Holding Register")
        self.assertEqual((overlap["start"], overlap["end"]), (10, 10))
        self.assertEqual([tag["name"] for tag in overlap["tags"]], ["A", "B"])
        report = format_overlap_report(overlaps)
        self.assertIn("Meter", report)
        self.assertIn("Holding Register", report)
        self.assertIn("10", report)
        self.assertIn("U16", report)
        self.assertIn("S16", report)

    def test_partial_multi_register_overlap_is_reported(self):
        rows = [_row("Wide", 10, count=2, value_format="U32"), _row("Nested", 11)]
        overlaps = find_register_overlaps(rows, one_based=True)
        self.assertEqual(len(overlaps), 1)
        self.assertEqual((overlaps[0]["start"], overlaps[0]["end"]), (10, 11))
        self.assertEqual({tag["format"] for tag in overlaps[0]["tags"]}, {"U32", "U16"})

    def test_adjacent_ranges_do_not_overlap(self):
        rows = [_row("Wide", 10, count=2, value_format="U32"), _row("Next", 12)]
        self.assertEqual(find_register_overlaps(rows, one_based=True), [])

    def test_zero_and_one_based_addresses_normalize_to_the_same_protocol_range(self):
        zero_based = [_row("Wide", 0, count=2, value_format="U32"), _row("Nested", 1)]
        one_based = [_row("Wide", 1, count=2, value_format="U32"), _row("Nested", 2)]
        zero = find_register_overlaps(zero_based, one_based=False)
        one = find_register_overlaps(one_based, one_based=True)
        self.assertEqual(len(zero), 1)
        self.assertEqual(len(one), 1)
        self.assertEqual((zero[0]["start"], zero[0]["end"]), (0, 1))
        self.assertEqual((one[0]["start"], one[0]["end"]), (1, 2))
        self.assertEqual(zero[0]["protocol_start"], one[0]["protocol_start"])
        self.assertEqual(zero[0]["protocol_end"], one[0]["protocol_end"])

    def test_format_width_is_used_when_count_is_missing(self):
        rows = [_row("Wide", 5, value_format="F32"), _row("Nested", 6)]
        rows[0].pop("Count")
        overlaps = find_register_overlaps(rows, one_based=False)
        self.assertEqual(len(overlaps), 1)
        self.assertEqual((overlaps[0]["start"], overlaps[0]["end"]), (5, 6))

    def test_other_devices_and_register_areas_are_independent(self):
        rows = [
            _row("A", 10),
            _row("B", 10, device="Other"),
            _row("C", 10, area="Input Register"),
            _row("D", 10, area="Coil"),
        ]
        self.assertEqual(find_register_overlaps(rows), [])

    def test_bit_fields_sharing_one_register_are_intentional(self):
        rows = [
            _row("Ready", 10, value_format="Bool", **{"Bit Names": json.dumps({"0": "Ready"})}),
            _row("Fault", 10, value_format="Bool", **{"Bit Names": json.dumps({"1": "Fault"})}),
        ]
        self.assertEqual(find_register_overlaps(rows), [])

    def test_raw_register_and_its_bit_fields_are_intentional(self):
        rows = [
            _row("Status", 10, value_format="U16"),
            _row("Ready", 10, value_format="Bool", **{"Bit Names": json.dumps({"0": "Ready"})}),
            _row("Fault", 10, value_format="Bool", **{"Bit Names": json.dumps({"1": "Fault"})}),
        ]
        self.assertEqual(find_register_overlaps(rows), [])

    def test_duplicate_raw_registers_are_still_reported_when_bit_fields_exist(self):
        rows = [
            _row("Status A", 10),
            _row("Status B", 10),
            _row("Ready", 10, value_format="Bool", **{"Bit Names": json.dumps({"0": "Ready"})}),
        ]
        self.assertEqual(len(find_register_overlaps(rows)), 1)

    def test_format_suffix_bit_fields_share_the_raw_register_without_warning(self):
        rows = [
            _row("Status", 10, value_format="U16"),
            _row("Alarm A", 10, value_format="U16_BIT12_4"),
            _row("Alarm B", 10, value_format="U16_BIT8_4"),
        ]
        self.assertEqual(find_register_overlaps(rows), [])

    def test_duplicate_raw_registers_still_warn_with_format_suffix_bit_fields(self):
        rows = [
            _row("Status A", 10, value_format="U16"),
            _row("Status B", 10, value_format="U16"),
            _row("Alarm", 10, value_format="U16_BIT12_4"),
        ]
        self.assertEqual(len(find_register_overlaps(rows)), 1)

    def test_distinct_byte_orders_of_one_raw_range_are_intentional(self):
        rows = [
            _row("ABCD", 10, count=2, value_format="U32"),
            _row("CDAB", 10, count=2, value_format="U32_SWAP"),
            _row("BADC", 10, count=2, value_format="U32_BSWAP"),
            _row("DCBA", 10, count=2, value_format="U32_SWAP_BSWAP"),
        ]
        self.assertEqual(find_register_overlaps(rows), [])

    def test_duplicate_byte_order_formats_still_warn(self):
        rows = [
            _row("A", 10, count=2, value_format="U32_BSWAP"),
            _row("B", 10, count=2, value_format="U32_BSWAP"),
        ]
        self.assertEqual(len(find_register_overlaps(rows)), 1)

    def test_byte_order_alternatives_do_not_hide_an_unrelated_overlap(self):
        rows = [
            _row("ABCD", 10, count=2, value_format="U32"),
            _row("CDAB", 10, count=2, value_format="U32_SWAP"),
            _row("Nested", 11, value_format="U16"),
        ]
        self.assertEqual(len(find_register_overlaps(rows)), 1)

    def test_byte_order_format_width_is_used_for_partial_overlaps(self):
        rows = [
            _row("Wide", 10, count=2, value_format="U32_BSWAP"),
            _row("Nested", 11, value_format="U16"),
        ]
        overlaps = find_register_overlaps(rows)
        self.assertEqual(len(overlaps), 1)
        self.assertEqual((overlaps[0]["start"], overlaps[0]["end"]), (10, 11))

    def test_overlapping_order_alternative_groups_still_warn(self):
        rows = [
            _row("A ABCD", 10, count=2, value_format="U32"),
            _row("A CDAB", 10, count=2, value_format="U32_SWAP"),
            _row("B BADC", 11, count=2, value_format="U32_BSWAP"),
            _row("B DCBA", 11, count=2, value_format="U32_SWAP_BSWAP"),
        ]
        self.assertEqual(len(find_register_overlaps(rows)), 1)

    def test_quoted_bit_field_caveat_does_not_suppress_duplicate_warning(self):
        rows = [
            _row("A", 10, Comment="Not a Bit field: bits 0..0"),
            _row("B", 10, Comment='Quoted "Bit field: bits 0..0"'),
        ]
        self.assertEqual(len(find_register_overlaps(rows)), 1)

    def test_mbmap_declared_bit_fields_are_intentional(self):
        import mbmap
        doc = {
            "mbmap": 2,
            "vendor": "Acme",
            "model": "X1",
            "address_base": 0,
            "registers": [
                {"name": "Ready", "area": "holding", "address": 10, "type": "uint16", "bit": 0, "bits": 1},
                {"name": "Fault", "area": "holding", "address": 10, "type": "uint16", "bit": 1, "bits": 1},
            ],
        }
        profile, _ = mbmap.load_profile(json.dumps(doc).encode(), one_based=False)
        self.assertEqual(find_register_overlaps(profile["tags"], one_based=False, device="X1"), [])

    def test_mbmap_boolean_bit_group_does_not_warn(self):
        import mbmap
        doc = {
            "mbmap": 2,
            "vendor": "Acme",
            "model": "X1",
            "address_base": 0,
            "registers": [
                {"name": "Ready", "area": "holding", "address": 10, "type": "bool", "bit": 0},
                {"name": "Fault", "area": "holding", "address": 10, "type": "bool", "bit": 1},
            ],
        }
        profile, _ = mbmap.load_profile(json.dumps(doc).encode(), one_based=False)
        self.assertEqual(len(profile["tags"]), 1)
        self.assertEqual(find_register_overlaps(profile["tags"], one_based=False, device="X1"), [])

    def test_official_mbmap_examples_do_not_warn_for_implemented_formats(self):
        import mbmap
        directory = os.path.join(_ROOT, "tests", "fixtures", "mbmap", "official")
        for filename in sorted(os.listdir(directory)):
            if not filename.endswith(".mbmap.json"):
                continue
            with self.subTest(filename=filename):
                with open(os.path.join(directory, filename), "rb") as source:
                    profile, _skipped = mbmap.load_profile(source.read(), one_based=False)
                self.assertEqual(
                    find_register_overlaps(profile["tags"], one_based=False, device=profile["name"]),
                    [],
                )

    def test_malformed_formats_do_not_crash_or_hide_duplicate_warnings(self):
        rows = [
            _row("A", 10, value_format="U16_NOT_A_FORMAT"),
            _row("B", 10, value_format="U16_NOT_A_FORMAT"),
        ]
        self.assertEqual(len(find_register_overlaps(rows)), 1)


class ImportConfirmationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _dialog(self, on_apply=None, on_download=None):
        from widgets.device_profiles import CreateProfileDialog
        profile = {"name": "X1", "tags": [_row("A", 10), _row("B", 10)]}
        return CreateProfileDialog({}, "", preset=profile, view_only=True, live_tag_names=set(),
                                   input_style="", on_apply=on_apply, on_download=on_download)

    def test_apply_cancel_does_not_import(self):
        from widgets import device_profiles as dp
        callback = mock.Mock(return_value=set())
        dialog = self._dialog(on_apply=callback)
        with mock.patch.object(dp, "confirm_register_overlaps", return_value=False) as confirm:
            dialog._on_apply_clicked()
        confirm.assert_called_once()
        callback.assert_not_called()

    def test_apply_continue_imports_selected_rows(self):
        from widgets import device_profiles as dp
        callback = mock.Mock(return_value=set())
        dialog = self._dialog(on_apply=callback)
        with mock.patch.object(dp, "confirm_register_overlaps", return_value=True):
            dialog._on_apply_clicked()
        callback.assert_called_once()
        self.assertEqual(len(callback.call_args.args[0]), 2)

    def test_apply_cancel_checks_included_scale_factor_dependencies(self):
        from widgets import device_profiles as dp
        from widgets.device_profiles import CreateProfileDialog
        profile = {"name": "X1", "tags": [
            _row("Value", 10, **{"Scale Factor": "Exponent"}),
            _row("Exponent", 10),
            _row("Other", 11),
        ]}
        callback = mock.Mock(return_value=set())
        dialog = CreateProfileDialog(
            {}, "", preset=profile, view_only=True, live_tag_names=set(),
            input_style="", on_apply=callback,
        )
        for checkbox, tag in dialog._tag_checkboxes:
            if tag["Tag Name"] in ("Exponent", "Other"):
                checkbox.setChecked(False)
        with mock.patch.object(dp, "confirm_register_overlaps", return_value=False) as confirm:
            dialog._on_apply_clicked()
        rows = confirm.call_args.args[1]
        self.assertEqual({row["Tag Name"] for row in rows}, {"Value", "Exponent"})
        callback.assert_not_called()
        dialog.close()

    def test_download_cancel_does_not_save_or_disable_button(self):
        from widgets import device_profiles as dp
        callback = mock.Mock()
        dialog = self._dialog(on_download=callback)
        with mock.patch.object(dp, "confirm_register_overlaps", return_value=False):
            dialog._on_download_clicked()
        callback.assert_not_called()
        self.assertTrue(dialog.download_btn.isEnabled())
        self.assertEqual(dialog.download_btn.text(), "Download")

    def test_download_continue_saves_and_disables_button(self):
        from widgets import device_profiles as dp
        callback = mock.Mock()
        dialog = self._dialog(on_download=callback)
        with mock.patch.object(dp, "confirm_register_overlaps", return_value=True):
            dialog._on_download_clicked()
        callback.assert_called_once()
        self.assertFalse(dialog.download_btn.isEnabled())
        self.assertEqual(dialog.download_btn.text(), "Downloaded")

    def test_direct_mbmap_import_cancel_does_not_save(self):
        from widgets import device_profiles as dp
        profile = {"name": "X1", "tags": [_row("A", 10), _row("B", 10)]}
        panel = mock.Mock()
        panel._tag_addresses_one_based.return_value = True
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "overlap.mbmap.json")
            with open(source, "wb"):
                pass
            with mock.patch.object(dp.QFileDialog, "getOpenFileName", return_value=(source, "")), \
                    mock.patch.object(dp.mbmap, "load_profile", return_value=(profile, [])) as load, \
                    mock.patch.object(dp, "confirm_register_overlaps", return_value=False) as confirm, \
                    mock.patch.object(dp.QMessageBox, "warning") as warning:
                dp.DeviceProfilesPanel._import_mbmap_file(panel)
        load.assert_called_once()
        confirm.assert_called_once()
        warning.assert_not_called()
        panel._save_mbmap_profile.assert_not_called()
        panel._mbmap_log_summary.assert_not_called()

    def test_direct_mbmap_import_continue_saves(self):
        from widgets import device_profiles as dp
        profile = {"name": "X1", "tags": [_row("A", 10), _row("B", 10)]}
        panel = mock.Mock()
        panel._tag_addresses_one_based.return_value = True
        with tempfile.TemporaryDirectory() as directory:
            source = os.path.join(directory, "overlap.mbmap.json")
            with open(source, "wb"):
                pass
            with mock.patch.object(dp.QFileDialog, "getOpenFileName", return_value=(source, "")), \
                    mock.patch.object(dp.mbmap, "load_profile", return_value=(profile, [])) as load, \
                    mock.patch.object(dp, "confirm_register_overlaps", return_value=True) as confirm, \
                    mock.patch.object(dp.QMessageBox, "warning") as warning:
                dp.DeviceProfilesPanel._import_mbmap_file(panel)
        load.assert_called_once()
        confirm.assert_called_once()
        warning.assert_not_called()
        panel._save_mbmap_profile.assert_called_once_with(profile)
        panel._mbmap_log_summary.assert_called_once_with(profile, [])

    def test_overview_add_from_profile_cancel_does_not_add_device(self):
        from widgets import device_profiles as dp
        from widgets import overview_widget as ow
        profile = {"name": "X1", "tags": [_row("A", 10), _row("B", 10)]}
        device = {"name": "New meter", "unit": 1, "connection": {}, "profile": "X1"}
        dialog = mock.Mock()
        dialog.exec.return_value = ow.QDialog.Accepted
        dialog.result_device.return_value = (device, profile["tags"])
        panel = mock.Mock()
        panel.mw.tag_devices = []
        panel.mw._legacy_connection.return_value = {}
        panel.mw.tag_address_one_based = True
        with mock.patch.object(dp, "list_profiles", return_value=[profile]), \
                mock.patch.object(ow, "AddFromProfileDialog", return_value=dialog), \
                mock.patch.object(ow, "confirm_register_overlaps", return_value=False):
            ow.OverviewWidget._add_from_profile(panel)
        panel.mw._add_tag_device.assert_not_called()
        panel.mw._import_additional_tag_rows.assert_not_called()
        panel.refresh.assert_not_called()

    def test_overview_add_from_profile_continue_adds_device_and_tags(self):
        from widgets import device_profiles as dp
        from widgets import overview_widget as ow
        profile = {"name": "X1", "tags": [_row("A", 10), _row("B", 10)]}
        device = {"name": "New meter", "unit": 1, "connection": {}, "profile": "X1"}
        dialog = mock.Mock()
        dialog.exec.return_value = ow.QDialog.Accepted
        dialog.result_device.return_value = (device, profile["tags"])
        panel = mock.Mock()
        panel.mw.tag_devices = []
        panel.mw._legacy_connection.return_value = {}
        panel.mw.tag_address_one_based = True
        panel.mw._import_additional_tag_rows.return_value = (2, 0)
        with mock.patch.object(dp, "list_profiles", return_value=[profile]), \
                mock.patch.object(ow, "AddFromProfileDialog", return_value=dialog), \
                mock.patch.object(ow, "confirm_register_overlaps", return_value=True):
            ow.OverviewWidget._add_from_profile(panel)
        panel.mw._add_tag_device.assert_called_once_with(device)
        panel.mw._import_additional_tag_rows.assert_called_once_with(profile["tags"], device="New meter")
        panel.refresh.assert_called_once()


class WarningDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _overlaps(self):
        return find_register_overlaps([_row("A", 10), _row("B", 10)])

    def _answer(self, answer, seen):
        from PySide6.QtWidgets import QPushButton

        def answer_box(box):
            seen["details"] = box.detailedText()
            buttons = {button.text(): button for button in box.findChildren(QPushButton)}
            seen["buttons"] = sorted(buttons)
            seen["default"] = box.defaultButton().text()
            buttons[answer].click()
            return 0

        return answer_box

    def test_continue_button_returns_true_and_report_is_in_details(self):
        from PySide6.QtWidgets import QMessageBox
        from register_overlaps import show_overlap_warning
        seen = {}
        with mock.patch.object(QMessageBox, "exec", new=self._answer("Continue", seen)):
            self.assertTrue(show_overlap_warning(None, self._overlaps()))
        self.assertEqual(seen["default"], "Cancel")
        self.assertIn("Show Details...", seen["buttons"])
        self.assertIn("Meter", seen["details"])
        self.assertIn("U16", seen["details"])

    def test_cancel_button_returns_false(self):
        from PySide6.QtWidgets import QMessageBox
        from register_overlaps import show_overlap_warning
        seen = {}
        with mock.patch.object(QMessageBox, "exec", new=self._answer("Cancel", seen)):
            self.assertFalse(show_overlap_warning(None, self._overlaps()))

    def test_no_overlaps_does_not_open_a_warning(self):
        from register_overlaps import confirm_register_overlaps
        with mock.patch("register_overlaps.show_overlap_warning") as warning:
            self.assertTrue(confirm_register_overlaps(None, [_row("A", 10), _row("B", 11)]))
        warning.assert_not_called()


if __name__ == "__main__":
    unittest.main()
