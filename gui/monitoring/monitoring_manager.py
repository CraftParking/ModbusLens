import csv
import math
import os
import socket
import time

from PySide6.QtWidgets import QMessageBox

from modbus_meta import function_code_for
from gui.csv_sanitize import sanitize_csv_row

from .poll_worker import TagPollWorker
from .write_poll_worker import WriteTagPollWorker


class MonitoringManager:
    """Manages Tags monitoring functionality including data caching and synchronization."""

    # Offline back-off: after this many consecutive no-response cycles a device is
    # skipped by the automatic poll loop and retried only every backoff_s, doubling up
    # to BACKOFF_MAX_S. A cycle where the device answered anything at all (online,
    # partial, even a Modbus exception -- that's a live device talking) lifts the
    # back-off. Manual Connect/Read never consult this state.
    BACKOFF_AFTER = 3
    BACKOFF_START_S = 10.0
    BACKOFF_MAX_S = 60.0

    def __init__(self, parent_window):
        # Per-device poll health for the Overview tab, keyed by device name ("" = the
        # connection's own unit): ok/fail tag-read counts, last good read time, latency,
        # last error, the latest cycle's status word, and the offline back-off state
        # (fail_streak / backoff_s / next_retry -- see _update_backoff).
        self.device_stats = {}
        self._cycle_device_results = {}
        # Per-link poll scheduling (Task 3): link_key (or None for the legacy
        # connection's own tags) -> {"interval_ms", "next_due"}. A tick only starts a
        # cycle for links whose next_due has arrived, so a 10 s link and a 200 ms link
        # can share one monitoring_timer without slowing each other.
        self._link_poll = {}
        self._cycle_links = set()
        # Cycle-time measurement (Task 4): when the in-flight cycle started and, per
        # link, how long the last cycle that covered it took on the wire.
        self._cycle_start = None
        self._link_cycle_ms = {}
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
        self.tag_raw_numbers = {}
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
        self._log_writer.writerow(sanitize_csv_row([timestamp, tag["name"], tag["mode"], tag["type"], tag["address"], value_text, raw_hex,
                                    tag.get("device", "")]))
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


    def get_monitoring_tags(self):
        """Get all configured monitoring tags from the tag table.

        Delegates to the main window's store-backed builder: the TagStore (gui/tag_store.py)
        is the data source now; the cell widgets render it and sync back through
        _capture_tag_row. Output shape (including 'row' = the TABLE row) is unchanged."""
        return self.parent._monitoring_tags_from_store()


    def add_monitoring_row(self, tag_name, mode, data_type, address, read_value, write_value, comment, timestamp, raw_hex="", in_alarm=False, engineering_value="", device="", row=None):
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
        model = self.parent._tag_model

        # Find the row for this tag. Callers pass the freshly validated row from
        # _relocate_tag when they have one -- verifying it is O(1); the store scan is
        # the fallback (device is part of a tag's identity).
        target_row = None
        if row is not None and 0 <= row < model.rowCount() and model.kind(row) == "tag":
            rec = model.record(row)
            if (rec.tag_name.strip() == tag_name and rec.tag_type == data_type
                    and rec.address == address
                    and self.parent._row_device(row) == device):
                target_row = row
        if target_row is None:
            for pos, rec in enumerate(self.parent.tag_store):
                if (rec.tag_name.strip() == tag_name and rec.tag_type == data_type
                        and rec.address == address
                        and self.parent._row_device(model.row_of_pos(pos)) == device):
                    target_row = model.row_of_pos(pos)
                    break

        if target_row is None:
            return  # Tag not found in table

        if read_value and not model.editor_active(target_row, 7):
            # Don't stomp on a value the user is actively typing in this field --
            # every poll tick used to unconditionally overwrite it, so any manual
            # edit got wiped out within one poll interval (as little as 200ms) before
            # the user could do anything with it. Resumes live updates the moment the
            # cell editor closes.
            model.set_live_cell(target_row, 7, read_value)
            model.set_alarm(target_row, in_alarm)

        if raw_hex:
            model.set_live_cell(target_row, 8, raw_hex)

        model.set_live_cell(target_row, 12, engineering_value)

        # Only touch the write column if we have something meaningful to show,
        # so polling doesn't stomp on a value the user is currently typing.
        if write_value:
            model.set_live_cell(target_row, 9, write_value)
        elif initial_write_value and not model.record(target_row).write_value:
            model.set_live_cell(target_row, 9, initial_write_value)

        model.set_live_cell(target_row, 11, timestamp)

    # --- Calculated tags --------------------------------------------------------------
    def _remember_number(self, tag, value, engineering_value):
        key = (tag.get("device", ""), tag["name"])
        if tag["type"] in ("Coil", "Discrete Input"):
            raw = value[0] if isinstance(value, list) else value
            raw_number = 1 if raw else 0
        else:
            raw_number = self._decode_numeric_value(tag, value)
        if raw_number is None:
            self.tag_raw_numbers.pop(key, None)
        else:
            self.tag_raw_numbers[key] = raw_number

        number = None
        if engineering_value not in ("", None):
            try:
                number = float(engineering_value)
            except (TypeError, ValueError):
                number = None
        if number is None:
            number = raw_number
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
                                        tag["comment"], timestamp, device=key[0], row=tag["row"])
                self._log_row(tag, log_timestamp, text, "")
                continue
            text = format_value(result)
            self._set_calc_error_tooltip(tag, None)
            self.add_monitoring_row(tag["name"], tag["mode"], tag["type"], tag["address"], text, "",
                                    tag["comment"], timestamp, "", self.check_alarm_number(tag, result),
                                    device=key[0], row=tag["row"])
            self._log_row(tag, log_timestamp, text, "")

    def _set_calc_error_tooltip(self, tag, error):
        self.parent._tag_model.set_read_tooltip(
            tag["row"], f"Calculation error: {error}" if error else None)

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
        self.tag_raw_numbers.clear()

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

    def _scale_factor_dependency_rows(self, tags):
        rows_by_name = {(tag.get("device", ""), tag["name"]): tag["row"] for tag in tags}
        required = set()
        for tag in tags:
            if not tag["enabled"] or tag["mode"] != "Read":
                continue
            config = self.tag_scaling.get(tag["row"]) or {}
            scale_factor = str(config.get("scale_factor") or "").strip()
            if not scale_factor:
                continue
            row = rows_by_name.get((tag.get("device", ""), scale_factor))
            if row is not None:
                required.add(row)
        return required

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
        scale_factor = str(config.get("scale_factor") or "").strip()
        if scale_factor:
            exponent = self.tag_raw_numbers.get((tag.get("device", ""), scale_factor))
            if exponent is None or not math.isfinite(exponent) or int(exponent) != exponent:
                return ""
            exponent = int(exponent)
            if not -323 <= exponent <= 308:
                return ""
            try:
                raw *= 10.0 ** exponent
            except OverflowError:
                return ""
            if not math.isfinite(raw):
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

        self._refresh_link_schedule()
        now = time.monotonic()
        due_links = {link for link, state in self._link_poll.items()
                     if now >= state["next_due"]}
        if not due_links:
            return

        all_tags = self.get_monitoring_tags()
        scale_factor_rows = self._scale_factor_dependency_rows(all_tags)
        tags = [tag for tag in all_tags
                if (tag["row"] in scale_factor_rows or (tag["mode"] == "Read" and tag["enabled"]))
                and tag.get("client") is not None
                and not self.parent._device_paused(tag.get("device", ""))
                and not self._device_backed_off(tag.get("device", ""))
                and tag.get("link") in due_links]
        if not tags:
            return

        self._cycle_links = {tag.get("link") for tag in tags}
        self._cycle_device_results = {}
        self._cycle_start = time.monotonic()
        self._monitoring_poll_in_progress = True
        self.parent.monitoring_timer.stop()
        self._current_poll_timestamp = time.strftime("%H:%M:%S")
        self._current_poll_log_timestamp = time.strftime("%Y-%m-%d %H:%M:%S")

        worker = TagPollWorker(
            tags, self.parent.modbus, self.parent._tag_user_address_to_offset, self.parent._validate_tag_request,
            self.parent._reserve_range, self.parent._release_range,
            self._device_reachable, getattr(self.parent, "fast_lan_mode", False),
            shared_cache=getattr(self.parent, "_shared_read_cache", None),
            link_gaps=self._link_gap_map(),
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
        model = self.parent._tag_model

        def matches(row):
            if model.kind(row) != "tag":
                return False
            rec = model.record(row)
            return (rec.tag_name.strip() == tag["name"]
                    and rec.tag_type == tag["type"]
                    and rec.address == tag["address"]
                    and self.parent._row_device(row) == tag.get("device", ""))

        row = tag["row"]
        if not (0 <= row < model.rowCount() and matches(row)):
            row = next((r for r in model.tag_rows() if matches(r)), None)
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
                tag["comment"], timestamp, raw_hex, in_alarm, engineering_value, device=tag.get("device", ""),
                row=tag["row"]
            )
            self._log_row(tag, log_timestamp, display_value, raw_hex)
            return

        key = (tag.get("device", ""), tag["name"])
        self.tag_numbers.pop(key, None)  # no stale input for calcs
        self.tag_raw_numbers.pop(key, None)
        self.add_monitoring_row(
            tag["name"], tag["mode"], tag["type"], tag["address"], "ERROR", "", tag["comment"], timestamp,
            device=tag.get("device", ""), row=tag["row"],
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
            stats = self.device_stats.setdefault(key, {"ok": 0, "fail": 0})
            stats["status"] = status
            self._update_backoff(key, stats, status)
        self._cycle_device_results = {}

    def _link_settings(self):
        """Effective per-link polling settings: {link_key (or None for tags on the
        legacy connection): {"interval_ms", "min_gap_ms"}}. The interval is the LARGEST
        poll_interval_ms among the devices sharing the link (the slowest meter wins --
        one wire, one pace), falling back to the Tags tab spin for links where no device
        sets its own. The gap is the largest explicit min_gap_ms, falling back to the
        mode default (0 ms TCP / 5 ms serial -- RTU needs turnaround time between
        requests). Rebuilt on demand, so dialog edits and connect/disconnects take
        effect from the next cycle on."""
        spin = getattr(self.parent, "tag_monitoring_interval", None)
        default_interval = spin.value() if spin else 1000
        settings = {}

        def entry(link):
            return settings.setdefault(link, {"interval_ms": None, "min_gap_ms": None})

        for device in self.parent.tag_devices:
            link = self.parent._device_link_key(device["name"])
            conn = self.parent._device_connection(device["name"])
            e = entry(link)
            if conn.get("poll_interval_ms") is not None:
                e["interval_ms"] = max(e["interval_ms"] or 0, conn["poll_interval_ms"])
            if conn.get("min_gap_ms") is not None:
                e["min_gap_ms"] = max(e["min_gap_ms"] or 0, conn["min_gap_ms"])
            elif e["min_gap_ms"] is None:
                e["min_gap_ms"] = 5 if conn["mode"] == "serial" else 0
        # The legacy connection (tags with no device set) always gets an entry, so its
        # tags keep their own due time even when no device is configured.
        legacy = entry(None)
        if legacy["min_gap_ms"] is None:
            legacy["min_gap_ms"] = 0
        for e in settings.values():
            if e["interval_ms"] is None:
                e["interval_ms"] = default_interval
        return settings

    def _refresh_link_schedule(self):
        """Sync _link_poll with the current devices (O(devices), every tick): update each
        link's interval, keep its next_due stamp, drop links that no longer exist."""
        settings = self._link_settings()
        now = time.monotonic()
        for link in list(self._link_poll):
            if link not in settings:
                del self._link_poll[link]
        for link, e in settings.items():
            state = self._link_poll.setdefault(link, {"next_due": now})
            state["interval_ms"] = e["interval_ms"]

    def effective_tick_ms(self):
        """What monitoring_timer should tick with: the FASTEST link's interval, since
        each tick checks per-link due times and only polls the links that are due (a
        slower link simply isn't due yet). Falls back to the Tags tab spin while
        monitoring is off or nothing has been scheduled yet -- which is exactly the old
        single-interval behavior."""
        spin = getattr(self.parent, "tag_monitoring_interval", None)
        base = spin.value() if spin else 1000
        if not self.parent.monitoring_active or not self._link_poll:
            return base
        return min(state["interval_ms"] for state in self._link_poll.values())

    def _link_gap_map(self):
        """{link_key: min_gap_ms} for the poll workers -- only links with a real gap."""
        return {link: e["min_gap_ms"] for link, e in self._link_settings().items()
                if e["min_gap_ms"]}

    def _update_cycle_readout(self):
        """Feed the 'Cycle ...' label next to the Tags tab's interval spin box: the last
        finished cycle's wire time, the achieved poll rate for the fastest link (period
        = its interval + the cycle time it experiences), and a warning when that link's
        interval is shorter than the cycle -- i.e. the user has asked for a pace the wire
        time can't deliver. No-op (label untouched) when monitoring isn't running."""
        label = getattr(self.parent, "_cycle_readout_label", None)
        if label is None or not self.parent.monitoring_active:
            return
        candidates = [(link, ms, self._link_poll[link]["interval_ms"])
                      for link, ms in self._link_cycle_ms.items()
                      if self._link_poll.get(link, {}).get("interval_ms") is not None]
        if not candidates:
            return
        # The "fastest" link is the one with the shortest full period (cycle + its own
        # interval) -- that's the rate the label reports, and the link whose interval
        # vs cycle time comparison makes sense for the warning.
        link, cycle_ms, interval_ms = min(candidates, key=lambda item: item[1] + item[2])
        period_ms = cycle_ms + interval_ms
        text = f"Cycle {cycle_ms:.0f} ms · {1000.0 / period_ms:.1f} polls/s"
        warn = interval_ms < cycle_ms
        if warn:
            text += "  (interval shorter than the cycle time)"
        label.setText(text)
        colors = getattr(self.parent, "_c", None) or {}
        label.setStyleSheet("color: {}; font-weight: normal;".format(
            colors.get("log_warning", "#EF6C00") if warn else colors.get("text_secondary", "#666666")))

    def _advance_link_schedule(self):
        """After a cycle: each link it covered is next due interval_ms after the cycle's
        END -- the same quiet-gap-after-the-cycle rhythm the old global timer had
        (period = cycle time + interval), now per link. Links not in the cycle keep
        waiting for their own due time."""
        now = time.monotonic()
        for link in self._cycle_links:
            state = self._link_poll.get(link)
            if state:
                state["next_due"] = now + state["interval_ms"] / 1000.0
        self._cycle_links = set()

    def _update_backoff(self, key, stats, status):
        """Offline back-off bookkeeping, driven by the per-device cycle status word. A
        no_response cycle extends the failure streak; from BACKOFF_AFTER consecutive
        ones the device is only retried every backoff_s (10 s, doubling to 60 s). Any
        cycle where the device answered -- even with a Modbus exception, which still
        proves a live responder -- resets the streak and lifts the back-off. "busy"
        results never get here (interlock contention says nothing about the device), and
        a backed-off device skipped by the poll filter produces no results at all, so
        its state simply persists until its next actual attempt."""
        if status == "no_response":
            streak = stats.get("fail_streak", 0) + 1
            stats["fail_streak"] = streak
            if streak < self.BACKOFF_AFTER:
                return
            was = stats.get("backoff_s") or 0.0
            delay = self.BACKOFF_START_S if not was else min(was * 2, self.BACKOFF_MAX_S)
            stats["backoff_s"] = delay
            stats["next_retry"] = time.time() + delay
            if not was:
                self.parent._log(f"{key}: no response {streak} cycles in a row -- backing off, "
                                 f"retrying every {delay:.0f} s")
            elif delay != was:
                self.parent._log(f"{key}: still no response -- retry interval now {delay:.0f} s")
        else:
            if stats.get("backoff_s"):
                self.parent._log(f"{key}: responding again -- back-off lifted")
            stats["fail_streak"] = 0
            stats.pop("backoff_s", None)
            stats.pop("next_retry", None)

    def _device_backed_off(self, device):
        """True while `device` is in its offline back-off window: it has hit
        BACKOFF_AFTER consecutive no-response cycles and time.time() hasn't reached its
        next_retry stamp yet. The automatic poll loops (read and write mode) filter such
        devices out so their timeouts never delay healthy devices; once next_retry
        arrives the device is polled again, which either lifts the back-off (first
        success) or doubles the interval. Manual Connect/Read never call this."""
        stats = self.device_stats.get(device or "")
        if not stats or not stats.get("backoff_s"):
            return False
        return time.time() < stats.get("next_retry", 0)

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

    def _refresh_scale_factor_values(self):
        for tag in self.get_monitoring_tags():
            config = self.tag_scaling.get(tag["row"]) or {}
            if not str(config.get("scale_factor") or "").strip():
                continue
            key = (tag.get("device", ""), tag["name"])
            raw = self.tag_last_raw.get(tag["row"])
            if key in self.tag_raw_numbers and raw is not None:
                engineering = self.compute_engineering_value(tag, raw)
            else:
                engineering = ""
            self.parent._tag_model.set_live_cell(tag["row"], 12, engineering)
            if engineering:
                self._remember_number(tag, raw, engineering)
            else:
                self.tag_numbers.pop(key, None)

    def _on_poll_cycle_complete(self, failed_count, total_count):
        """GUI-thread handler for the end of a poll cycle -- the auto-stop-after-N-failures
        logic and restarting monitoring_timer, exactly as the old inline loop's finally
        block did, just triggered by the worker finishing instead of falling out of a loop."""
        self._retire_worker(self._poll_worker)
        self._poll_worker = None
        self._monitoring_poll_in_progress = False
        if self._cycle_start is not None:
            # The cycle's wire time is shared by every link it covered -- they were
            # served by that one worker run. A link absent from this cycle keeps its
            # previous measurement.
            cycle_ms = (time.monotonic() - self._cycle_start) * 1000.0
            for link in self._cycle_links:
                self._link_cycle_ms[link] = cycle_ms
            self._cycle_start = None
        self._commit_device_cycle()
        self._advance_link_schedule()
        self._refresh_scale_factor_values()
        self._update_calc_tags()
        self._update_cycle_readout()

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
            self.parent.monitoring_timer.start(self.effective_tick_ms())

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

        tags = [tag for tag in self.get_monitoring_tags()
                if tag["mode"] == "Write" and tag["enabled"] and tag.get("client") is not None
                and not self.parent._device_paused(tag.get("device", ""))
                and not self._device_backed_off(tag.get("device", ""))]
        if not tags:
            return

        self._write_poll_in_progress = True
        self.parent.write_poll_timer.stop()
        self._current_write_poll_timestamp = time.strftime("%H:%M:%S")

        worker = WriteTagPollWorker(
            tags, self.parent.modbus, self.parent._tag_user_address_to_offset, self.parent._read_tag_value,
            self.parent._validate_tag_request, self.parent._reserve_range, self.parent._release_range,
            link_gaps=self._link_gap_map(),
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
                tag["comment"], timestamp, raw_hex, device=tag.get("device", ""), row=tag["row"]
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

