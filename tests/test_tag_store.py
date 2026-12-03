"""Unit tests for gui/tag_store.py (pure Python, no Qt): plain unittest.

Run: python -m unittest tests.test_tag_store  (or: python -m unittest discover tests)
"""
import sys, os, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gui.tag_store import TagRecord, TagStore


def rec(name="T", group="", mode="Read", tag_type="Coil", address=1, count=1, **extra):
    return TagRecord(tag_name=name, group=group, mode=mode, tag_type=tag_type,
                     address=address, count=count, **extra)


class TestAddBasics(unittest.TestCase):
    def test_append_and_row_order(self):
        s = TagStore()
        a = s.add(rec("A"))
        b = s.add(rec("B"))
        self.assertEqual([s.record_at(0).id, s.record_at(1).id], [a, b])
        self.assertEqual(len(s), 2)

    def test_ids_are_stable_and_unique(self):
        s = TagStore()
        ids = [s.add(rec(f"T{i}")) for i in range(50)]
        self.assertEqual(len(set(ids)), 50)
        for i, tid in enumerate(ids):
            self.assertEqual(s.record_at(i).id, tid)
            self.assertEqual(s.row_of(tid), i)
            self.assertEqual(s.record_by_id(tid).tag_name, f"T{i}")

    def test_insert_row_and_append_default(self):
        s = TagStore()
        s.add(rec("A")); s.add(rec("B")); s.add(rec("C"))
        s.add(rec("X"), insert_row=1)
        self.assertEqual([r.tag_name for r in s], ["A", "X", "B", "C"])
        s.add(rec("Y"), insert_row=999)
        self.assertEqual([r.tag_name for r in s], ["A", "X", "B", "C", "Y"])
        s.add(rec("Z"), insert_row=0)
        self.assertEqual([r.tag_name for r in s], ["Z", "A", "X", "B", "C", "Y"])

    def test_bulk_add_order(self):
        s = TagStore()
        ids = s.add_rows([rec("A"), rec("B"), rec("C")])
        self.assertEqual([r.tag_name for r in s], ["A", "B", "C"])
        self.assertEqual(s.ids(), ids)
        s2 = TagStore()
        s2.add(rec("A")); s2.add(rec("C"))
        s2.add_rows([rec("B1"), rec("B2")], insert_row=1)
        self.assertEqual([r.tag_name for r in s2], ["A", "B1", "B2", "C"])

    def test_add_accepts_kwargs_dict_and_copies(self):
        s = TagStore()
        d = {"tag_name": "A", "count": 5}
        i = s.add(d)
        d["count"] = 9
        self.assertEqual(s.record_at(0).count, 5)
        self.assertEqual(s.record_by_id(i).tag_name, "A")

    def test_default_format_none_means_type_default(self):
        s = TagStore()
        s.add(rec())
        self.assertIsNone(s.record_at(0).value_format)


class TestRemove(unittest.TestCase):
    def test_remove_rows_unsorted_duplicates(self):
        s = TagStore()
        s.add(rec("A")); s.add(rec("B")); s.add(rec("C")); s.add(rec("D"))
        removed = s.remove_rows([2, 0, 2])
        self.assertEqual([r.tag_name for r in removed], ["A", "C"])
        self.assertEqual([r.tag_name for r in s], ["B", "D"])
        self.assertEqual(s.row_of(removed[0].id), -1)

    def test_remove_out_of_range_ignored(self):
        s = TagStore()
        s.add(rec("A"))
        s.remove_rows([5, -1])
        self.assertEqual(len(s), 1)

    def test_remove_by_ids(self):
        s = TagStore()
        a = s.add(rec("A")); b = s.add(rec("B")); c = s.add(rec("C"))
        removed = s.remove_by_ids([b, 999])
        self.assertEqual([r.tag_name for r in removed], ["B"])
        self.assertEqual([r.tag_name for r in s], ["A", "C"])
        self.assertEqual(s.row_of(c), 1)


