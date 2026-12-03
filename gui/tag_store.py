"""TagStore: the Tags table's data, independent of any Qt widget.

The old Tags table kept each tag only as live cell widgets plus a fan of dicts in
MonitoringManager keyed by ROW INDEX (tag_alarms, tag_scaling, tag_groups, tag_bits,
group_header_rows, tag_bit_rows, expanded_bit_tags). Every insert/removal/move had to
rekey all of them, and the data existed nowhere else -- a rebuild rebuilt widgets to
learn what it had.

This module is the single source of truth instead: an ordered list of TagRecord
dataclasses with stable ids and every per-tag field (all 17 table columns plus alarm,
scaling, bit names and the bit-rows-expanded flag, which the old code kept in those
row-keyed dicts). Pure Python, no Qt, unit-testable without a display.

Group headers and inline bit-child rows are DERIVED view constructs (a group with no
tags has no header; bit rows exist only while a Bool register is expanded), so they are
not stored here -- the model derives them from group membership + TagRecord.expanded.
"""

from dataclasses import dataclass, field, replace
from typing import Optional


@dataclass(slots=True)
class TagRecord:
    """One tag: every Tags-table column plus the per-tag config the old code kept in
    row-keyed side dicts (alarm, scaling, bit names, bit-rows-expanded flag)."""
    tag_name: str = ""
    group: str = ""
    mode: str = "Read"
    tag_type: str = "Coil"
    address: int = 1
    count: int = 1
    value_format: Optional[str] = None
    read_value: str = ""
    raw_hex: str = ""
    write_value: str = ""
    comment: str = ""
    timestamp: str = ""
    engineering_value: str = ""
    enabled: bool = True
    device: Optional[str] = None
    expression: str = ""
    scaling: Optional[dict] = None
    alarm: Optional[dict] = None
    bit_names: Optional[dict] = None
    expanded: bool = False
    id: int = field(default_factory=lambda: 0)  # overwritten by the store on add


