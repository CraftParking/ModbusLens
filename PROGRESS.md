# Progress

Branch: vibe/serial-polling (based on vibe/tags-table-model-view, PR #20 not merged yet)
Handoff: serial / multi-device polling (per-link lock, offline back-off, per-connection
interval + min gap, cycle readout, offline tests).

## Done
- Surveyed the interlock (`_reserve_range`/`_release_range` + global `_modbus_busy`),
  `device_links.py` (LinkPool, link_key, DeviceView), the read/write poll workers,
  read merging, device stats/chips, Connection Settings dialog flow, devices JSON
  persistence.

## Next
- Task 1: per-link lock (link identity = device_links.link_key tuple; ranges carry an
  optional "link"; unknown link on either side = conservative conflict = old global
  behavior).

## Decisions (decided instead of asking; owner is away)
- Link identity in ranges is the link_key() TUPLE (not id(client)): the GUI side
  (_operation_range) and the worker side (poll_worker request ranges) must agree on one
  identity space, and link_key is derivable on both from the device's connection.
- Ranges without a usable link (Address Table, Trend, Script, Register Scanner legacy
  paths) conflict with everything -- exactly today's global-busy semantics -- so no tool
  loses its interlock guarantee. Enhancing those to link-aware is left out of scope on
  purpose.
- update_write_tag_values' global `_modbus_busy` early-return is dropped: the per-block
  interlock (with its BUSY_WAIT_S wait and per-tag "busy" result) is the real guard now.

## Measured numbers
All from tools/table_bench/poll_bench.py (fake devices, 20-25 ms/request), run on this
branch vs the true base 6ff4a62 (main tip before Task 1 -- f3660ce predates the owner's
own poll-rate fix, so it is NOT a fair "before"):
- Same line, 1/5/10 devices: 6.7 / 22 / 31 req/s -- IDENTICAL before and after. Expected:
  one poll worker thread serves all links, so raw throughput for this shape doesn't
  change; the wins are scheduling fairness, back-off and cross-poller freedom.
- Separate links, 1/5/10 devices: 6.7 / 23 / 30 req/s -- same totals, same reason.
- Mixed intervals (the headline): BEFORE, one global interval had to serve both links
  (1000 ms compromise): fast link 1.09 req/s. AFTER, Fast=100 ms / Slow=5000 ms per
  connection: fast link 6.55 req/s (6x), slow link 0.18 req/s (its own cadence).
- Dead device (fast LAN, 0.2 s timeout): BEFORE the healthy device ran at 3.0 req/s
  forever (every cycle serializes behind the dead device's timeout; with default
  1.5 s x (1 retry+1) that stall is ~3 s per cycle). AFTER: healthy cycle 224 ms during
  the 2 failing cycles, then back-off skips the dead device and the healthy device
  returns to 7.5 req/s with a 21 ms cycle, monitoring stays active.
- Write-mode readback on a second link: no measurable change at 25 ms request times
  (5/5 polls on both versions); the removed global-busy early-return matters when
  in-flight requests are long, and the write worker's interlock ranges now carry their
  link so a read cycle on another link can't block them.

## Task log
- Task 4 DONE: cycle readout label "Cycle N ms · R polls/s" next to the Tags interval
  spin box, fed by MonitoringManager at each cycle end (_cycle_start stamped at cycle
  launch; wire time attributed to every link the cycle covered in _link_cycle_ms; the
  label reports the link with the shortest full period = cycle + its own interval, with
  the achieved rate 1000/period). One-line warning "(interval shorter than the cycle
  time)" in the warning color when a link's interval < the cycle time it experiences.
  Label resets to "Cycle --" on Start Monitoring. Verified: readout sanity script
  (period-based link pick, warning path), 81/81 tests, compileall, gui_write_test.
