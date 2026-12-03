# Progress
Branch: vibe/tags-table-model-view   Last update: Stage 0 complete
Repo: CraftParking/ModbusLens. Brief: `docs/handoff-tags-table.md` (also in this branch).

## Done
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
- Stage 1: `gui/tag_store.py` (pure Python `TagStore` + `TagRecord`), `tests/test_tag_store.py`
  (plain unittest), plus offscreen-Qt characterization tests of current behavior (row capture
  round-trip, CSV export->import equality, grouped order, bit rows, scaling/alarm across
  regroup, write routing). Commit + push.

## Decisions (decided instead of asking; owner is away)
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
