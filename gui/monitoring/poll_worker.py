import time

from PySide6.QtCore import QThread, Signal

from .read_merge import merge_tag_reads


def _read_block(modbus, plan):
    modbus = plan.get("client") or modbus
    unit = plan.get("unit")
    if plan["type"] == "Coil":
        return modbus.read_coils(plan["start"], plan["count"], unit_id=unit)
    if plan["type"] == "Discrete Input":
        return modbus.read_discrete_inputs(plan["start"], plan["count"], unit_id=unit)
    if plan["type"] == "Holding Register":
        return modbus.read_registers(plan["start"], plan["count"], unit_id=unit)
    return modbus.read_input_registers(plan["start"], plan["count"], unit_id=unit)


class TagPollWorker(QThread):
    """Runs one Tag Monitoring poll cycle's Modbus reads off the GUI thread, so a single
    unreachable device blocks this worker for timeout*retries seconds instead of freezing
    the whole window every poll cycle. Mirrors AddressScanWorker's split: only the
    blocking wire I/O and pure logic (address validation, read merging, the busy/overlap
    interlock, Fast LAN Mode's reachability check) happen here; every widget-touching side
    effect (table updates, System Log lines, Raw Data display) is left to the GUI thread,
    via signals.

    Coalesces adjacent/overlapping same-type tags into shared block reads (see
    read_merge.merge_tag_reads) before issuing anything on the wire -- on a slow serial
    link, N individually-addressed tags covering a contiguous register range become one
    request instead of N. Each tag still gets its own tag_result signal, sliced back out
    of whichever block covered it, so callers never need to know merging happened.

    Takes a snapshot of `modbus` and `tags` at construction time rather than reaching back
    into the main window's live attributes on every tag -- a disconnect/reconnect that
    swaps out self.modbus mid-cycle must not change what this in-flight worker is talking
    to. The caller is responsible for stopping and waiting on this thread before actually
    tearing down that same client object (see MonitoringManager.stop_poll_worker)."""

    # tag, value (None on failure), elapsed_ms, status ("ok"/"read_failed"/"exception"/"busy"/"unreachable"), detail,
    # category ("" on success, else "connection"/"timeout"/"device_exception"/"validation"/"busy"/"other" -- see
    # ModbusClient._set_error and MonitoringManager.tag_error_counts), tx_bytes, rx_bytes (None where nothing
    # went out on the wire for this tag: a cached-block reuse, or a failure before any transaction started)
    tag_result = Signal(dict, object, float, str, str, str, object, object)
    device_unreachable = Signal(str)  # Fast LAN Mode: device name; once per link per cycle, at most
    cycle_complete = Signal(int, int)  # failed_count, total_count

    BUSY_WAIT_S = 1.5  # how long a block waits for another poller (Address Table, Trend) to finish
    BUSY_POLL_S = 0.02

    def _reserve_with_wait(self, request_range):
        """Take the shared interlock, waiting briefly while another poller -- Address
        Table live monitoring or Trend, on the GUI thread -- has a request in flight, so
        running them side by side just takes turns instead of skipping this block."""
        deadline = time.perf_counter() + self.BUSY_WAIT_S
        while True:
            if self.reserve_range(request_range):
                return True
            if self.should_stop or time.perf_counter() >= deadline:
                return False
            time.sleep(self.BUSY_POLL_S)

    def __init__(self, tags, modbus, offset_of, validate_tag, reserve_range, release_range,
                 device_reachable, fast_lan_mode, shared_cache=None, link_gaps=None):
        super().__init__()
        self.tags = tags
        self.modbus = modbus
        self.offset_of = offset_of
        self.validate_tag = validate_tag
        self.reserve_range = reserve_range
        self.release_range = release_range
        self.device_reachable = device_reachable
        self.fast_lan_mode = fast_lan_mode
        self.shared_cache = shared_cache
        # {link_key: ms} -- minimum quiet time between two wire requests on the same
        # link (slow meters need breathing room). Keyed by the same link_key tuple the
        # request ranges carry. Cached-block reads never touch the wire, so they don't
        # update (or wait for) the gap.
        self.link_gaps = link_gaps or {}
        self._link_last_request_end = {}  # link_key -> perf_counter() at the request's end
        self.should_stop = False

    def stop(self):
        self.should_stop = True

    def run(self):
        failed_count = 0

        # Validate every tag individually first, exactly like the old per-tag loop did --
        # one tag's bad address/count must only fail that tag, never its neighbors, so a
        # failing tag is excluded from merging rather than poisoning whatever block it
        # would have joined.
        valid_tags = []
        for tag in self.tags:
            try:
                self.validate_tag(tag, "read")
                valid_tags.append(tag)
            except Exception as e:
                failed_count += 1
                self.tag_result.emit(tag, None, 0.0, "exception", str(e), "validation", None, None)

        plans = merge_tag_reads(valid_tags, self.offset_of)

        unreachable_links = set()  # Fast LAN Mode: links found unreachable this cycle
        for plan in plans:
            if self.should_stop:
                break
            client = plan.get("client") or self.modbus
            link = id(client)

            if link in unreachable_links:
                failed_count += len(plan["members"])
                for tag, _local_offset in plan["members"]:
                    self.tag_result.emit(tag, None, 0.0, "unreachable", "", "connection", None, None)
                continue

            block_start = plan["start"]
            block_end = plan["start"] + plan["count"] - 1
            cached_values = (
                self.shared_cache.get(plan["type"], block_start, block_end, unit=plan.get("unit"), link=link,
                                      requester="tags")
                if self.shared_cache else None
            )

            tx_bytes = rx_bytes = None
            if cached_values is not None:
                # Trend already read this exact range moments ago -- reuse it instead of
                # a second wire round-trip. No interlock reservation needed: nothing here
                # touches the wire.
                block_values = cached_values
                elapsed_ms = 0.0
            else:
                request_range = {
                    "operation": "read", "space": plan["type"], "start": block_start, "end": block_end,
                    "unit": plan.get("unit"), "tag": f"Merged[{plan['type']}] x{len(plan['members'])}",
                    # The wire this block will travel -- tags built by
                    # _monitoring_tags_from_store carry their device's link_key tuple, so
                    # _reserve_range can serialize requests per link instead of globally.
                    # None (legacy single-connection tags) keeps the conservative
                    # conflict-with-everything behavior.
                    "link": plan["members"][0][0].get("link"),
                }
                if not self._reserve_with_wait(request_range):
                    failed_count += len(plan["members"])
                    for tag, _local_offset in plan["members"]:
                        self.tag_result.emit(tag, None, 0.0, "busy", "", "busy", None, None)
                    continue

                block_link = request_range.get("link")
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
                    block_values = _read_block(self.modbus, plan)
                finally:
                    self.release_range(request_range)
                elapsed_ms = (time.perf_counter() - start_time) * 1000
                if block_link is not None:
                    self._link_last_request_end[block_link] = time.perf_counter()
                # Captured now, in this thread, right after the call that produced them --
                # last_tx_bytes/last_rx_bytes (like last_error/last_error_category below)
                # live on the shared modbus client, and by the time the GUI thread gets
                # around to handling this signal a later block's read (already underway in
                # this same loop) may have overwritten them, misattributing this block's
                # actual wire bytes to a different block's Raw Data row.
                tx_bytes = getattr(client, "last_tx_bytes", None)
                rx_bytes = getattr(client, "last_rx_bytes", None)

                if block_values is None:
                    failed_count += len(plan["members"])
                    last_error = getattr(client, "last_error", None) or ""
                    category = getattr(client, "last_error_category", None) or "other"
                    for tag, _local_offset in plan["members"]:
                        self.tag_result.emit(tag, None, elapsed_ms, "read_failed", last_error, category, tx_bytes, rx_bytes)
                    fast_lan = getattr(client, "fast_lan_mode", self.fast_lan_mode)
                    if fast_lan and not self.device_reachable(client):
                        unreachable_links.add(link)
                        self.device_unreachable.emit(str(plan["members"][0][0].get("device") or ""))
                    continue

                if self.shared_cache:
                    self.shared_cache.put(plan["type"], block_start, block_end, block_values,
                                          unit=plan.get("unit"), link=link, owner="tags")

            for tag, local_offset in plan["members"]:
                value = block_values[local_offset: local_offset + tag["count"]]
                self.tag_result.emit(tag, value, elapsed_ms, "ok", "", "", tx_bytes, rx_bytes)

        self.cycle_complete.emit(failed_count, len(self.tags))