class TagStore:
    """Ordered tag records with stable ids and row-index access.

    Row index == position in the ordered list, exactly like the old QTableWidget row
    order, so row-based callers keep working; the stable `id` is what anything long-lived
    (dialogs, poll results, alarms) should key on instead.
    """

    def __init__(self, records=()):
        self._records = [r if isinstance(r, TagRecord) else TagRecord(**r) for r in records]
        self._next_id = 1
        for rec in self._records:
            rec.id = self._next_id
            self._next_id += 1

    # --- basic list shape -----------------------------------------------------------
    def __len__(self):
        return len(self._records)

    def __iter__(self):
        return iter(self._records)

    def row_count(self):
        return len(self._records)

    def record_at(self, row):
        """The record at `row`, or None when out of range."""
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def row_of(self, tag_id):
        """Current row index of the tag with this id, or -1 if gone."""
        for i, rec in enumerate(self._records):
            if rec.id == tag_id:
                return i
        return -1

    def record_by_id(self, tag_id):
        row = self.row_of(tag_id)
        return self._records[row] if row >= 0 else None

    def ids(self):
        return [rec.id for rec in self._records]

    # --- mutation -------------------------------------------------------------------
    def add(self, record, insert_row=None):
        """Insert a TagRecord (or a plain kwargs dict) at insert_row (default: append).
        Returns the record's stable id. The record is copied, so the caller's object can
        be reused freely."""
        if not isinstance(record, TagRecord):
            record = TagRecord(**record)
        rec = replace(record)
        rec.id = self._next_id
        self._next_id += 1
        if insert_row is None or insert_row >= len(self._records):
            self._records.append(rec)
        else:
            self._records.insert(max(0, insert_row), rec)
        return rec.id

    def add_rows(self, records, insert_row=None):
        """Bulk add, preserving order. Returns the list of new ids."""
        new_ids = []
        for rec in records:
            new_ids.append(self.add(rec, insert_row=insert_row))
            if insert_row is not None:
                insert_row += 1
        return new_ids

    def remove_rows(self, rows):
        """Remove the records at these row indices (any order, duplicates ignored).
        Returns the removed records, in ascending original row order."""
        wanted = sorted(set(rows), reverse=True)
        removed = []
        for row in wanted:
            if 0 <= row < len(self._records):
                removed.append(self._records.pop(row))
        removed.reverse()
        return removed

    def remove_by_ids(self, tag_ids):
        rows = [self.row_of(t) for t in tag_ids]
        return self.remove_rows([r for r in rows if r >= 0])

    def move_row(self, source_row, target_row):
        """list.pop(source_row); list.insert(target_row, item) semantics -- the same ones
        QHeaderView.sectionMoved and QTableWidget.insertRow use, so no off-by-one
        adjustment at the call site."""
        if source_row == target_row or not (0 <= source_row < len(self._records)):
            return
        if not (0 <= target_row <= len(self._records)):
            return
        rec = self._records.pop(source_row)
        self._records.insert(target_row, rec)

    def clear(self):
        """Remove every record (ids keep counting up -- never reused)."""
        self._records = []

    def set_order(self, tag_ids):
        """Reorder the records to match this id sequence (a regroup/rebuild result).
        Ids not present are ignored; missing ids keep their relative order at the end.
        Returns True if anything moved."""
        by_id = {rec.id: rec for rec in self._records}
        if sorted(by_id) != sorted(set(tag_ids)):
            return False
        new_order = [by_id[t] for t in tag_ids]
        if new_order == self._records:
            return False
        self._records = new_order
        return True

    def reorder(self, key):
        """Reorder in place by grouping key: ungrouped ("") records first in their
        existing relative order, then each non-empty group in first-appearance order,
        preserving relative order within each cluster. Returns True if anything moved."""
        clusters = []
        seen_groups = []
        for rec in self._records:
            if rec.group and rec.group not in seen_groups:
                seen_groups.append(rec.group)
        clusters.append([rec for rec in self._records if not rec.group])
        for name in seen_groups:
            clusters.append([rec for rec in self._records if rec.group == name])
        new_order = [rec for cluster in clusters for rec in cluster]
        if new_order == self._records:
            return False
        self._records = new_order
        return True

    # --- field access ---------------------------------------------------------------
    def get(self, row, name, default=None):
        rec = self.record_at(row)
        return getattr(rec, name, default) if rec else default

    def set(self, row, name, value):
        rec = self.record_at(row)
        if rec is None:
            return False
        setattr(rec, name, value)
        return True

    def update(self, row, **fields):
        rec = self.record_at(row)
        if rec is None:
            return False
        for k, v in fields.items():
            setattr(rec, k, v)
        return True

    # --- lookups --------------------------------------------------------------------
    def find_by_name(self, name, device=None):
        """All records whose tag_name matches (and device, when given), in row order."""
        return [rec for rec in self._records
                if rec.tag_name == name and (device is None or rec.device == device)]

    def by_group(self, group):
        return [rec for rec in self._records if rec.group == group]

    def group_names(self):
        """Every non-empty group in first-appearance (creation) order."""
        names = []
        for rec in self._records:
            if rec.group and rec.group not in names:
                names.append(rec.group)
        return names

    # --- snapshot / restore ---------------------------------------------------------
    def snapshot(self):
        """Deep-enough copies of every record (dicts copied too), for save/undo/restore."""
        out = []
        for rec in self._records:
            copy = replace(rec)
            for name in ("scaling", "alarm", "bit_names"):
                value = getattr(copy, name)
                setattr(copy, name, dict(value) if value else (value if value is None else value))
            out.append(copy)
        return out

    def restore(self, records):
        """Replace the whole contents. Ids keep counting up from the store's existing
        counter (never reset), so an id handed out before the restore can never be
        handed out again."""
        self._records = [r if isinstance(r, TagRecord) else TagRecord(**r) for r in records]
        for rec in self._records:
            rec.id = self._next_id
            self._next_id += 1
