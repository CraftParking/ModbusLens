import csv
import os
import socket
import time

from PySide6.QtWidgets import QMessageBox

from modbus_meta import function_code_for

from .poll_worker import TagPollWorker
from .write_poll_worker import WriteTagPollWorker


class MonitoringManager:
    """Manages Tags monitoring functionality including data caching and synchronization."""

    def __init__(self, parent_window):
        # Per-device poll health for the Overview tab, keyed by device name ("" = the
        # connection's own unit): ok/fail tag-read counts, last good read time, latency,
        # last error and the latest cycle's status word.
        self.device_stats = {}
        self._cycle_device_results = {}
        self.parent = parent_window
        self._monitoring_write_value_cache = {}
        self._monitoring_read_value_cache = {}  # Store read values for Tags monitoring
        self._monitoring_poll_in_progress = False
        self._monitoring_failure_count = 0
        self._monitoring_max_failures = 3
        self._write_poll_in_progress = False
        self.tag_alarms = {}  # row index -> alarm config dict
        self.tag_scaling = {}  # row index -> engineering-unit scaling config dict
        self.tag_groups = {}  # row index -> group name ("" = ungrouped)
        self.group_header_rows = {}  # row index -> group name, for a group's own header row
        self.tag_bits = {}  # row index -> {bit index (str) -> name}, for Bit View
        self.tag_last_raw = {}  # row index -> last-read raw register list, for Bit View
        # Calculated tags: latest number per polled tag (engineering value when scaled), and
        # the latest result per calc tag -- both keyed by (device, tag name).
        self.tag_numbers = {}
        self.calc_values = {}
        self.tag_bit_rows = {}  # bit-child row index -> {"parent_row": int, "bit_index": int}
        self.expanded_bit_tags = set()  # parent row indices currently showing inline bit rows
        self._log_file = None
        self._log_writer = None
        self._poll_worker = None  # the in-flight TagPollWorker, if a poll cycle is running
        self._write_poll_worker = None  # the in-flight WriteTagPollWorker, if one is running
        # Workers told to stop (Stop Monitoring, disconnect) but not yet actually finished
        # -- held here so nothing drops the last Python reference to a still-running
        # QThread, which crashes. Each one removes itself via its own `finished` signal.
        # Shared between the read-mode and write-mode poll workers -- this set doesn't
        # care which kind of worker it's holding, only that it isn't finished yet.
        self._retiring_poll_workers = set()
        self._current_poll_timestamp = None
        self._current_poll_log_timestamp = None
        self._current_write_poll_timestamp = None

    def start_csv_logging(self, file_path):
        """Start appending one row per poll tick to file_path."""
        is_new_or_empty = True
        try:
            is_new_or_empty = os.path.getsize(file_path) == 0
        except OSError:
            pass  # file doesn't exist yet -- treat as new

        self._log_file = open(file_path, "a", newline="", encoding="utf-8")
        self._log_writer = csv.writer(self._log_file)
        if is_new_or_empty:
            self._log_writer.writerow(["Timestamp", "Tag Name", "Mode", "Type", "Address", "Value", "Raw Hex", "Device"])
            self._log_file.flush()

    def stop_csv_logging(self):
        if self._log_file:
            self._log_file.close()
        self._log_file = None
        self._log_writer = None

    def is_logging(self):
        return self._log_writer is not None

    def _log_row(self, tag, timestamp, value_text, raw_hex):
        if not self._log_writer:
            return
        self._log_writer.writerow([timestamp, tag["name"], tag["mode"], tag["type"], tag["address"], value_text, raw_hex,
                                    tag.get("device", "")])
        self._log_file.flush()

    def handle_row_inserted(self, row):
        """Keep tag_alarms/tag_scaling/tag_groups/group_header_rows/tag_bits/tag_last_raw/
        tag_bit_rows/expanded_bit_tags aligned with table rows after a new row is inserted
        at `row`."""
        self.tag_alarms = {(r + 1 if r >= row else r): cfg for r, cfg in self.tag_alarms.items()}
        self.tag_scaling = {(r + 1 if r >= row else r): cfg for r, cfg in self.tag_scaling.items()}
        self.tag_groups = {(r + 1 if r >= row else r): g for r, g in self.tag_groups.items()}
        self.group_header_rows = {(r + 1 if r >= row else r): g for r, g in self.group_header_rows.items()}
        self.tag_bits = {(r + 1 if r >= row else r): names for r, names in self.tag_bits.items()}
        self.tag_last_raw = {(r + 1 if r >= row else r): v for r, v in self.tag_last_raw.items()}
        self.tag_bit_rows = {
            (r + 1 if r >= row else r): {
                "parent_row": info["parent_row"] + 1 if info["parent_row"] >= row else info["parent_row"],
                "bit_index": info["bit_index"],
            }
            for r, info in self.tag_bit_rows.items()
        }
        self.expanded_bit_tags = {(r + 1 if r >= row else r) for r in self.expanded_bit_tags}

    def handle_row_removed(self, row):
        """Keep tag_alarms/tag_scaling/tag_groups/group_header_rows/tag_bits/tag_last_raw/
        tag_bit_rows/expanded_bit_tags aligned with table rows after the row at `row` is
        removed."""
        self.tag_alarms.pop(row, None)
        self.tag_alarms = {(r - 1 if r > row else r): cfg for r, cfg in self.tag_alarms.items()}
        self.tag_scaling.pop(row, None)
        self.tag_scaling = {(r - 1 if r > row else r): cfg for r, cfg in self.tag_scaling.items()}
        self.tag_groups.pop(row, None)
        self.tag_groups = {(r - 1 if r > row else r): g for r, g in self.tag_groups.items()}
        self.group_header_rows.pop(row, None)
        self.group_header_rows = {(r - 1 if r > row else r): g for r, g in self.group_header_rows.items()}
        self.tag_bits.pop(row, None)
        self.tag_bits = {(r - 1 if r > row else r): names for r, names in self.tag_bits.items()}
        self.tag_last_raw.pop(row, None)
        self.tag_last_raw = {(r - 1 if r > row else r): v for r, v in self.tag_last_raw.items()}
        self.tag_bit_rows.pop(row, None)
        self.tag_bit_rows = {
            (r - 1 if r > row else r): {
                "parent_row": info["parent_row"] - 1 if info["parent_row"] > row else info["parent_row"],
                "bit_index": info["bit_index"],
            }
            for r, info in self.tag_bit_rows.items()
        }
        self.expanded_bit_tags.discard(row)
        self.expanded_bit_tags = {(r - 1 if r > row else r) for r in self.expanded_bit_tags}

    def check_alarm(self, tag, value):
        """Return True if this tag's current value violates its configured alarm."""
        alarm = self.tag_alarms.get(tag["row"])
        if not alarm or not alarm.get("enabled") or value is None:
            return False

        is_bool_like = tag["type"] in ("Coil", "Discrete Input") or (tag.get("format") or "").strip().upper() == "BOOL"
        if is_bool_like:
            raw = value[0] if isinstance(value, list) else value
            return bool(raw) == alarm.get("bool_state", True)

        registers = value[: tag["count"]] if isinstance(value, list) else [value]
        value_format = (tag.get("format") or "U16").strip().upper()
        try:
            decoded = self.parent._decode_register_values(registers, value_format)
            numeric = float(decoded[0] if isinstance(decoded, list) else decoded)
        except (ValueError, TypeError):
            return False

        if alarm.get("high_enabled") and numeric > alarm.get("high", float("inf")):
            return True
        if alarm.get("low_enabled") and numeric < alarm.get("low", float("-inf")):
            return True
        return False

    def _apply_alarm_style(self, widget, in_alarm):
        if widget is None:
            return
        if in_alarm:
            widget.setStyleSheet(
                "background-color: #FFCDD2; color: #B71C1C; font-weight: bold; "
                "border: 1px solid #E57373; padding: 5px;"
            )
        else:
            widget.setStyleSheet(self.parent._get_input_style())

    def get_monitoring_tags(self):
        """Get all configured monitoring tags from the tag table.

        Delegates to the main window's store-backed builder: the TagStore (gui/tag_store.py)
        is the data source now; the cell widgets render it and sync back through
        _capture_tag_row. Output shape (including 'row' = the TABLE row) is unchanged."""
        return self.parent._monitoring_tags_from_store()

    def _get_monitoring_tags_legacy_widget_walk(self):
        """The previous widget-walk implementation, kept for reference during the
        model/view migration (Stage 2). Not called anywhere."""
        tags = []
        for row in range(self.parent.monitoring_tag_table.rowCount()):
            name_widget = self.parent.monitoring_tag_table.cellWidget(row, 0)
            mode_widget = self.parent.monitoring_tag_table.cellWidget(row, 2)
            type_widget = self.parent.monitoring_tag_table.cellWidget(row, 3)
            address_widget = self.parent.monitoring_tag_table.cellWidget(row, 4)
            count_widget = self.parent.monitoring_tag_table.cellWidget(row, 5)
            format_widget = self.parent.monitoring_tag_table.cellWidget(row, 6)
            read_value_widget = self.parent.monitoring_tag_table.cellWidget(row, 7)
            raw_hex_widget = self.parent.monitoring_tag_table.cellWidget(row, 8)
            write_value_widget = self.parent.monitoring_tag_table.cellWidget(row, 9)
            comment_widget = self.parent.monitoring_tag_table.cellWidget(row, 10)
            enabled_widget = self.parent.monitoring_tag_table.cellWidget(row, 14)

            if not all((name_widget, mode_widget, type_widget, address_widget, count_widget, format_widget, read_value_widget, raw_hex_widget, write_value_widget, comment_widget)):
                continue

            name = name_widget.text().strip()
            mode = mode_widget.currentText()
            tag_type = type_widget.currentText()
            address = address_widget.value()
            count = count_widget.value()
            value_format = format_widget.currentText() if hasattr(format_widget, "currentText") else "U16"
            comment = comment_widget.text().strip()
            
            # Skip rows without names - this prevents duplicate tags
            if not name:
                continue
            
            # Skip default placeholder names like Tag_1, Tag_2, etc.
            if name.startswith("Tag_") and name.split("_")[-1].isdigit():
                continue
            
            tags.append({
                "row": row,
                "name": name,
                "mode": mode,
                "type": tag_type,
                "address": address,
                "count": count,
                "format": value_format,
                "comment": comment,
                "enabled": enabled_widget.checkbox.isChecked() if enabled_widget else True,
                "group": self.tag_groups.get(row, ""),
                # The tag's device: its Unit ID, and the client of the device's link (None
                # while that device isn't connected -- polling skips it, writes refuse).
                "device": self.parent._row_device(row),
                "expression": self.parent._row_expression(row) if mode == "Calc" else "",
                "unit": self.parent._tag_device_unit(self.parent._row_device(row)),
                "client": self.parent._device_client(self.parent._row_device(row)),
            })
        return tags

    def add_monitoring_row(self, tag_name, mode, data_type, address, read_value, write_value, comment, timestamp, raw_hex="", in_alarm=False, engineering_value="", device=""):
        """Add or update a tag row in the integrated Tags table. `device` is part of a
        tag's identity: two meters on one line can both have "V_Avg" at 1706."""
        key = (device, tag_name, data_type, str(address))
        
        # Store read value in cache for Tags monitoring
        if read_value:
            self._monitoring_read_value_cache[key] = read_value
        
        if write_value:
            self._monitoring_write_value_cache[key] = write_value

        cached_write_value = self._monitoring_write_value_cache.get(key, "")
        initial_write_value = write_value if write_value else cached_write_value

        # Update the integrated Tags table directly
        target_table = self.parent.monitoring_tag_table

        # Find the row for this tag
        target_row = None
        for row in range(target_table.rowCount()):
            if row in self.group_header_rows:
                continue  # its column-0 widget is a GroupHeaderWidget, not a name QLineEdit
            name_widget = target_table.cellWidget(row, 0)
            if name_widget and name_widget.text().strip() == tag_name:
                type_widget = target_table.cellWidget(row, 3)
                address_widget = target_table.cellWidget(row, 4)
                if (type_widget and type_widget.currentText() == data_type and
                    address_widget and address_widget.value() == address and
                    self.parent._row_device(row) == device):
                    target_row = row
                    break

        if target_row is None:
            return  # Tag not found in table

        if read_value:
            read_value_widget = target_table.cellWidget(target_row, 7)
            # Don't stomp on a value the user is actively typing/selecting in this field --
            # every poll tick used to unconditionally overwrite it, so any manual edit got
            # wiped out within one poll interval (as little as 200ms) before the user could
            # do anything with it. Resumes live updates the moment focus leaves the field.
            if read_value_widget and not read_value_widget.hasFocus():
                read_value_widget.setText(read_value)
                self._apply_alarm_style(read_value_widget, in_alarm)

        if raw_hex:
            raw_hex_widget = target_table.cellWidget(target_row, 8)
            if raw_hex_widget:
                raw_hex_widget.setText(raw_hex)

        eng_value_widget = target_table.cellWidget(target_row, 12)
        if eng_value_widget:
            eng_value_widget.setText(engineering_value)

        # Only touch the write column if we have something meaningful to show,
        # so polling doesn't stomp on a value the user is currently typing.
        if write_value:
            write_value_widget = target_table.cellWidget(target_row, 9)
            if write_value_widget:
                write_value_widget.setText(write_value)
        elif initial_write_value:
            write_value_widget = target_table.cellWidget(target_row, 9)
            if write_value_widget and not write_value_widget.text():
                write_value_widget.setText(initial_write_value)

        timestamp_widget = target_table.cellWidget(target_row, 11)
        if timestamp_widget:
            timestamp_widget.setText(timestamp)

    # --- Calculated tags --------------------------------------------------------------
    def _remember_number(self, tag, value, engineering_value):
        key = (tag.get("device", ""), tag["name"])
        number = None
        if engineering_value not in ("", None):
            try:
                number = float(engineering_value)
            except (TypeError, ValueError):
                number = None
        if number is None:
            if tag["type"] in ("Coil", "Discrete Input"):
                raw = value[0] if isinstance(value, list) else value
                number = 1 if raw else 0
            else:
                number = self._decode_numeric_value(tag, value)
        if number is None:
            self.tag_numbers.pop(key, None)
        else:
            self.tag_numbers[key] = number

    def _update_calc_tags(self):
        """Evaluate every enabled calc tag from this cycle's values and show the results
        like any polled tag (Read Value, Timestamp, alarm colouring, CSV log)."""
        from monitoring.calc_tags import CalcError, evaluate_all, format_value
        calc_tags = [t for t in self.get_monitoring_tags() if t["mode"] == "Calc" and t["enabled"]]
        if not calc_tags:
            self.calc_values = {}
            return
        inputs = dict(self.tag_numbers)
        results = evaluate_all(calc_tags, inputs, [d["name"] for d in self.parent.tag_devices])
        timestamp = getattr(self, "_current_poll_timestamp", "") or time.strftime("%H:%M:%S")
        log_timestamp = getattr(self, "_current_poll_log_timestamp", "") or time.strftime("%Y-%m-%d %H:%M:%S")
        self.calc_values = {k: v for k, v in results.items() if not isinstance(v, CalcError)}
        for tag in calc_tags:
            key = (tag.get("device", ""), tag["name"])
            result = results.get(key)
            if isinstance(result, CalcError) or result is None:
                text = "ERROR"
                self._set_calc_error_tooltip(tag, str(result) if result is not None else "no value")
                self.add_monitoring_row(tag["name"], tag["mode"], tag["type"], tag["address"], text, "",
                                        tag["comment"], timestamp, device=key[0])
                self._log_row(tag, log_timestamp, text, "")
                continue
            text = format_value(result)
            self._set_calc_error_tooltip(tag, None)
            self.add_monitoring_row(tag["name"], tag["mode"], tag["type"], tag["address"], text, "",
                                    tag["comment"], timestamp, "", self.check_alarm_number(tag, result),
                                    device=key[0])
            self._log_row(tag, log_timestamp, text, "")

    def _set_calc_error_tooltip(self, tag, error):
        widget = self.parent.monitoring_tag_table.cellWidget(tag["row"], 7)
        if widget is not None:
            widget.setToolTip(f"Calculation error: {error}" if error else "")

    def check_alarm_number(self, tag, number):
        """Alarm check for a value that's already a number (calculated tags)."""
        alarm = self.tag_alarms.get(tag["row"])
        if not alarm or not alarm.get("enabled") or number is None:
            return False
        if alarm.get("high_enabled") and number > alarm.get("high", float("inf")):
            return True
        if alarm.get("low_enabled") and number < alarm.get("low", float("-inf")):
            return True
        return False

    def clear_monitoring_results(self):
        """Clear cached monitoring values."""
        self._monitoring_read_value_cache.clear()
        self._monitoring_write_value_cache.clear()

    def _device_reachable(self, modbus, timeout=0.2):
        """Bare TCP connect check against the current target -- used in Fast LAN Mode to
        tell 'device unplugged' from 'this one register errored' after a poll failure,
        without paying pymodbus's own connect+read cost a second time. Serial links have
        no equivalent cheap check, so they're always treated as reachable. Takes `modbus`
        explicitly (rather than reading self.parent.modbus) so it checks the exact client
        TagPollWorker started its cycle with, even though this runs on that worker's
        thread -- self.parent.modbus can be replaced by a disconnect/reconnect on the GUI
        thread while a cycle is still in flight."""
        if modbus is None or getattr(modbus, "mode", "tcp") != "tcp":
            return True
        try:
            with socket.create_connection((modbus.ip, modbus.port), timeout=timeout):
                return True
        except OSError:
            return False

    def format_monitoring_value(self, tag, value):
        """Format a monitoring value for display."""
        if value is None:
            return "ERROR"

        if tag["type"] in ("Coil", "Discrete Input"):
            if isinstance(value, list):
                visible_values = value[: tag["count"]]
                if tag["count"] == 1 and visible_values:
                    return str(bool(visible_values[0]))
                return ", ".join(str(bool(v)) for v in visible_values)
            return str(bool(value))

        if not isinstance(value, list):
            return str(value)

        registers = value[: tag["count"]]
        value_format = (tag.get("format") or "U16").strip().upper()
        try:
            decoded = self.parent._decode_register_values(registers, value_format)
        except Exception:
            decoded = registers

        if tag["count"] == 1:
            return str(decoded[0]) if isinstance(decoded, list) else str(decoded)
        else:
            return ", ".join(str(v) for v in decoded)

    def _decode_numeric_value(self, tag, value):
        """The single decoded number behind a tag's Read Value, for scaling -- None for bit
        types or a value that doesn't resolve to exactly one number."""
        if tag["type"] in ("Coil", "Discrete Input") or value is None:
            return None

        registers = value[: tag["count"]] if isinstance(value, list) else [value]
        value_format = (tag.get("format") or "U16").strip().upper()
        try:
            decoded = self.parent._decode_register_values(registers, value_format)
        except Exception:
            return None
        result = decoded[0] if isinstance(decoded, list) else decoded
        try:
            return float(result)
        except (TypeError, ValueError):
            return None

    def compute_engineering_value(self, tag, value):
        """Raw-to-scaled transform configured via tag_scaling -- either linear (raw
        min/max -> scaled min/max) or multiply-by-constant. Returns "" if scaling isn't
        enabled for this tag or the value can't be decoded to a single number.
        Configs saved before the "mode" field existed have no such key -- treat those as
        linear, since that was the only mode available when they were written."""
        config = self.tag_scaling.get(tag["row"])
        if not config or not config.get("enabled"):
            return ""
        raw = self._decode_numeric_value(tag, value)
        if raw is None:
            return ""
        if config.get("mode") == "multiply":
            scaled = raw * config.get("factor", 1.0)
        else:
            raw_min, raw_max = config["raw_min"], config["raw_max"]
            scaled_min, scaled_max = config["scaled_min"], config["scaled_max"]
            if raw_max == raw_min:
                return ""
            scaled = (raw - raw_min) / (raw_max - raw_min) * (scaled_max - scaled_min) + scaled_min
        if config.get("value_type") == "Integer":
            return str(int(round(scaled)))
        return f"{scaled:g}"

    def format_raw_hex(self, tag, value):
        """Format the raw register/bit value(s), independent of the tag's decoded format."""
        if value is None:
            return ""
        values = value[: tag["count"]] if isinstance(value, list) else [value]
        if tag["type"] in ("Coil", "Discrete Input"):
            return ", ".join("1" if bool(v) else "0" for v in values)
        return ", ".join(f"0x{int(v) & 0xFFFF:04X}" for v in values)

    def update_monitored_data(self):
        """Launch one Tag Monitoring poll cycle on a background TagPollWorker instead of
        reading every tag right here on the GUI thread -- a single unreachable device used
        to freeze the whole window for timeout*retries seconds, every cycle, since this
        ran as a plain blocking loop on a QTimer tick. The actual per-tag results and the
        cycle-level wrap-up arrive later via _on_tag_poll_result/_on_poll_cycle_complete,
        reproducing exactly what this loop used to do inline, just off the GUI thread for
        the parts that block (validation, the interlock, and the wire call itself)."""
        if not self.parent._any_device_connected() or not self.parent.monitoring_active:
            return
        if self._monitoring_poll_in_progress:
            self.parent._log("Safety interlock: skipped monitor tick because previous poll is still running")
            return

        tags = [tag for tag in self.get_monitoring_tags()
                if tag["mode"] == "Read" and tag["enabled"] and tag.get("client") is not None
                and not self.parent._device_paused(tag.get("device", ""))]
        if not tags:
            return

        self._cycle_device_results = {}
        self._monitoring_poll_in_progress = True
        self.parent.monitoring_timer.stop()
        self._current_poll_timestamp = time.strftime("%H:%M:%S")
        self._current_poll_log_timestamp = time.strftime("%Y-%m-%d %H:%M:%S")

        worker = TagPollWorker(
            tags, self.parent.modbus, self.parent._tag_user_address_to_offset, self.parent._validate_tag_request,
            self.parent._reserve_range, self.parent._release_range,
            self._device_reachable, getattr(self.parent, "fast_lan_mode", False),
            shared_cache=getattr(self.parent, "_shared_read_cache", None),
        )
        worker.tag_result.connect(self._on_tag_poll_result)
        worker.cycle_complete.connect(self._on_poll_cycle_complete)
        worker.device_unreachable.connect(self._on_poll_device_unreachable)
        self._poll_worker = worker
        worker.start()

    def _relocate_tag(self, tag):
        """`tag` as it is in the table now, or None if it's gone. A poll cycle snapshots
        tags (with their row index) when it starts; an import, regroup or remove while it's
        in flight shifts rows, and the stale index would pick up another tag's scaling,
        alarm or Bit View cache."""
        table = self.parent.monitoring_tag_table

        def matches(row):
            if row in self.group_header_rows or row in self.tag_bit_rows:
                return False
            name_widget, type_widget, address_widget = (table.cellWidget(row, c) for c in (0, 3, 4))
            return (name_widget is not None and type_widget is not None and address_widget is not None
                    and name_widget.text().strip() == tag["name"]
                    and type_widget.currentText() == tag["type"]
                    and address_widget.value() == tag["address"]
                    and self.parent._row_device(row) == tag.get("device", ""))

        row = tag["row"]
        if not (0 <= row < table.rowCount() and matches(row)):
            row = next((r for r in range(table.rowCount()) if matches(r)), None)
            if row is None:
                return None
        return tag if row == tag["row"] else {**tag, "row": row}

    def _on_tag_poll_result(self, tag, value, elapsed_ms, status, detail, category, tx_bytes, rx_bytes):
        """GUI-thread handler for one tag's result from the poll worker -- does exactly
        what the old inline loop body did after getting a value back, since all of this
        touches Qt widgets (the Tags table, the System Log, the Raw Data tab) and must
        stay off the worker thread."""
        timestamp = self._current_poll_timestamp
        log_timestamp = self._current_poll_log_timestamp
        self._record_device_result(tag, status, category, elapsed_ms, detail)
        tag = self._relocate_tag(tag)
        if tag is None:
            return  # removed (or renamed/re-addressed) since this cycle started

        if status == "ok":
            display_value = self.format_monitoring_value(tag, value)
            raw_hex = self.format_raw_hex(tag, value)
            in_alarm = self.check_alarm(tag, value)
            engineering_value = self.compute_engineering_value(tag, value)
            self._remember_number(tag, value, engineering_value)
            if tag["type"] in ("Holding Register", "Input Register"):
                # Cached for Bit View, which redraws from here on its own timer rather
                # than needing a push from every poll result.
                self.tag_last_raw[tag["row"]] = value if isinstance(value, list) else [value]
            self.parent._display_raw_data(
                f"Tag[{tag['name']}]", value, elapsed_ms, function_code_for(tag["type"], is_write=False),
                tx_bytes=tx_bytes, rx_bytes=rx_bytes, device=tag.get("device", ""),
            )
            self.add_monitoring_row(
                tag["name"], tag["mode"], tag["type"], tag["address"], display_value, "",
                tag["comment"], timestamp, raw_hex, in_alarm, engineering_value, device=tag.get("device", "")
            )
            self._log_row(tag, log_timestamp, display_value, raw_hex)
            return

        self.tag_numbers.pop((tag.get("device", ""), tag["name"]), None)  # no stale input for calcs
        self.add_monitoring_row(
            tag["name"], tag["mode"], tag["type"], tag["address"], "ERROR", "", tag["comment"], timestamp,
            device=tag.get("device", ""),
        )
        self._log_row(tag, log_timestamp, "ERROR", "")

        if status == "read_failed":
            extra = f" ({detail})" if detail else ""
            self.parent._log(f"Monitoring read failed for {tag['name']} at {tag['address']}{extra}")
            self.parent._display_raw_data(
                f"Tag[{tag['name']}]", None, elapsed_ms, function_code_for(tag["type"], is_write=False),
                error_category=category, tx_bytes=tx_bytes, rx_bytes=rx_bytes, device=tag.get("device", ""),
            )
        elif status == "busy":
            self.parent._log(f"Safety interlock: skipped read for {tag['name']} because the range is busy")
        elif status == "exception":
            self.parent._log(f"Monitoring error for {tag['name']}: {detail}")
        # status == "unreachable": the one-time transition message already went out via
        # _on_poll_device_unreachable -- nothing more to log for each tag skipped after it.

    def _record_device_result(self, tag, status, category, elapsed_ms, detail):
        if status == "busy":
            return  # local interlock contention, says nothing about the device
        key = tag.get("device", "")
        stats = self.device_stats.setdefault(key, {"ok": 0, "fail": 0})
        self._cycle_device_results.setdefault(key, []).append((status, category, detail))
        if status == "ok":
            stats["ok"] += 1
            stats["last_ok"] = time.time()
            if elapsed_ms:  # 0.0 = served from the shared read cache, no wire time
                stats["latency_ms"] = elapsed_ms
        else:
            stats["fail"] += 1
            if detail:
                stats["last_error"] = detail

    def _commit_device_cycle(self):
        """Turn this cycle's per-device results into one status word per device."""
        for key, results in self._cycle_device_results.items():
            failed = [r for r in results if r[0] != "ok"]
            device_exception = any(r[1] == "device_exception" for r in failed)
            if not failed:
                status = "online"
            elif device_exception:
                status = "exception"
            elif len(failed) == len(results):
                status = "no_response"
            else:
                status = "partial"
            self.device_stats.setdefault(key, {"ok": 0, "fail": 0})["status"] = status
        self._cycle_device_results = {}

    def _on_poll_device_unreachable(self, device=""):
        who = f"{device} unreachable" if device else "device unreachable"
        self.parent._log(f"Fast LAN Mode: {who}, skipping remaining tags this cycle")

    def _retire_worker(self, worker):
        """A poll cycle's own completion signal (cycle_complete) is delivered to the GUI
        thread as a queued connection from the worker thread, emitted as the very last
        thing run() does -- but a queued delivery reaching the GUI thread's event loop
        doesn't guarantee Qt has already finished internally marking that QThread as
        no-longer-running. If the handler here were the *only* place still holding a
        Python reference to the worker (which it is, once the caller's own
        _poll_worker/_write_poll_worker slot is set to None), dropping that reference
        would drop the object's refcount to zero and trigger its C++ destructor right
        then -- and destroying a QThread Qt still considers running is undefined
        behavior (can abort the process: "QThread: Destroyed while thread is still
        running"). Confirmed reproducible, not just theoretical, while verifying the
        write-mode poll fix. Same reasoning stop_poll_worker already applies on the
        explicit-stop path -- this covers the natural-completion path the same way,
        keeping a strong reference alive in _retiring_poll_workers until the QThread's
        own finished signal proves it's actually done."""
        if worker is None or worker.isFinished():
            return
        self._retiring_poll_workers.add(worker)
        worker.finished.connect(lambda w=worker: self._retiring_poll_workers.discard(w))

    def _on_poll_cycle_complete(self, failed_count, total_count):
        """GUI-thread handler for the end of a poll cycle -- the auto-stop-after-N-failures
        logic and restarting monitoring_timer, exactly as the old inline loop's finally
        block did, just triggered by the worker finishing instead of falling out of a loop."""
        self._retire_worker(self._poll_worker)
        self._poll_worker = None
        self._monitoring_poll_in_progress = False
        self._commit_device_cycle()
        self._update_calc_tags()

        # Only treat this as a lost-connection-style failure (and count toward auto-stop)
        # when every tag failed -- a single bad tag (e.g. a newly added one with a bad
        # address/format) shouldn't halt polling for the rest, nor trip the auto-stop
        # interlock.
        if total_count and failed_count == total_count:
            self._monitoring_failure_count += 1
            if self._monitoring_failure_count >= self._monitoring_max_failures:
                self.parent._log(f"Stopping monitoring after {self._monitoring_failure_count} consecutive failures")
                self.parent._monitoring_paused_by_disconnect = True
                self.parent._stop_monitoring()
                return
        else:
            self._monitoring_failure_count = 0

        if self.parent.monitoring_active:
            self.parent.monitoring_timer.start()

    def update_write_tag_values(self):
        """Launch one Write-mode Tags poll cycle on a background WriteTagPollWorker
        instead of reading every write-mode tag right here on the GUI thread -- mirrors
        update_monitored_data's 2026-08-12 read-mode fix: a single unreachable write-mode
        device used to freeze the whole window for timeout*retries seconds, every cycle,
        since this ran as a plain blocking loop on write_poll_timer. The actual per-tag
        results and the cycle-level wrap-up arrive later via
        _on_write_tag_poll_result/_on_write_poll_cycle_complete, reproducing exactly what
        this loop used to do inline, just off the GUI thread for the parts that block
        (validation and the wire call itself)."""
        if not self.parent._any_device_connected() or not self.parent.monitoring_active:
            return
        if self._write_poll_in_progress:
            self.parent._log("Safety interlock: skipped write-tag poll because previous poll is still running")
            return
        if self.parent._modbus_busy:
            return

        tags = [tag for tag in self.get_monitoring_tags()
                if tag["mode"] == "Write" and tag["enabled"] and tag.get("client") is not None
                and not self.parent._device_paused(tag.get("device", ""))]
        if not tags:
            return

        self._write_poll_in_progress = True
        self.parent.write_poll_timer.stop()
        self._current_write_poll_timestamp = time.strftime("%H:%M:%S")

        worker = WriteTagPollWorker(
            tags, self.parent.modbus, self.parent._tag_user_address_to_offset, self.parent._read_tag_value,
            self.parent._validate_tag_request, self.parent._reserve_range, self.parent._release_range,
        )
        worker.tag_result.connect(self._on_write_tag_poll_result)
        worker.cycle_complete.connect(self._on_write_poll_cycle_complete)
        self._write_poll_worker = worker
        worker.start()

    def _on_write_tag_poll_result(self, tag, value, elapsed_ms, status, detail, category, tx_bytes, rx_bytes):
        """GUI-thread handler for one write-mode tag's result from the poll worker -- does
        exactly what the old inline loop body did after getting a value back, since all of
        this touches Qt widgets (the Tags table, Raw Data tab, System Log) and must stay
        off the worker thread. Matches the pre-threading behavior's minimal error handling
        exactly: unlike the read-mode poll, a failed write-mode tag never touches the Tags
        table or Raw Data tab at all -- it just logs and leaves the row at its
        last-known value."""
        if status == "ok":
            tag = self._relocate_tag(tag)
            if tag is None:
                return
            timestamp = self._current_write_poll_timestamp
            display_value = self.parent._format_monitoring_value(tag, value)
            raw_hex = self.format_raw_hex(tag, value)
            if tag["type"] in ("Holding Register", "Input Register"):
                # Same Bit View cache the read-mode poll result handler fills in -- a
                # write-mode control-word tag's current value (read back before the next
                # write) is just as valid a source for it.
                self.tag_last_raw[tag["row"]] = value if isinstance(value, list) else [value]
            self.parent._display_raw_data(
                f"Tag[{tag['name']}] (write-mode, current value)", value, elapsed_ms,
                function_code_for(tag["type"], is_write=False),
                tx_bytes=tx_bytes, rx_bytes=rx_bytes, device=tag.get("device", ""),
            )
            self.add_monitoring_row(
                tag["name"], tag["mode"], tag["type"], tag["address"], display_value, "",
                tag["comment"], timestamp, raw_hex, device=tag.get("device", "")
            )
            return

        if status == "busy":
            self.parent._log(f"Safety interlock: skipped write-tag read for {tag['name']} because the range is busy")
            return

        # status == "exception": address/validation error, an unwritable tag type, or a
        # failed pre-read -- the old inline try/except produced the exact same single
        # generic log line for all of these, so detail (str(e)) reproduces it here too.
        self.parent._log(f"Write-tag value polling error for {tag['name']}: {detail}")

    def _on_write_poll_cycle_complete(self, failed_count, total_count):
        """GUI-thread handler for the end of a write-mode poll cycle -- the
        auto-stop-after-N-failures logic and restarting write_poll_timer, exactly as the
        old inline loop's finally block did, just triggered by the worker finishing
        instead of falling out of a loop. Deliberately shares _monitoring_failure_count
        with the read-mode poll's own cycle-complete handler, matching the original's
        behavior exactly -- read-mode and write-mode failures were already counted
        against the same auto-stop threshold before this fix, not tracked separately."""
        self._retire_worker(self._write_poll_worker)
        self._write_poll_worker = None
        self._write_poll_in_progress = False

        # Only a fully failed tick (every write tag failed) counts toward auto-stop --
        # one bad tag shouldn't halt polling for the rest.
        if total_count and failed_count == total_count:
            self._monitoring_failure_count += 1
            if self._monitoring_failure_count >= self._monitoring_max_failures:
                self.parent._log(
                    f"Monitoring stopped after {self._monitoring_failure_count} consecutive failed poll(s)"
                )
                self.parent._monitoring_paused_by_disconnect = True
                self.parent._stop_monitoring()
                QMessageBox.warning(
                    self.parent,
                    "Monitoring Stopped",
                    "Monitoring was stopped after repeated Modbus failures on every device. ModbusLens will keep "
                    "trying to reconnect in the background and resume monitoring automatically once it "
                    "succeeds. If it doesn't recover, check each device's tag types, addresses and Unit ID, "
                    "and that the device is online.",
                )
                return
        else:
            self._monitoring_failure_count = 0

        if self.parent.monitoring_active:
            self.parent.write_poll_timer.start(1000)

    def stop_write_poll_worker(self, wait=False):
        """Write-mode counterpart of stop_poll_worker -- see its docstring for the full
        reasoning (non-blocking by default so a still-running worker can finish its
        current tag in the background; wait=True, or wait_for_idle() below, for a hard
        guarantee nothing is still touching self.modbus)."""
        worker = self._write_poll_worker
        self._write_poll_worker = None
        if worker is None:
            return

        worker.stop()
        for signal, slot in (
            (worker.tag_result, self._on_write_tag_poll_result),
            (worker.cycle_complete, self._on_write_poll_cycle_complete),
        ):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

        if wait:
            worker.wait(10000)
        elif worker.isRunning():
            self._retiring_poll_workers.add(worker)
            worker.finished.connect(lambda w=worker: self._retiring_poll_workers.discard(w))

    def stop_poll_worker(self, wait=False):
        """Stop the in-flight poll worker, if any. Non-blocking by default (Stop
        Monitoring button click): self.modbus stays alive either way, so there's nothing
        unsafe about letting a worker finish its current tag in the background --
        disconnecting its signals here is what actually matters, so a late-arriving result
        from a stopped cycle can't resurrect the Tags table or restart monitoring_timer
        after the user asked for it to stop. wait=True additionally blocks until this
        specific worker (not any earlier one still retiring -- see wait_for_idle) has
        actually finished; callers that need a hard guarantee nothing is still touching
        self.modbus (disconnect, Register Scanner's pause) should call wait_for_idle()
        instead, since a *previous* Stop Monitoring click's worker could still be retiring
        in the background when this one starts."""
        worker = self._poll_worker
        self._poll_worker = None
        if worker is None:
            return

        worker.stop()
        for signal, slot in (
            (worker.tag_result, self._on_tag_poll_result),
            (worker.cycle_complete, self._on_poll_cycle_complete),
            (worker.device_unreachable, self._on_poll_device_unreachable),
        ):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

        if wait:
            worker.wait(10000)
        elif worker.isRunning():
            # Keep a strong reference until it actually finishes -- dropping the last
            # Python reference to a still-running QThread is undefined behavior.
            self._retiring_poll_workers.add(worker)
            worker.finished.connect(lambda w=worker: self._retiring_poll_workers.discard(w))

    def wait_for_idle(self, timeout_ms=10000):
        """Block until every poll worker this manager knows about -- the current
        read-mode and write-mode workers, if any, plus any still-retiring ones from an
        earlier non-blocking stop -- has actually finished touching self.modbus. Needed
        before anything that tears down or replaces the shared client (disconnect) or
        starts a second thread against it with no interlock of its own (Register Scanner,
        which relies entirely on everything else being truly stopped first, not on the
        range interlock)."""
        self.stop_poll_worker(wait=False)
        self.stop_write_poll_worker(wait=False)
        for worker in list(self._retiring_poll_workers):
            worker.wait(timeout_ms)