class TestMove(unittest.TestCase):
    def test_pop_insert_semantics_matches_qt(self):
        s = TagStore()
        for name in "ABC":
            s.add(rec(name))
        s.move_row(0, 2)
        self.assertEqual([r.tag_name for r in s], ["B", "C", "A"])
        s.move_row(2, 0)
        self.assertEqual([r.tag_name for r in s], ["A", "B", "C"])
        s.move_row(2, 0)
        self.assertEqual([r.tag_name for r in s], ["C", "A", "B"])

    def test_move_noop_and_out_of_range(self):
        s = TagStore()
        a = s.add(rec("A")); s.add(rec("B"))
        ids_before = s.ids()
        s.move_row(0, 0)
        s.move_row(5, 0)
        s.move_row(0, 5)
        self.assertEqual(s.ids(), ids_before)

    def test_move_preserves_id(self):
        s = TagStore()
        a = s.add(rec("A")); b = s.add(rec("B"))
        s.move_row(0, 1)
        self.assertEqual(s.record_at(0).id, b)
        self.assertEqual(s.record_at(1).id, a)


class TestGroups(unittest.TestCase):
    def test_group_names_first_appearance_order(self):
        s = TagStore()
        s.add(rec("A", group="G2"))
        s.add(rec("B", group="G1"))
        s.add(rec("C", group="G2"))
        s.add(rec("D", group=""))
        self.assertEqual(s.group_names(), ["G2", "G1"])
        self.assertEqual([r.tag_name for r in s.by_group("G2")], ["A", "C"])

    def test_reorder_clusters_ungrouped_first(self):
        s = TagStore()
        s.add(rec("A", group="G1"))
        s.add(rec("B", group=""))
        s.add(rec("C", group="G2"))
        s.add(rec("D", group="G1"))
        s.add(rec("E", group=""))
        self.assertTrue(s.reorder(None))
        self.assertEqual([r.tag_name for r in s], ["B", "E", "A", "D", "C"])

    def test_reorder_noop_returns_false(self):
        s = TagStore()
        s.add(rec("A", group="G1"))
        s.add(rec("B", group="G1"))
        self.assertFalse(s.reorder(None))
        self.assertEqual([r.tag_name for r in s], ["A", "B"])

    def test_reorder_already_clustered_returns_false(self):
        s = TagStore()
        s.add(rec("B", group=""))
        s.add(rec("A", group="G1"))
        self.assertFalse(s.reorder(None))

    def test_set_group_then_reorder(self):
        s = TagStore()
        a = s.add(rec("A", group=""))
        b = s.add(rec("B", group="G1"))
        s.set(0, "group", "G1")
        self.assertFalse(s.reorder(None))
        self.assertEqual([r.id for r in s], [a, b])
        # A joins G2 (first-appearance order G2, G1 -> still no move), then B leaves to
        # ungrouped, which must move B to the front.
        s.set(0, "group", "G2")
        self.assertFalse(s.reorder(None))
        s.set(1, "group", "")
        self.assertTrue(s.reorder(None))
        self.assertEqual([r.id for r in s], [b, a])


class TestBitFields(unittest.TestCase):
    def test_bit_names_and_expanded_survive_move(self):
        s = TagStore()
        a = s.add(rec("VFD", tag_type="Holding Register", bit_names={"0": "Run", "3": "Fault"}, expanded=True))
        s.add(rec("Other"))
        s.move_row(0, 1)
        got = s.record_by_id(a)
        self.assertEqual(got.bit_names, {"0": "Run", "3": "Fault"})
        self.assertTrue(got.expanded)
        self.assertFalse(s.record_at(0).expanded)

    def test_bit_names_cleared_without_dropping_record(self):
        s = TagStore()
        s.add(rec("VFD", bit_names={"0": "Run"}))
        s.set(0, "bit_names", None)
        s.set(0, "expanded", False)
        self.assertIsNone(s.record_at(0).bit_names)
        self.assertFalse(s.record_at(0).expanded)
        self.assertEqual(len(s), 1)


