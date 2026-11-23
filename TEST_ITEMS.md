# Code-Review Test Items

Generated from a static dead-code / bug scan of the codebase (2026-11). This machine
has no Python runtime yet, so none of these have been verified by execution — each
item below is a *diagnosed static finding* promoted to a test item instead of an
unchecked fix. Verify on real hardware/serial links before trusting any related feature.

## Part 1 — Fixed on this branch (verify the fix)

| # | Area | What changed | How to verify |
|---|------|--------------|---------------|
| 1 | `core/modbus_client.py` | `_discard_stale_input` now restores the socket's blocking/timeout state after draining stale bytes; previously the shared TCP client stayed non-blocking for its whole life. | TCP connection, force a stale-byte event (dump bytes into the socket from another master/gateway), confirm subsequent reads still time out properly (not instant `BlockingIOError`) and pulls still work. |
| 2 | `requirements.txt` | pymodbus pinned to `>=3.10.0,<4` (code uses `device_id=` and `FramerType`, added in 3.10; previously any 3.0–3.9 install raised `TypeError` on every request). | Fresh venv from requirements; run `python main.py`, connect, do one read. |
| 3 | `core/modbus_client.py` | FC22 `mask_write_register` now respects Min/Max write bounds (conservative: rejects any mask that *could* move the register outside the bound under some current content). | Set a bound on a holding register, then Mask-Write a bit that would cross the bound — expect rejection with category `rejected`; a mask provably inside the bound should still pass. |
| 4 | `gui/device_links.py` | Serial clients always get a `fast_lan_mode` attribute (False), so a poll worker's reachability gate can't inherit another device's flag. | Multi-device setup: one TCP device with Fast LAN Mode ON + one serial device; confirm serial tags poll normally and never get skipped as "unreachable". |
| 5 | `gui/monitoring/write_poll_worker.py` | Wire bytes now captured from the client actually used for the read (per-tag client), and wire failures categorize as `other` instead of `validation`. | Multi-device setup, check Raw Data tab shows the right device's TX/RX bytes for Write-mode refresh reads. |
| 6 | `gui/monitoring/monitoring_manager.py` | `busy`/`unreachable` poll results no longer overwrite Read Value with "ERROR" and no longer append ERROR rows to the CSV log every cycle. | Turn on CSV logging, block the interlock (start a Scanner over the same connection), confirm log gets one informational line, not an ERROR row per tag per cycle. |
| 7 | `gui/network/network_diagnostics.py` | ARP-table fallback IP byte order fixed (`'<I'`, addresses were byte-reversed); TCP-path socket leak on failure fixed. | On Windows without Npcap, run ARP-table discovery; confirm found IPs are not octet-reversed. Also confirm FD count doesn't grow across failed "Run Tests". |
| 8 | `find_devices.py`, `serial_discovery.py`, `main_window.py` | Close buttons now route through `closeEvent` cleanup; app close also stops `network_diagnostics` and `find_devices` scans, so a continuous scan thread can't outlive the window. | Start a Discover Devices scan, close the app immediately — expect clean exit, no "QThread: Destroyed while thread is still running". |
| 9 | `gui/diagnostics/frame_viewer.py` | Exception code 0x07/0x08 names corrected (0x07 = Negative Acknowledge, added missing 0x08 = Memory Parity Error). | Decode a frame with exception code 7 or 8 in the Frame Viewer. |
| 10 | `gui/widgets/server_widget.py` | Data Space combo -> `_load_view` signature mismatch fixed (`TypeError` on every change); gateway start failure now releases the downstream COM port; dead `_GATEWAY_*_FUNC_CODES` removed. | Start a Server in Simulate mode, switch Data Space dropdown — view must reload. In Gateway mode, point at a bad host/port: after failure, the COM port must be free (another app can open it). |
| 11 | `gui/widgets/overview_widget.py` | `UnitSweepWorker.run()` now always emits `done` (even on exception), so the sweep dialog can't wedge on "Stop". | Sweep against a serial device and unplug it mid-sweep — dialog must recover. |
| 12 | `gui/widgets/trend_widget.py` | Detached placeholder widget now deleted (no leak per detach/undock); From/To jump now clamped to the 7-day max like `_zoom`. | Arbitrary detach/dock cycles, monitor with task manager/GDI objects. Jump to a >7-day From/To range. |
| 13 | `gui/main_window.py` | "Remove All Tags" now clears Bit View bookkeeping (`tag_bit_rows`, `expanded_bit_tags`, `_bit_child_last_raw`) like the other wipe paths; dead duplicate `setEnabled(False)` and dead `apply_theme` alias removed. | Create tags with inline bit rows expanded, Remove All, add new tags, expand bits again — no ghost ⤷ glyph rows / wrong repaints. |
| 14 | `gui/zoom.py` | Pure horizontal Ctrl+wheel no longer counts as a zoom-out step. | Ctrl+trackpad horizontal pan over a log — font must not shrink. |
| 15 | `gui/theme.py` | Arrow-icon PNGs regenerated once per mode per process instead of on every style lookup (GUI-thread disk I/O removed); results unchanged. | Switch Light/Dark, restart, confirm combo arrows still render correctly. |
| 16 | `build_appimage.py` | Added the `matplotlib/tkinter/_tkinter` exclusions `build_exe.py` already had (scapy's optional plotting helper pulls a tkinter runtime hook that fails AppImage launch). | Rebuild AppImage on Linux and launch it. |
| 17 | Dead code removed: `_monitoring_read_value_cache` (monitoring_manager), `referenced_names` (calc_tags), `LinkPool.client_for` (device_links), `identify_device` (device_identification) | — | — |

## Part 2 — Deferred findings (NOT fixed; validate before touching)

1. **GUI-thread blocking reconnect (device_links/watchdog).** `watchdog_tick` runs a full blocking `connect()` inside a GUI-thread QTimer tick; each attempt against a dead endpoint can freeze the window for seconds. Fix means moving retries into the poll workers or a dedicated thread — needs redesign + testing, so left alone.
   *Test idea:*disconnect the network cable of a dead device with auto-reconnect on, and measure UI freezes per retry tick.
2. **Data Decoder whole-list word-swap (data_decoder, CDAB/DCBA).** For multi-value pastes, U32/U64 rows come out with value groups reversed relative to the app's own `_decode_register_values`. Fix requires re-aligning the per-group swap with main_window's math; verify against a known multi-register value first.
   *Test idea:* paste two consecutive U32 values (e.g. 1000, 2000) as hex, compare CDAB/DCBA rows with a Tag row showing the same address.
3. **Progress double-decrement (network_diagnostics `_stop_identify` vs `_on_identify_finished`).** A stopped worker that still emits can double-decrement progress counters → wrong "N remaining" text. Benign cosmetic.

4. **Fast-LAN probe timeout mutation from sweep thread (overview_unit sweep / shared client).** The sweep temporarily rewrites the shared link client's timeout from a worker thread with no lock; concurrent reads of the same link may run with the sweep timeout. Needs a lock or per-call timeout design.
5. **Community profile fetch race (device_profiles).** Two overlapping fetches connect old+new workers to the same slots; a slow first response can overwrite fresh results. Needs a token guard.
6. **Script register write silent truncation (script_widget WRITE path).** `WRITE HR 5 = 70000` masks to 4464 without warning, unlike the Address Table's strict validation. Decisions needed (warn vs reject) before changing.
7. **Server start 300 ms race (server_widget).** A listener that dies just after 0.3 s reports Running; a slow-but-fine bind reports Failed. Needs a proper handshake rather than a sleep.
8. **Serial Discovery combo labels while scanning** — results mislabel if the user changes port/framer combos mid-sweep (Apply inherits the wrong value). Cheap fix (disable combos during scan), just needs a UI decision.
9. **Hygiene (no behavior change):** `asset bloat in exe (--add-data=assets assets ships ~5.5MB README screenshots; only icon.ico is used at runtime)`; redundant `--hidden-import=gui.*` entries under `--collect-submodules`; onedir output built by CI then discarded; installer version hand-duplicated vs `__version__`; stale doc references to `notes.md` / `build_deb.py`; `notes.md`-style comments in 5 files; potentially-dead counters `foreign_replies_skipped` / `stale_bytes_discarded`; unused widget API `DeviceSelector.set_device`, `StatusIndicator.set_connection_info`, `DeviceCard.set_active`.
10. **Runtime gaps only a real test run can cover:** no Python on this machine yet, so nothing here has been executed — `py_compile`/pytest/import smoke tests must run once a Python 3.10+ environment(PySide6, pymodbus ≥3.10) exists.
