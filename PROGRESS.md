# Progress
Branch: vibe/tags-table-model-view   Last update: Stage 2 complete
Repo: CraftParking/ModbusLens. Brief: `docs/handoff-tags-table.md` (also in this branch).

## Done
- Stage 2 (data in the store, old widgets as the view):
  - `ModbusGUI.tag_store` created in `__init__`; the store mirrors the table 1:1 (store
    position i == the i-th TAG row, i.e. excluding group headers and inline bit rows --
    helpers `_tag_table_rows` / `_store_pos_map`).
  - `_add_monitoring_tag` adds a record (O(1) for appends); `_remove_tag_rows` removes by
    precomputed positions; `_move_tag_row` removes then re-adds at the new position;
    the three wipe points (`_rebuild_tag_table_grouped`, Remove All,
    `_apply_imported_tag_rows`) clear the store and let the re-adds repopulate it.
  - `_capture_tag_row` is now read-through: it syncs captured widget values into the store
    (optional precomputed `pos_map` so bulk callers stay O(N)).
  - `monitoring_manager.get_monitoring_tags()` delegates to `ModbusGUI._monitoring_tags_from_store()`:
    poll/write dicts are now built FROM THE STORE (identical shape, 'row' still the table row).
    The old widget walk is kept as `_get_monitoring_tags_legacy_widget_walk` (uncalled) until
    Stage 3 deletes it.
  - Verified: all 38 unit/characterization tests pass; `gui_write_test.py` output identical
    to baseline (incl. readbacks 1234/4321/0); table_bench N=100 unchanged (9.25 s / +252.7 MB /
    13,228 widgets vs 9.45 s baseline).