class TestScalingAlarms(unittest.TestCase):
    def test_scaling_fields_set_get(self):
        s = TagStore()
        s.add(rec("T", scaling={"mode": "linear", "raw_min": 0, "raw_max": 10}))
        self.assertEqual(s.get(0, "scaling")["mode"], "linear")
        s.set(0, "scaling", None)
        self.assertIsNone(s.get(0, "scaling"))

    def test_alarm_survives_move_and_remove_of_other_row(self):
        s = TagStore()
        a = s.add(rec("A", alarm={"kind": "gt", "value": 10}))
        s.add(rec("B"))
        s.add(rec("C"))
        s.remove_rows([1])
        s.move_row(1, 0)
        self.assertEqual(s.record_by_id(a).alarm, {"kind": "gt", "value": 10})

    def test_update_multiple_fields(self):
        s = TagStore()
        s.add(rec("A"))
        s.update(0, write_value="1234", timestamp="10:00:00", read_value="42")
        got = s.record_at(0)
        self.assertEqual((got.write_value, got.timestamp, got.read_value), ("1234", "10:00:00", "42"))


class TestSnapshotRestore(unittest.TestCase):
    def test_round_trip(self):
        s = TagStore()
        s.add(rec("A", group="G", scaling={"mode": "multiply", "factor": 2},
                  alarm={"kind": "lt", "value": 1}, bit_names={"0": "Run"}, expanded=True))
        snap = s.snapshot()
        s.set(0, "tag_name", "CHANGED")
        s.set(0, "scaling", None)
        s.restore(snap)
        got = s.record_at(0)
        self.assertEqual(got.tag_name, "A")
        self.assertEqual(got.scaling, {"mode": "multiply", "factor": 2})
        self.assertEqual(got.alarm, {"kind": "lt", "value": 1})
        self.assertEqual(got.bit_names, {"0": "Run"})
        self.assertTrue(got.expanded)

    def test_snapshot_is_a_copy(self):
        s = TagStore()
        s.add(rec("A", scaling={"factor": 1}))
        snap = s.snapshot()
        snap[0].scaling["factor"] = 99
        self.assertEqual(s.record_at(0).scaling["factor"], 1)

    def test_restore_reissues_ids(self):
        s = TagStore()
        s.add(rec("A")); s.add(rec("B"))
        snap = s.snapshot()
        old_ids = s.ids()
        s.restore(snap)
        self.assertEqual(len(s.ids()), 2)
        self.assertNotIn(old_ids[0], s.ids())
        self.assertEqual([r.tag_name for r in s], ["A", "B"])


class TestLookups(unittest.TestCase):
    def test_find_by_name_and_device(self):
        s = TagStore()
        s.add(rec("V1", device="Meter A"))
        s.add(rec("V1", device="Meter B"))
        s.add(rec("V2", device="Meter A"))
        self.assertEqual(len(s.find_by_name("V1")), 2)
        self.assertEqual([r.device for r in s.find_by_name("V1", device="Meter B")], ["Meter B"])
        self.assertEqual(s.find_by_name("nope"), [])
        self.assertEqual(len(s.find_by_name("V1", device="Meter C")), 0)


class TestRecordAccess(unittest.TestCase):
    def test_record_at_out_of_range_none(self):
        s = TagStore()
        self.assertIsNone(s.record_at(0))
        self.assertIsNone(s.record_at(-1))

    def test_set_out_of_range_false(self):
        s = TagStore()
        self.assertFalse(s.set(3, "tag_name", "X"))

    def test_get_default(self):
        s = TagStore()
        s.add(rec())
        self.assertEqual(s.get(0, "missing_field", "dflt"), "dflt")
        self.assertEqual(s.get(9, "tag_name", "dflt"), "dflt")

    def test_init_from_dicts(self):
        s = TagStore([{"tag_name": "A"}, {"tag_name": "B", "count": 3}])
        self.assertEqual([r.tag_name for r in s], ["A", "B"])
        self.assertEqual(s.record_at(1).count, 3)


if __name__ == "__main__":
    unittest.main()
