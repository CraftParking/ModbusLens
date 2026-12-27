import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_mbmap_decode_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "gui", "widgets")]

import mbmap
from modbus_meta import format_word_width, raw_bit_pattern

FIXTURES = Path(__file__).parent / "fixtures" / "mbmap" / "official"


def _load(name):
    path = FIXTURES / name
    doc = json.loads(path.read_text(encoding="utf-8"))
    profile, skipped = mbmap.load_profile(path.read_bytes(), one_based=False, source_path=str(path))
    return doc, profile, skipped


def _rows(profile):
    return {row["Tag Name"]: row for row in profile["tags"]}


def _decode(registers, value_format):
    from gui.main_window import ModbusGUI
    return ModbusGUI._decode_register_values(None, registers, value_format)


class MbmapFormatTests(unittest.TestCase):
    def test_all_four_orders_match_the_data_decoder(self):
        from diagnostics.data_decoder import bytes_to_registers
        cases = [
            ("ABCD", "U32", "0A0B0C0D"),
            ("CDAB", "U32_SWAP", "0C0D0A0B"),
            ("BADC", "U32_BSWAP", "0B0A0D0C"),
            ("DCBA", "U32_SWAP_BSWAP", "0D0C0B0A"),
        ]
        for order, value_format, wire_hex in cases:
            with self.subTest(order=order):
                wire = bytes.fromhex(wire_hex)
                client_registers = bytes_to_registers(wire, "ABCD")
                decoder_registers = bytes_to_registers(wire, order)
                expected = _decode(decoder_registers, "U32")
                self.assertEqual(expected, [0x0A0B0C0D])
                self.assertEqual(_decode(client_registers, value_format), expected)

    def test_byte_swap_write_round_trip_uses_wire_order(self):
        from gui.main_window import ModbusGUI
        value = 0x0A0B0C0D
        registers = ModbusGUI._parse_register_values(None, str(value), "U32_SWAP_BSWAP", 2)
        self.assertEqual(registers, [0x0D0C, 0x0B0A])
        self.assertEqual(_decode(registers, "U32_SWAP_BSWAP"), [value])

    def test_raw_bit_view_uses_decoded_byte_and_word_order_but_keeps_the_whole_value(self):
        raw, width = raw_bit_pattern([0x0D0C, 0x0B0A], "U32_SWAP_BSWAP_BIT4_8")
        self.assertEqual(raw, 0x0A0B0C0D)
        self.assertEqual(width, 32)
        self.assertEqual(format_word_width("U32_SWAP_BSWAP_BIT4_8"), 2)

    def test_invalid_bit_field_is_rejected(self):
        with self.assertRaises(ValueError):
            _decode([0xFFFF], "U16_BIT15_2")

    def test_trend_accepts_imported_bit_field_and_byte_swap_formats(self):
        from widgets.trend_widget import TrendWidget
        tags = [
            {"name": "Field", "type": "Holding Register", "format": "U16_BIT12_4"},
            {"name": "Swapped", "type": "Input Register", "format": "F32_SWAP_BSWAP"},
            {"name": "Text", "type": "Holding Register", "format": "Hex"},
        ]
        trend = SimpleNamespace(parent_window=SimpleNamespace(_get_monitoring_tags=lambda: tags))
        eligible = TrendWidget._get_eligible_tags(trend)
        self.assertEqual([tag["name"] for tag in eligible], ["Field", "Swapped", "Text"])


