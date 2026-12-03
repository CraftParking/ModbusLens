import time

from PySide6.QtCore import QThread, Signal


class WriteTagPollWorker(QThread):
    """Runs one Write-mode Tags poll cycle's Modbus reads off the GUI thread. Write-mode
    tags show the device's *current* value so a user can see what's there before deciding
    to write a new one -- this cycle only ever reads, it never writes -- but the read
    itself was still a plain blocking loop on the GUI thread (main_window.py
    `_update_write_tag_values`, pre-2026-08-29), so a single unreachable write-mode
    device could freeze the whole window, the same hazard already fixed for the read-mode
    poll by TagPollWorker (see poll_worker.py).

    Deliberately does not merge adjacent tags into shared block reads the way
    TagPollWorker does for read-mode tags -- this fix's scope is moving the existing
    per-tag reads off the GUI thread, not adding merging on top.

    Takes a snapshot of `modbus`/`tags` at construction, same reasoning as TagPollWorker:
    a disconnect/reconnect swapping out self.modbus mid-cycle must not change what an
    in-flight worker is talking to. The caller is responsible for stopping and waiting on
    this thread before actually tearing down that same client object (see
    MonitoringManager.stop_write_poll_worker/wait_for_idle)."""

    # tag, value (None on failure), elapsed_ms, status ("ok"/"exception"/"busy"), detail, category,
    # tx_bytes, rx_bytes (None on failure)
    # (category is only ever "validation" or "" here -- read_tag_value raises instead of
    # returning None on a wire failure, so there's no separate ModbusClient-categorized
    # failure to distinguish, unlike TagPollWorker's read-mode "read_failed" status)
    #
    # tx_bytes/rx_bytes are captured here, in this thread, immediately after the call that
    # produced them -- last_tx_bytes/last_rx_bytes live on the shared modbus client, and by
    # the time the GUI thread gets around to handling this signal a later tag's read
    # (already underway in this same loop) may have overwritten them, misattributing one
    # tag's actual wire bytes to a different tag's Raw Data row. Same reasoning already
    # applied to last_error/last_error_category in TagPollWorker/_display_raw_data.
    tag_result = Signal(dict, object, float, str, str, str, object, object)
    cycle_complete = Signal(int, int)  # failed_count, total_count

    def __init__(self, tags, modbus, offset_of, read_tag_value, validate_tag, reserve_range, release_range,
                 link_gaps=None):
        super().__init__()
        self.tags = tags
        self.modbus = modbus
        self.offset_of = offset_of
        self.read_tag_value = read_tag_value
        self.validate_tag = validate_tag
        self.reserve_range = reserve_range
        self.release_range = release_range
        # Same per-link pacing as the read-mode worker: {link_key: ms} minimum quiet time
        # between two wire requests on one link.
        self.link_gaps = link_gaps or {}
        self._link_last_request_end = {}
        self.should_stop = False

    def stop(self):
        self.should_stop = True

    def run(self):
        failed_count = 0

        for tag in self.tags:
            if self.should_stop:
                break

            try:
                self.validate_tag(tag, "read")
                offset = self.offset_of(tag)
            except Exception as e:
                failed_count += 1
                self.tag_result.emit(tag, None, 0.0, "exception", str(e), "validation", None, None)
                continue

            request_range = {
                "operation": "read", "space": tag["type"],
                "start": offset, "end": offset + tag["count"] - 1, "unit": tag.get("unit"), "tag": tag["name"],
                # the wire this request travels -- without it the range would conflict
                # conservatively with every other poller (the old global-busy behavior)
                "link": tag.get("link"),
            }
            if not self.reserve_range(request_range):
                # Matches the pre-threading behavior exactly: a busy range is skipped
                # without counting toward the cycle's failed_count -- auto-stop only ever
                # cared about genuine read failures, not transient interlock contention.
                self.tag_result.emit(tag, None, 0.0, "busy", "", "busy", None, None)
                continue

            client = tag.get("client") or self.modbus
            block_link = tag.get("link")
            gap_s = (self.link_gaps.get(block_link, 0) / 1000.0
                     if block_link is not None else 0.0)
            if gap_s:
                last_end = self._link_last_request_end.get(block_link)
                if last_end is not None:
                    wait = last_end + gap_s - time.perf_counter()
                    if wait > 0:
                        time.sleep(wait)

            start_time = time.perf_counter()
            try:
                value = self.read_tag_value(tag, modbus=client)
            except Exception as e:
                tx_bytes = getattr(client, "last_tx_bytes", None)
                rx_bytes = getattr(client, "last_rx_bytes", None)
                self.release_range(request_range)
                # A failed request still occupied the wire -- stamp it so the next one
                # on this link still honors the gap.
                if block_link is not None:
                    self._link_last_request_end[block_link] = time.perf_counter()
                failed_count += 1
                self.tag_result.emit(tag, None, 0.0, "exception", str(e), "validation", tx_bytes, rx_bytes)
                continue
            tx_bytes = getattr(client, "last_tx_bytes", None)
            rx_bytes = getattr(client, "last_rx_bytes", None)
            self.release_range(request_range)
            elapsed_ms = (time.perf_counter() - start_time) * 1000
            if block_link is not None:
                self._link_last_request_end[block_link] = time.perf_counter()

            self.tag_result.emit(tag, value, elapsed_ms, "ok", "", "", tx_bytes, rx_bytes)

        self.cycle_complete.emit(failed_count, len(self.tags))
