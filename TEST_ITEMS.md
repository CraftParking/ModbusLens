# Test items -- Tags table (model/view migration, PR #20)

Automated checks ran offscreen (QT_QPA_PLATFORM=offscreen): `python3 -m unittest
discover -s tests` (77 tests), `python3 tools/table_bench/gui_write_test.py .` against
`tools/table_bench/sim_server.py`, plus the live-poll and Enter-write scripts described
in the PR. Manual items below take ~5 minutes with the sim server.

## Data and layout
- [x] Add Tag / Remove Tag / Remove All Tags (characterization suite; end state of
      selection after bulk loads replayed by _tag_bulk_finish).
- [x] Row capture round-trip: edit any cell -> store -> rebuild keeps every value
      (test_add_and_capture_round_trip, CSV export/import equality test).
- [x] Groups: collapsible headers, creation via the Group combo sentinel, reassignment,
      Ungrouped-first ordering, scaling/alarm/bit-name config surviving a regroup
      (test_scaling_alarm_survive_regroup, grouped-order test).
- [x] Inline Bit View child rows: expand/collapse, per-bit names, per-bit write,
      "1/0/true/false" parsing (test_bit_rows_expand_collapse, test_remove_all_clears_bit_state).
- [ ] Manual: expand a Bool Holding-Register tag's Bit View while monitoring, flip bits,
      rename one, collapse.

## Writes
- [x] Write Selected / Write All / Enter-in-cell one-shot write; confirm dialog
      (suppressed in the harness); "Successfully wrote N tag(s)" counts only real
      successes; disconnected-device tag refused by name; writes go only to the tag's own
      device (gui_write_test.py output byte-identical to the pre-migration baseline:
      skip wording, invalid-write wording, no popups; readbacks 1234 / 4321).
- [x] Enter in a Write Value cell writes just that row to its own device (live
      Enter-write script: register reads back 555).
- [ ] Manual: type a value into Write Value, press Enter, watch the confirm dialog and
      the Timestamp column update.

## Live monitoring
- [x] Poll results land in the store and the visible row via dataChanged; alarm styling
      via the model's alarm rows; editor guard keeps a cell being typed in from being
      stomped (live-poll script: read_value 777, raw hex, timestamp set).
- [x] Stale-row relocation after a regroup/remove during an in-flight cycle
      (_relocate_tag matches over the store, not stale indices).
- [x] 0/1-based address toggle converts displayed values, header label updates
      (test_address_mode_conversion).
- [ ] Manual: start monitoring against the sim server, watch Read Value / Raw Hex /
      Timestamp tick, toggle Enabled (polling pauses, manual writes still work).

## Imports / exports
- [x] CSV import/export equality; Save/Load Session; Profile Apply (Local/Community/
      mbmap) and .mbmap import share _apply_imported_tag_rows / _import_additional_tag_rows
      (both bulk-load fast paths keep per-row duplicate-address and scaling semantics).
- [x] Trend recording, scripts referencing tag names, Address Table unaffected (no
      Tags-table API used; suite passes).
- [ ] Manual: apply the largest profile you have; import it twice (duplicate names are
      skipped on the second run); export CSV and diff.

## Performance (table_bench, offscreen, this sandbox)
| N tags | import before | import after | RAM before | RAM after | live widgets before | after |
|---|---|---|---|---|---|---|
| 100 | 9.45 s | 0.01 s | +252.6 MB | +0.2 MB | 13,228 | 0 |
| 1,000 | (minutes) | 0.39 s | -- | +1.4 MB | ~132k | 0 |
| 2,000 | (minutes) | 1.70 s (target <= 3 s) | -- | +3.8 MB (1.9 KB/tag) | ~264k | 0 |
| 5,000 | (minutes) | 9.77 s | +1.6 GB | +8.5 MB (1.7 KB/tag) | 661,400 | 0 |

5,000-tag responsiveness: selectRow 1.0 ms, setCurrentCell 0.32 ms, Comment edit 0.01 ms,
Tag Name edit 0.06 ms (incremental width), scroll jump + repaint 0.01 ms, full poll cycle
5,000 results 132 ms (26 us/tag), startup 0.53 s vs 0.58 s on main.

- [ ] Manual: scroll the 5,000-row table, multi-select, edit cells -- should feel instant.

## Theme / window
- [x] Light/dark theme render through the delegate (theme tests in the suite).
- [ ] Manual: toggle light/dark and zoom with a populated Tags table; selection
      highlight now painted by QTableView itself (no per-cell property dance).
EOF
cd /workspace/github__CraftParking__ModbusLens && git add TEST_ITEMS.md && git commit -q -m "Stage 5: TEST_ITEMS.md checklist for the Tags table (automated + manual items)" && git log --oneline -1