- Stage 1 (TagStore + tests):
  - `gui/tag_store.py`: pure-Python `TagStore` + `TagRecord` (`@dataclass(slots=True)`), stable
    ids (counter never resets, so restore() can't collide), row-index access mirroring the old
    QTableWidget row order, pop/insert move semantics matching QHeaderView.sectionMoved,
    cluster-reorder (ungrouped first, groups in first-appearance order, relative order kept),
    per-tag alarm/scaling/bit_names/expanded ON the record (replaces the row-keyed side dicts),
    snapshot/restore with copied dicts.
  - `tests/test_tag_store.py`: 30 unittest cases (add/insert/bulk/remove/move/groups/reorder/
    bit fields/scaling/alarms/snapshot/restore/lookups) -- all pass, no Qt.
  - `tests/test_tags_gui_characterization.py`: 8 offscreen-Qt tests locking current behavior:
    add+capture round-trip, CSV export->import equality (incl. scaling + bit names surviving),
    grouped order (with the discovered Ungrouped-header detail), inline bit rows expand/collapse,
    scaling/alarm/bit-names surviving a regroup, Remove All clearing bit-row state, 0/1-based
    address conversion, and write-refusal-by-name with no false "Successfully wrote" summary.
    All pass on current main behavior.
- Stage 0 (setup + baseline):
  - Qt verified working offscreen. Sandbox is not root and has no system Qt libs, so the
    required libraries (libGL/libEGL/libX11/libxcb/fontconfig/glib/...) were downloaded as
    Debian .debs and extracted to /tmp/qtlibs/root; Qt runs with
    `LD_LIBRARY_PATH=/tmp/qtlibs/root/usr/lib/x86_64-linux-gnu FONTCONFIG_PATH=/tmp/qtlibs/root/etc/fonts`
    plus `QT_QPA_PLATFORM=offscreen`. A future session must recreate that directory (it is
    throwaway); nothing repo-side depends on it.
  - `tools/table_bench/` created (sim_server.py, readback.py, gui_write_test.py, table_bench.py).
    One adaptation for pymodbus 3.16: `ModbusSequentialDataBlock` rejects address 0, so the
    blocks start at address 1 (sim script only; read/write behavior unchanged).
  - Baseline benchmark (this sandbox: Debian 13, Python 3.12.14, PySide6 6.12.1, pymodbus 3.16.2):
    | N | import | RAM added | KB/tag | live QWidgets | per tag |
    |---|---|---|---|---|---|
    | 100 | 9.45 s | 252.6 MB | 2586 | 13,228 | 132.3/tag |
    (owner's Windows/PySide6 6.9.3 numbers: 100 -> 8 s, 273 MB, 13,228 widgets; consistent)
  - Behavior baseline `gui_write_test.py` output (matches the expected output exactly):
    ```
    == one-shot write of Meter A tag only
    Write verified: RegA at 101 = 1234
    Successfully wrote 1 tag(s)
    == write all three (A, B, Ghost-not-connected)
    Skipped write; value already matches: RegA at 101 = 1234
    Write verified: RegB at 201 = 4321
    Invalid write value for RegG: device 'Ghost' is not connected
    Successfully wrote 2 tag(s)
    popups: []
    ```
    Readbacks: 5021/5/100 -> 1234, 5022/7/200 -> 4321, 5021/5/200 -> 0 (no cross-device leak).
  - Draft PR opened after Stage 0 per the brief.

## Next
- Stage 3 feature 2: wire the new view into ModbusGUI (swap `TagTableWidget` out) and port
  every `cellWidget(` call site (50 main_window / 22 monitoring_manager / 6 device_manager)
  to store/model reads; add the row-based edit hooks the model calls.
- Then: live-path perf (visible-row updates), Stage 4 writes, Stage 5 verification/cleanup.

## Stage-3 progress (feature 1 done)
- NEW `gui/tags_table_view.py`: `TagTableModel(QAbstractTableModel)` over the TagStore with
  a flat display layout (entries: None=tag row, ("header", group_key), ("bit", parent, bit));
  `TagTableView(QTableView)` (row-header drag reorder + drop indicator, Delete/Ctrl+C
  shortcuts, click-on-header-row toggles collapse, 30px rows -- measured from the old table);
  one `TagCellDelegate` (editors on demand: combos/spins/line edits, centered checkbox paint
  for Scale/Enabled, expression-error border role, Enter-only commit for Write cells via
  `_WriteLineEdit`). Model tracks the open editor so live poll updates skip the focused cell
  (replaces the old read_value `hasFocus()` check).
- NEW `tests/test_tags_table_model.py`: 39 tests against a fake main window (real TagStore),
  all pass. Full suite still green: 30 tag_store + 8 characterization + 39 model = 77.
- Model->main-window hook contract (to implement in feature 2): attrs tag_store,
  monitoring_manager (tag_groups/tag_bits/group_header_rows/tag_bit_rows/expanded_bit_tags),
  tag_group_names, collapsed_groups, tag_address_one_based; methods _colors(),
  _get_input_style(), _tag_device_entries(), _tag_row_qualifies_for_bit_expansion(row),
  _tag_count_editor_bounds(row), _update_tag_name_column_width(), _toggle_tag_group_collapsed,
  _move_tag_row, _on_tag_row_header_clicked, _remove_monitoring_tag, _copy_tag_rows, and the
  edit hooks _tag_name_edited/_tag_group_selected/_tag_mode_selected/_tag_type_selected/
  _tag_address_committed/_tag_count_committed/_tag_format_selected/_tag_write_enter/
  _tag_enabled_toggled/_tag_scale_toggled/_tag_device_selected/_tag_expression_edited/
  _bit_name_edited/_bit_write_enter.
- The model does NOT mutate mgr.tag_bits via the hook only: bit-name edits update
  tag_bits[parent][str(bit)] directly in setData, then call _bit_name_edited for side effects.

## Stage-2 notes for Stage 3
- Move semantics: `_move_tag_row` currently removes the store record and re-adds it, which
  issues a NEW stable id. Nothing consumes ids across a move yet; the model should preserve
  identity properly (move the record, keep the id).
- `TagRecord(**capture_dict)` works because capture keys == record fields by design.
- Store reads sync widget values first (read-through `_capture_tag_row`), so no dedicated
  per-handler sync exists yet; the model will invert this (edits write the store).

## Decisions (decided instead of asking; owner is away)
- Stage 3: Calc-mode "disabled" cells keep ItemIsEnabled+Selectable (so clicking them still
  selects the row, like the old disabled widget propagating clicks to the table) and are
  greyed via ForegroundRole #888888 instead of setEnabled(False).
- Stage 3: checkable cells (Scale/Enabled) are ItemIsUserCheckable but NOT ItemIsEditable --
  no stray text editor on double-click; checkbox toggles via the standard check-state path.
- Stage 3: row height fixed at 30px (measured from the old QTableWidget: widget sizeHint 28
  + margins) so the swap preserves the visual row geometry.
- Stage 3: combo editors commit on selection (currentIndexChanged -> commitData+closeEditor,
  matching the old currentTextChanged immediacy); spin editors commit on editingFinished
  (Enter or focus-out); Write Value uses a custom QLineEdit whose Enter fires the one-shot
  write hook, while plain commit (focus-out) only stores the text -- identical to the old
  returnPressed vs. capture-read-through split.
- `TagRecord` uses `Optional[str] = None` for `value_format` and `device` (mirrors today's
  "None -> type default" / "None -> open device tab" semantics) and `Optional[dict] = None`
  for scaling/alarm/bit_names ("None = not configured", exactly like the old dicts' absence).
- Characterization-test detail worth recording: when at least one Tag Group exists,
  `_rebuild_tag_table_grouped` inserts a header row for the Ungrouped cluster TOO (label ""),
  not only for named groups. Tests encode this.
- Characterization tests patch QMessageBox statics AND suppress the write-confirm via
  `win._write_confirm_suppressed = True` (the confirm dialog uses an instance `box.exec()`,
  which static patches can't cover).
- sim_server.py blocks start at address 1, not 0: pymodbus 3.16.2 (installed here) raises
  TypeError for address 0 in ModbusSequentialDataBlock. Script-only change; the registers the
  tests use (100/200/201, written values) are unaffected.
- Bench scripts are run WITHOUT `python -I` in this sandbox: site-packages holds PySide6/psutil
  here, and `-I` hides them. The scripts' own env-var isolation (fresh APPDATA/HOME temp dirs)
  still applies. On Windows the documented `-I` invocation works as-is.
- Qt system libs via /tmp extraction (not apt) because the sandbox has no root. Does not affect
  the repo or the PR; only how tests run in this sandbox.

## Measured numbers (table_bench output, before/after)
- Before (main, this sandbox): see Done table. After: filled in at Stages 3-5.

## Open risks / known gaps
- None yet beyond those documented in the brief.

## Column map (17 columns of the Tags table)
| idx | header/meaning | widget today | notes |
|---|---|---|---|
| 0 | Tag Name | QLineEdit | auto-width column (font-metrics based) |
| 1 | Group | QComboBox | items: Ungrouped(""), groups..., "+ Add Group..." sentinel |
| 2 | Mode | QComboBox | Read / Write / Calc |
| 3 | Type | QComboBox | Coil / Discrete Input / Holding Register / Input Register |
| 4 | Address | QSpinBox | 1-based (1..65536) or 0-based (0..65535) per toggle; header label changes |
| 5 | Count | QSpinBox | 1..125; max 124 + step = word width for multi-word formats |
| 6 | Format | QComboBox | U16/S16/HEX/BOOL/U32...F64 (+ _SWAP); Bool on coil-ish types |
| 7 | Read Value | QLineEdit | read-only; live from poll |
| 8 | Raw (Hex) | QLineEdit | read-only |
| 9 | Write Value | QLineEdit | Enter -> one-shot write of the row |
| 10 | Comment | QLineEdit | |
| 11 | Timestamp | QLineEdit | read-only; last poll time |
| 12 | Engineering Value | QLineEdit | read-only; scaled value |
| 13 | Scale | CheckboxCell(QCheckBox) | toggles ScalingConfigDialog |
| 14 | Enabled | CheckboxCell(QCheckBox) | pauses polling only, not manual writes |
| 15 | Device | QComboBox | TAG_DEVICE_COLUMN (gui/widgets/tag_devices.py) |
| 16 | Expression | QLineEdit | TAG_EXPRESSION_COLUMN; Calc mode only; column hidden when no Calc row |

## Call sites ported / remaining (cellWidget grep count)
- Baseline: `grep -rn "cellWidget(" gui/ | grep -v __pycache__ | wc -l` -> see PR; main_window.py
  ~50, monitoring_manager.py ~22, device_manager.py ~6, widgets/diagnostics a few. Ported: 0.

## Stage-3 progress (feature 2 done: main_window + managers on the model/view)
- main_window.py: construction swapped (TagTableModel + TagTableView); all ~30 old
  per-widget signal handlers replaced by the hook methods listed in the contract above;
  _rebuild_tag_table_grouped now lays out header rows via model.insert_row(("header", key))
  + setSpan (no GroupHeaderWidget); scale restore is tag_scaling[pos] + refresh_row.
- monitoring_manager.py: add_monitoring_row matches over the store then set_live_cell
  (editor_active guard on col 7; write column only when non-empty or cached value and the
  cell is empty -- old semantics kept); _set_calc_error_tooltip -> model.set_read_tooltip;
  _relocate_tag matches over model.tag_rows(); _get_monitoring_tags_legacy_widget_walk and
  _apply_alarm_style deleted.
- device_manager.py: _row_device/_tag_display_value read the store; _refresh_tag_device_ui
  refreshes the model instead of re-filling row combos; the two device-removal "keep"
  branches update tag_store device fields; _on_monitoring_tag_device_changed and
  _fill_device_combo deleted (replaced by _tag_device_selected in main_window).
- tags_table_view.py: flags() honors _tag_config_locked (monitoring locks config columns
  0-6 on tag rows and bit-name col 0, exactly the old _set_tag_editor_enabled scope);
  view keeps rowCount/columnCount/setCurrentCell compat shims.
- Deleted dead code: TagTableWidget, CheckboxCell, GroupHeaderWidget,
  _create_monitoring_tag_widget (main_window); unused wheel_guard import dropped.
- tests/test_tags_gui_characterization.py: helpers _names_in_row_order/_table_row_of_tag
  now read through the model (widgets no longer exist); _reset wipes via reset_layout();
  test_scaling_alarm_survive_regroup reassigns the group via tag_store.update() (the store
  is the group authority since Stage 2 -- the old mgr.tag_groups poke was a row-keyed side
  map). No assertion changed.
- Verification: compileall clean; 77/77 tests OK (tag_store 30 + characterization 8 +
  model 39); gui_write_test.py output identical to baseline (skip/invalid wording, no
  popups, "Successfully wrote 2 tag(s)"); readbacks Meter A=1234, Meter B=4321 (no
  cross-device leak); table_bench N=100: import 9.45s -> 0.13s, RAM +252.6MB -> +0.2MB
  (2.5 KB/tag), live QWidgets 13,228 -> 0.

## Stage-2 debt update
- _move_tag_row still remove+re-add (new stable id) -- unchanged, see Decisions.
- _monitoring_tags_from_store no longer calls _capture_tag_row per row via the widget
  path; the store is read directly (legacy walk deleted entirely in feature 2).

## Stage-3 perf pass (kill the remaining O(N^2))
- Model insert_row: O(1) append fast path (running _tag_count; mid-table inserts still
  recompute); remove_row recomputes only for tag rows; reset_layout zeroes the count.
- add_monitoring_row: callers pass the freshly relocated tag["row"] -- O(1) verify; the
  store scan stays as fallback. Full 5,000-tag cycle: 1,622 ms -> 132 ms (26 us/tag).
- _ensure_unique_monitoring_tag_address: iterates the store directly (same skip rules:
  same type, not Calc, same effective device incl. active_device fallback).
- Bulk loading (_apply_imported_tag_rows, _import_additional_tag_rows,
  _rebuild_tag_table_grouped): _tag_bulk_loading flag skips per-row selection/header/
  width work; _tag_bulk_finish() replays the exact end state once (last visible row
  selected / cleared on hidden, Name column width, vertical-header labels).
- _add_monitoring_tag: fresh non-Calc rows skip _apply_tag_mode_ui (Expression column
  visibility depends only on whether ANY Calc row exists; Calc adds unhide directly;
  the Calc->Read rescan still runs via _tag_mode_selected).
- Numbers: build 5,000 tags 50.6 s -> 7.6 s; CSV-style import N=2000: 1.66 s (target
  <= 3 s), RAM 1.9 KB/tag, ~0 widgets; N=100 import 0.01 s. 77/77 tests, gui_write_test
  output identical to baseline.