- Task 3 DONE: per-connection "Poll interval (ms)" + "Min. gap between requests (ms)" in
  Connection Settings (spin boxes with "Auto" special value -1 -> None -> follow global
  Tags-tab spin / mode-default gap 0 TCP + 5 serial). Stored in connection dicts via
  CONNECTION_FIELDS += poll_interval_ms/min_gap_ms (DEFAULT None; normalize_connection
  int-coerces non-None); old devices.json files normalize to None and load unchanged.
  Scheduling rebuilt per link in monitoring_manager: _link_settings (max interval across
  a link's devices, slowest wins; max explicit gap else mode default), _link_poll due
  times, update_monitored_data only cycles links whose next_due arrived, timer tick =
  fastest link's interval (effective_tick_ms; = spin until schedule built, i.e. old
  behavior at start). Cycle end advances only the links that participated
  (_advance_link_schedule): period = cycle time + interval, per link -- same rhythm as
  before, now per link. Min gap enforced in BOTH poll workers ({link: ms} map, sleep
  until last request end + gap before the next wire request on that link; cached reads
  and failures stamp too). Decision: write-mode readback keeps its fixed 1 s timer (only
  back-off + gap apply) -- per-connection interval governs the main read cycle;
  documented in the PR. Verified: settings/gap/due-time sanity script, 81/81 tests,
  gui_write_test identical.
- Task 2 DONE: offline back-off in monitoring_manager (_update_backoff/_device_backed_off
  + constants BACKOFF_AFTER=3, BACKOFF_START_S=10, BACKOFF_MAX_S=60). Trigger = 3
  consecutive "no_response" cycle statuses (a cycle where the device answered ANYTHING --
  online/partial/even a Modbus exception -- lifts it, since an exception still proves a
  live responder). Read-poll AND write-poll filters skip a device while time < next_retry;
  on the next actual attempt the delay doubles (capped 60 s) on failure or clears on
  first success. Manual Connect/Read untouched (they never call _device_backed_off).
  Overview chip: new "backoff" status word (STATUS_LABELS + status_color), card label
  "Not responding, retrying every N s" via new status_text override on DeviceCard.
  Decision: if back-off filtering empties the tag list entirely (only device is dead),
  monitoring stays ACTIVE and keeps ticking (retrying at the back-off cadence) instead of
  tripping the all-tags-failed auto-stop -- the old auto-stop would have killed polling
  forever on a one-device setup; this matches the handoff's "poll it only every backoff_s".
  Verified: state-machine sanity script (3 strikes->10->20->40->60 cap; success lifts;
  exception never backs off), 81/81 tests, gui_write_test identical.
- Task 1 DONE (commit "Task 1: per-link interlock ..."): `_device_link_key()` helper in
  device_manager; tag dicts + `_operation_range` + poll_worker request ranges carry
  "link"; `_reserve_range` now loops `_ranges_conflict` over `_active_ranges` (same link =
  conflict, unknown link = conflict, different links = only `_ranges_overlap`); global
  `_modbus_busy` flag removed (init, reserve/release, monitoring_manager's write-poll
  early-return). Verified: compileall OK, 77/77 tests OK, `gui_write_test.py .` output
  identical (incl. "Ghost" device-not-connected case), sim_server still running.

## Task log
- Task 5 DONE: tests/test_serial_polling.py (9 tests, offline) -- interlock conflict
  rules as unit tests; same-link requests never overlap (server-side timestamps from
  tools/table_bench/fake_device.py, a raw Modbus TCP simulator with per-request timing
  logs, delay and "dead" modes); two links poll at their own intervals (fast link 8+
  reads vs slow link <=2 in 2 s, fast cycle never waits on the slow link); dead device
  backs off (constants shortened for the test) and the healthy device returns to full
  speed while monitoring stays alive; old-format devices.json loads with the new keys
  unset and link identity unchanged; writes go only through their own device's link and
  read back verified. Also: gui_write_test.py output identical; full suite 90/90;
  poll_bench.py added and run on both versions for the report numbers. RTU over TCP
  (the repo's existing stand-in) covers serial framing; real RS-485 timing and USB
  adapters remain untested.

## Branch bookkeeping
- PR #20 was squash-merged (ff37643) and the owner pushed 3 follow-up commits (poll-rate
  shared-cache fix, device strip, profiles UI), so the branch was rebuilt: Task 1 commit
  cherry-picked onto origin/main as 2f579b2 (the original 10 tags commits are already in
  main; a full rebase replayed them and conflicted). Re-verified after the move: 81/81
  tests, gui_write_test identical. Draft PR: #21.

## Open risks / known gaps
- Real RS-485 timing / USB adapters can't be tested here; RTU-over-TCP framer is the
  stand-in for serial framing (pymodbus serial port emulation is not available offline).
