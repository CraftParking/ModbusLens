"""Detect overlapping tag register ranges without rejecting an import."""
import json
import re

from modbus_meta import format_word_width, parse_value_format

_BIT_FIELD_COMMENT = re.compile(r"(?:^| \| )Bit field: bits \d+\.\.\d+(?= \(|$)")
_REGISTER_AREAS = {"holding register", "input register"}


def _is_bit_field(row):
    value_format = str(row.get("Format") or "").strip().upper()
    try:
        _base, _swap_words, _swap_bytes, bit_field = parse_value_format(value_format)
    except ValueError:
        bit_field = None
    if bit_field is not None:
        return True
    if _BIT_FIELD_COMMENT.search(str(row.get("Comment") or "")):
        return True
    if value_format != "BOOL":
        return False
    try:
        names = json.loads(str(row.get("Bit Names") or ""))
    except (TypeError, ValueError):
        return False
    return isinstance(names, dict) and bool(names)


def _entry(row, one_based, device_override):
    if not isinstance(row, dict) or str(row.get("Mode") or "Read").strip().lower() == "calc":
        return None
    area = str(row.get("Type") or "").strip()
    if not area:
        return None
    try:
        address = int(row.get("Address"))
    except (TypeError, ValueError):
        return None
    value_format = str(row.get("Format") or "U16").strip()
    base_format = value_format.upper()
    order = (False, False)
    format_width = 1
    if area.casefold() in _REGISTER_AREAS:
        try:
            base_format, swap_words, swap_bytes, _bit_field = parse_value_format(value_format)
            format_width = format_word_width(value_format)
            order = (swap_words, swap_bytes)
        except ValueError:
            base_format = value_format.upper()
            order = (False, False)
            format_width = 1
    try:
        count = int(row.get("Count") or format_width)
    except (TypeError, ValueError):
        count = format_width
    width = max(1, count, format_width)
    shift = 1 if one_based else 0
    protocol_start = address - shift
    device = str(device_override if device_override is not None else row.get("Device") or "").strip()
    return {
        "name": str(row.get("Tag Name") or "(unnamed)"),
        "format": value_format,
        "device": device or "(unspecified device)",
        "area": area,
        "start": address,
        "end": address + width - 1,
        "protocol_start": protocol_start,
        "protocol_end": protocol_start + width - 1,
        "count": width,
        "bit_field": _is_bit_field(row),
        "base_format": base_format,
        "order": order,
    }


def _compatible_order_groups(entries):
    groups = {}
    for index, entry in enumerate(entries):
        if entry["bit_field"]:
            continue
        key = (entry["protocol_start"], entry["protocol_end"], entry["base_format"])
        groups.setdefault(key, []).append((index, entry))
    compatible = {}
    for key, group in groups.items():
        orders = {entry["order"] for _index, entry in group}
        formats = {entry["format"].strip().upper() for _index, entry in group}
        if len(orders) > 1 and len(formats) == len(group):
            compatible.update({index: key for index, _entry in group})
    return compatible


def _overlap_group(entries, one_based):
    order_groups = _compatible_order_groups(entries)
    bit_fields = [entry for entry in entries if entry["bit_field"]]
    raw_registers = [
        entry for index, entry in enumerate(entries)
        if not entry["bit_field"] and index not in order_groups
    ]
    if not raw_registers and (not order_groups or len(set(order_groups.values())) == 1):
        return None
    if not order_groups and bit_fields and len(raw_registers) <= 1:
        return None
    shift = 1 if one_based else 0
    protocol_start = min(entry["protocol_start"] for entry in entries)
    protocol_end = max(entry["protocol_end"] for entry in entries)
    tags = [{key: entry[key] for key in (
        "name", "format", "start", "end", "protocol_start", "protocol_end", "count", "bit_field"
    )} for entry in entries]
    return {
        "device": entries[0]["device"],
        "area": entries[0]["area"],
        "start": protocol_start + shift,
        "end": protocol_end + shift,
        "protocol_start": protocol_start,
        "protocol_end": protocol_end,
        "tags": tags,
    }


def find_register_overlaps(rows, one_based=True, device=None):
    """Return connected incompatible overlap groups, sorted by device/area/address."""
    grouped = {}
    for row in rows or []:
        entry = _entry(row, one_based, device)
        if entry is None:
            continue
        key = (entry["device"], entry["area"].casefold())
        grouped.setdefault(key, []).append(entry)

    overlaps = []
    for key in sorted(grouped):
        entries = sorted(grouped[key], key=lambda entry: (
            entry["protocol_start"], entry["protocol_end"], entry["name"], entry["format"]
        ))
        current = []
        current_end = None
        for entry in entries:
            if current and entry["protocol_start"] > current_end:
                if len(current) > 1:
                    overlap = _overlap_group(current, one_based)
                    if overlap is not None:
                        overlaps.append(overlap)
                current = []
                current_end = None
            current.append(entry)
            current_end = entry["protocol_end"] if current_end is None else max(current_end, entry["protocol_end"])
        if len(current) > 1:
            overlap = _overlap_group(current, one_based)
            if overlap is not None:
                overlaps.append(overlap)
    return overlaps


def _range_text(start, end):
    return str(start) if start == end else f"{start}-{end}"


def format_overlap_report(overlaps, max_groups=50, max_tags=20):
    """Format a bounded, plain-text report suitable for a warning dialog."""
    lines = []
    for overlap in overlaps[:max_groups]:
        lines.append(
            f"Device: {overlap['device']} | Area: {overlap['area']} | "
            f"Addresses: {_range_text(overlap['start'], overlap['end'])}"
        )
        tags = overlap["tags"]
        for tag in tags[:max_tags]:
            lines.append(
                f"  {tag['name']}: {_range_text(tag['start'], tag['end'])} ({tag['format']})"
            )
        if len(tags) > max_tags:
            lines.append(f"  ... {len(tags) - max_tags} more tag(s)")
        lines.append("")
    if len(overlaps) > max_groups:
        lines.append(f"... {len(overlaps) - max_groups} more overlap group(s)")
    return "\n".join(lines).rstrip()


def show_overlap_warning(parent, overlaps):
    from PySide6.QtWidgets import QMessageBox

    box = QMessageBox(parent)
    box.setWindowTitle("Register Overlaps")
    box.setIcon(QMessageBox.Warning)
    count = len(overlaps)
    box.setText(f"This import contains {count} overlapping register range group{'s' if count != 1 else ''}.")
    box.setInformativeText(
        "Review the devices, register areas, address ranges and formats in Details. "
        "This is informational; no changes have been made. Continue only if the overlaps are intentional."
    )
    box.setDetailedText(format_overlap_report(overlaps))
    continue_button = box.addButton("Continue", QMessageBox.AcceptRole)
    cancel_button = box.addButton("Cancel", QMessageBox.RejectRole)
    box.setDefaultButton(cancel_button)
    box.setEscapeButton(cancel_button)
    box.exec()
    return box.clickedButton() is continue_button


def confirm_register_overlaps(parent, rows, one_based=True, device=None):
    overlaps = find_register_overlaps(rows, one_based=one_based, device=device)
    return not overlaps or show_overlap_warning(parent, overlaps)