class OfficialExampleTests(unittest.TestCase):
    def test_official_examples_no_longer_report_implemented_transforms_as_caveats(self):
        for path in sorted(FIXTURES.glob("*.mbmap.json")):
            with self.subTest(path=path.name):
                _, profile, _ = _load(path.name)
                caveats = profile["mbmap"]["caveats"]
                self.assertNotIn("bit field", caveats)
                self.assertNotIn("scale_factor", caveats)
                self.assertNotIn("byte-swapped", caveats)

    def test_official_reference_values_cover_word_order_signed_and_float_values(self):
        _, profile, _ = _load("reference-values.mbmap.json")
        rows = _rows(profile)
        self.assertEqual(rows["Serial prefix"]["Format"], "U32_SWAP")
        self.assertEqual(_decode([0x0002, 0x0001], rows["Serial prefix"]["Format"]), [0x00010002])
        self.assertEqual(_decode([0x8000], rows["Signed"]["Format"]), [-32768])
        self.assertEqual(_decode([0x3FC0, 0x0000], rows["Float"]["Format"]), [1.5])

    def test_official_all_types_cover_signed_and_unsigned_64_bit_word_order(self):
        _, profile, _ = _load("all-types.mbmap.json")
        rows = _rows(profile)
        self.assertEqual(rows["i64"]["Format"], "S64_SWAP")
        self.assertEqual(rows["u64"]["Format"], "U64_SWAP")
        self.assertEqual(rows["f64"]["Format"], "F64_SWAP")
        self.assertEqual(_decode([0xFFFE, 0xFFFF, 0xFFFF, 0xFFFF], rows["i64"]["Format"]), [-2])
        self.assertEqual(
            _decode([0x0002, 0x0001, 0x0000, 0x0000], rows["u64"]["Format"]),
            [0x0000000000010002],
        )

    def test_official_em100_little_word_order_decodes_low_word_first(self):
        _, profile, _ = _load("em-100.mbmap.json")
        row = _rows(profile)["Active energy"]
        self.assertEqual(row["Format"], "U32_SWAP")
        self.assertEqual(_decode([0x0002, 0x0001], row["Format"]), [0x00010002])

    def test_official_all_features_per_register_byte_override(self):
        _, profile, _ = _load("all-features.mbmap.json")
        row = _rows(profile)["Swapped"]
        self.assertEqual(row["Format"], "F32_SWAP_BSWAP")
        value = 1.5
        canonical = [0x3FC0, 0x0000]
        wire = [((word & 0xFF) << 8) | (word >> 8) for word in reversed(canonical)]
        self.assertEqual(_decode(wire, row["Format"]), [value])

    def test_official_bit_fields_decode_and_preserve_raw_bit_view(self):
        _, profile, _ = _load("bit-fields.mbmap.json")
        rows = _rows(profile)
        self.assertEqual(rows["Word"]["Format"], "U16")
        self.assertEqual(rows["Alarm A"]["Format"], "U16_BIT12_4")
        self.assertEqual(rows["Alarm B"]["Format"], "U16_BIT8_4")
        self.assertEqual(rows["Low nibble"]["Format"], "U16_BIT0_4")
        self.assertEqual(rows["Whole"]["Format"], "U16_BIT0_16")
        self.assertEqual(_decode([0xABCD], rows["Alarm A"]["Format"]), [0xA])
        self.assertEqual(_decode([0xABCD], rows["Alarm B"]["Format"]), [0xB])
        self.assertEqual(_decode([0x00AF], rows["Low nibble"]["Format"]), [0xF])
        self.assertEqual(_decode([0xFFFF], rows["Whole"]["Format"]), [0xFFFF])
        self.assertEqual(raw_bit_pattern([0xABCD], rows["Alarm A"]["Format"]), (0xABCD, 16))

    def test_official_scale_factor_map_references_the_exponent_register(self):
        _, profile, _ = _load("scale-factors.mbmap.json")
        rows = _rows(profile)
        for name, exponent in (("AC power", "W_SF"), ("Energy", "WH_SF"), ("Frequency", "Hz_SF")):
            with self.subTest(name=name):
                self.assertEqual(rows[name]["Scale Factor"], exponent)
                self.assertTrue(rows[name]["Scale Enabled"])

    def test_invalid_boolean_bit_does_not_leave_an_empty_tag(self):
        doc = {
            "mbmap": 2,
            "vendor": "Test",
            "model": "Invalid",
            "registers": [
                {"name": "Bad", "area": "holding", "address": 0, "type": "bool", "bit": 16},
            ],
        }
        profile, skipped = mbmap.load_profile(json.dumps(doc).encode(), one_based=False)
        self.assertEqual(profile["tags"], [])
        self.assertEqual(len(skipped), 1)

    def test_invalid_bit_fields_and_scale_factor_references_are_skipped(self):
        base = {
            "mbmap": 2,
            "vendor": "Test",
            "model": "Invalid",
            "registers": [
                {"name": "Value", "area": "holding", "address": 0, "type": "uint16", "scale_factor": "Exponent"},
                {"name": "Exponent", "area": "holding", "address": 1, "type": "int16"},
            ],
        }
        cases = []
        for mutate in (
            lambda doc: doc["registers"][0].update(bit=15, bits=2),
            lambda doc: doc["registers"][0].update(bits=4),
            lambda doc: doc["registers"][0].update(scale_factor="Missing"),
            lambda doc: (doc["registers"][0].update(scale_factor="Exponent"),
                         doc["registers"][1].update(bits=4, bit=0)),
            lambda doc: doc["registers"][1].update(type="float32"),
            lambda doc: doc["registers"][1].update(address=-1),
            lambda doc: doc["registers"][1].update(scale_factor="Value"),
        ):
            doc = copy.deepcopy(base)
            mutate(doc)
            cases.append(doc)
        for doc in cases:
            with self.subTest(registers=doc["registers"]):
                _, skipped = mbmap.load_profile(json.dumps(doc).encode(), one_based=False)
                self.assertTrue(any(item.startswith("Value:") for item in skipped))


class MbmapGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication, QMessageBox
        import theme
        cls.app = QApplication.instance() or QApplication([])
        theme.apply_theme(cls.app, theme.resolve_mode(theme.load_saved_mode(), cls.app))
        QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
        for name in ("warning", "critical", "information"):
            setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.Ok))
        from gui.main_window import ModbusGUI
        cls.win = ModbusGUI()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.app.processEvents()

    def setUp(self):
        self.win._apply_imported_tag_rows([])
        self.win.monitoring_manager.tag_scaling.clear()
        if hasattr(self.win.monitoring_manager, "tag_raw_numbers"):
            self.win.monitoring_manager.tag_raw_numbers.clear()

    def _tags(self):
        return {tag["name"]: tag for tag in self.win._get_monitoring_tags()}

    def test_official_bit_field_addresses_survive_import_and_raw_hex_is_unchanged(self):
        _, profile, _ = _load("bit-fields.mbmap.json")
        self.win._apply_imported_tag_rows(profile["tags"])
        tags = self._tags()
        for name in ("Word", "Alarm A", "Alarm B"):
            self.assertEqual(tags[name]["address"], 100)
        manager = self.win.monitoring_manager
        self.assertEqual(manager.format_monitoring_value(tags["Alarm A"], [0xABCD]), "10")
        self.assertEqual(manager.format_monitoring_value(tags["Alarm B"], [0xABCD]), "11")
        self.assertEqual(manager.format_raw_hex(tags["Alarm A"], [0xABCD]), "0xABCD")

    def test_scale_factor_uses_the_live_exponent_and_fixed_scale_and_offset(self):
        doc, profile, _ = _load("scale-factors.mbmap.json")
        for reg in doc["registers"]:
            if reg["name"] == "AC power":
                reg["scale"] = 0.1
                reg["offset"] = 5
        profile, _ = mbmap.load_profile(json.dumps(doc).encode(), one_based=False)
        self.win._apply_imported_tag_rows(profile["tags"])
        tags = self._tags()
        tag = tags["AC power"]
        manager = self.win.monitoring_manager
        row = next(row for row in self.win._build_tag_export_rows() if row["Tag Name"] == "AC power")
        self.assertEqual(row["Scale Factor"], "W_SF")
        config = manager.tag_scaling[tag["row"]]
        self.assertEqual(config["scale_factor"], "W_SF")
        key = (tag.get("device", ""), "W_SF")
        manager.tag_raw_numbers[key] = -2.0
        self.assertEqual(manager.compute_engineering_value(tag, [123]), "5.123")
        manager.tag_raw_numbers[key] = -1.0
        self.assertEqual(manager.compute_engineering_value(tag, [123]), "6.23")
        manager.tag_raw_numbers[key] = -32768.0
        self.assertEqual(manager.compute_engineering_value(tag, [123]), "")
        manager.tag_raw_numbers.pop(key)
        self.assertEqual(manager.compute_engineering_value(tag, [123]), "")

    def test_scale_factor_dependencies_are_polled_even_when_exponent_row_is_disabled(self):
        _, profile, _ = _load("scale-factors.mbmap.json")
        self.win._apply_imported_tag_rows(profile["tags"])
        tags = self.win._get_monitoring_tags()
        by_name = {tag["name"]: tag for tag in tags}
        exponent = by_name["W_SF"]
        for name in ("W_SF", "WH_SF", "Energy"):
            self.win.tag_store.update(
                self.win._tag_model.pos_of_row(by_name[name]["row"]), enabled=False
            )
        tags = self.win._get_monitoring_tags()
        required = self.win.monitoring_manager._scale_factor_dependency_rows(tags)
        self.assertIn(exponent["row"], required)
        self.assertNotIn(by_name["WH_SF"]["row"], required)

    def test_poll_launcher_receives_only_required_disabled_dependencies(self):
        _, profile, _ = _load("scale-factors.mbmap.json")
        self.win._apply_imported_tag_rows(profile["tags"])
        tags = self.win._get_monitoring_tags()
        by_name = {tag["name"]: tag for tag in tags}
        for name in ("W_SF", "WH_SF", "Energy"):
            self.win.tag_store.update(
                self.win._tag_model.pos_of_row(by_name[name]["row"]), enabled=False
            )
        tags = self.win._get_monitoring_tags()
        for tag in tags:
            tag["client"] = object()
            tag["link"] = "link"
        manager = self.win.monitoring_manager
        original_timer = self.win.monitoring_timer
        original_link_poll = manager._link_poll
        self.win.monitoring_timer = mock.Mock()
        self.win.monitoring_active = True
        manager._link_poll = {"link": {"next_due": 0}}
        manager._monitoring_poll_in_progress = False
        try:
            with mock.patch.object(self.win, "_any_device_connected", return_value=True), \
                    mock.patch.object(self.win, "_device_paused", return_value=False), \
                    mock.patch.object(manager, "_refresh_link_schedule"), \
                    mock.patch.object(manager, "get_monitoring_tags", return_value=tags), \
                    mock.patch("monitoring.monitoring_manager.TagPollWorker") as worker_type:
                manager.update_monitored_data()
            launched = worker_type.call_args.args[0]
            names = {tag["name"] for tag in launched}
            self.assertIn("W_SF", names)
            self.assertIn("AC power", names)
            self.assertNotIn("WH_SF", names)
            self.assertNotIn("Energy", names)
        finally:
            manager._poll_worker = None
            manager._monitoring_poll_in_progress = False
            manager._link_poll = original_link_poll
            self.win.monitoring_timer = original_timer
            self.win.monitoring_active = False

    def test_removing_exponent_invalidates_dependent_engineering_value(self):
        _, profile, _ = _load("scale-factors.mbmap.json")
        self.win._apply_imported_tag_rows(profile["tags"])
        tags = self._tags()
        tag = tags["AC power"]
        manager = self.win.monitoring_manager
        key = (tag.get("device", ""), "W_SF")
        manager.tag_raw_numbers[key] = -2.0
        self.assertEqual(manager.compute_engineering_value(tag, [123]), "1.23")
        self.win._remove_tag_rows([tags["W_SF"]["row"]])
        self.assertEqual(manager.compute_engineering_value(tag, [123]), "")

    def test_apply_includes_an_unchecked_exponent_row(self):
        from widgets.device_profiles import CreateProfileDialog
        _, profile, _ = _load("scale-factors.mbmap.json")
        callback = mock.Mock(return_value=set())
        dialog = CreateProfileDialog(
            {}, "", preset=profile, view_only=True, live_tag_names=set(),
            input_style="", on_apply=callback,
        )
        for checkbox, tag in dialog._tag_checkboxes:
            if tag["Tag Name"] == "W_SF":
                checkbox.setChecked(False)
        dialog._on_apply_clicked()
        rows = callback.call_args.args[0]
        self.assertIn("W_SF", {row["Tag Name"] for row in rows})
        self.assertEqual(len(rows), len(profile["tags"]))
        dialog.close()

    def test_first_completed_poll_cycle_uses_the_current_exponent(self):
        _, profile, _ = _load("scale-factors.mbmap.json")
        self.win._apply_imported_tag_rows(profile["tags"])
        tags = self._tags()
        manager = self.win.monitoring_manager
        manager._current_poll_timestamp = "12:00:00"
        manager._current_poll_log_timestamp = "2026-01-01 12:00:00"
        manager._on_tag_poll_result(tags["AC power"], [123], 1.0, "ok", "", "", None, None)
        manager._on_tag_poll_result(tags["W_SF"], [0xFFFE], 1.0, "ok", "", "", None, None)
        self.win.monitoring_active = False
        manager._poll_worker = None
        manager._cycle_start = None
        with mock.patch.object(manager, "_commit_device_cycle"), \
                mock.patch.object(manager, "_advance_link_schedule"), \
                mock.patch.object(manager, "_update_calc_tags"), \
                mock.patch.object(manager, "_update_cycle_readout"):
            manager._on_poll_cycle_complete(0, 2)
        tag = self._tags()["AC power"]
        self.assertEqual(self.win._tag_model.record(tag["row"]).engineering_value, "1.23")
        self.assertEqual(manager.tag_numbers[(tag.get("device", ""), "AC power")], 1.23)

    def test_dynamic_scale_factor_survives_export_and_reimport(self):
        _, profile, _ = _load("scale-factors.mbmap.json")
        self.win._apply_imported_tag_rows(profile["tags"])
        first = self.win._build_tag_export_rows()
        self.win._apply_imported_tag_rows(copy.deepcopy(first))
        second = self.win._build_tag_export_rows()
        self.assertEqual(second, first)
        tag = self._tags()["AC power"]
        self.assertEqual(
            self.win.monitoring_manager.tag_scaling[tag["row"]]["scale_factor"],
            "W_SF",
        )


if __name__ == "__main__":
    unittest.main()
