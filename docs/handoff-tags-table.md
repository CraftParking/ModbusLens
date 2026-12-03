# HANDOFF: replace the Tags table with a lightweight model/view table

Repo: `CraftParking/ModbusLens` (Python 3.12 + PySide6 + pymodbus). Base branch: `main`.
Work on branch **`vibe/tags-table-model-view`**. Output = ONE draft pull request. Never push to `main`, never merge.

> **Owner's note (read first, Mistral):** I am away and cannot answer questions or stop you. Follow the
> rules in section 2 exactly. If this session ends or times out, a new session must be able to continue
> from the branch alone: that is why you commit this file and a progress log into the branch (section 6).

---

## 1. Mission and why

ModbusLens is used by field engineers on **cheap laptops that also run other heavy software**. It must be a light tool.
Right now the **Tags table** (`self.monitoring_tag_table`, a `TagTableWidget`/`QTableWidget` in `gui/main_window.py`)
puts a **live widget in every cell** (`setCellWidget`): 17 columns, ~132 Qt objects per tag.
Measured on current `main` (Windows, PySide6 6.9.3, synthetic grouped tags, fresh process each):

| tags | import time | RAM added | per tag | live QWidgets |
|---|---|---|---|---|
| 100 | 8 s | 273 MB | 2.8 MB | 13,228 |
| 300 | 128 s | 823 MB | 2.8 MB | 39,628 |
| 600 | 222 s | 1,655 MB | 2.8 MB | 79,228 |

A real device profile (ABB ACS880, 1,616 registers, a 432 KB JSON file) therefore freezes the app and needs >4 GB.
Industrial tools (SCADA, Modbus Poll) keep tags as plain data and draw only the visible rows: a few MB for thousands of tags.

**Mission:** make the Tags table scale like that, **without changing what the user sees or can do.**
Replace per-cell widgets with `QTableView` + a data model + delegates that create an editor only for the cell being edited.

## 2. Rules (the environment limits are real: follow them)

1. **Session limits:** max 24 h per session; the session is killed after **3 h waiting for a reply**; a dead session cannot be resumed;
   sandbox files are deleted. **Uncommitted work is lost.**
2. **NEVER ask the owner a question.** Decide, pick the safest/most conservative option, and write the decision in `PROGRESS.md` under "Decisions".
3. **Commit and push to your branch after every sub-step** (at least every ~30-45 min of work), even when unfinished, as long as the app still starts. Keep the branch in a working state at stage boundaries.
4. **Open the draft PR early** (right after Stage 0) and keep its description current. The branch + PR are the only durable output.
5. **Do not touch `main`, do not merge, do not close or edit other PRs.** Other small bot PRs (#16-#19) may be open/merge while you work: `git fetch && git rebase origin/main` (or merge) at each stage boundary; do not re-fix what they fix.
6. **Check Qt works in your sandbox first (Stage 0).** If `PySide6` cannot run offscreen, do **only** Stage 1 (pure-Python, no Qt, unit-testable) and then stop with a clear report in the PR. **Do not refactor the GUI blind.**
7. **Sandbox resources are unknown.** Do not benchmark `main` above N=300 tags (it needs ~2.8 MB/tag and minutes). Use the baseline table above. Benchmark your new code up to 5,000.
8. **No new dependencies** beyond what `requirements.txt` already has (PySide6, pymodbus, pyserial, psutil). Keep supporting `pymodbus>=3.0.0,<4` (3.10 and 3.16 dispatch differently: see `gui/widgets/server_widget.py`).
9. **Do not change file formats:** CSV export/import columns, session JSON, profile JSON, `.mltrend` must stay compatible both ways.
10. **Do not change behavior, wording, theme, or layout** except where this brief says. Light/dark theme and zoom (`gui/zoom.py`) must still work.
11. Commit authorship is whatever the platform uses; do not add extra attribution lines.
12. If you are about to run out of time: stop, make the branch consistent, update `PROGRESS.md` + PR description with exactly what is done / not done, and finish.

## 3. Acceptance criteria (all measured with `tools/table_bench/`, appendix A)

| Metric (synthetic grouped tags, fresh process) | Target |
|---|---|
| Import 2,000 tags (`_import_additional_tag_rows`-equivalent) | **<= 3 s**, UI not frozen longer than that |
| RAM added for 2,000 tags | **<= 60 MB** (<= 30 KB/tag) |
| Live QWidgets added per tag | **<= 0.05** (i.e. ~constant, visible rows only) |
| 5,000 tags: scroll, select, edit a cell | smooth; no per-row restyle |
| Monitoring tick with 2,000 tags | updates **only visible rows**; < 50 ms UI time per tick |
| App startup time, empty table | not slower than `main` |
| `gui_write_test.py` (appendix A) | all lines as in section 7; devices read back 1234 / 4321; no cross-device leak |
| `python -m compileall -q core gui tools *.py` | clean |

Also: remove the "Import many tags?" style workarounds if any exist in your base; large profiles must simply work.

## 4. What is known about the current code (starting points; line numbers drift, grep the names)

- `gui/main_window.py`: `TagTableWidget` (drag-reorder), `CheckboxCell`, `GroupHeaderWidget`, `ModbusGUI`;
  `_create_monitoring_tag_widget`, `_add_monitoring_tag`, `_rebuild_tag_table_grouped`, `_capture_tag_row`, `_move_tag_row`,
  `_remove_all_monitoring_tags`, `_on_tag_table_selection_changed`, `_set_tag_row_highlight`, `_import_additional_tag_rows`,
  `_apply_imported_tag_rows`, `_build_tag_export_rows`, `_write_tag_rows`, `_write_tag`, `_tag_client`, `_confirm_write`,
  `_refresh_bit_row_header_labels`, `_update_tag_name_column_width`.
- `gui/monitoring/monitoring_manager.py`: side structures **keyed by ROW INDEX**: `tag_alarms`, `tag_scaling`, `tag_groups`, `tag_bits`,
  `group_header_rows`, `tag_bit_rows`, `expanded_bit_tags`; `get_monitoring_tags()` builds poll/write dicts by reading widgets (adds `device`, `unit`, `client`).
  Row-index keying is the hardest part: shifting every dict on insert/remove/move is fragile. **Key by a stable tag id instead.**
- `gui/monitoring/poll_worker.py`, `write_poll_worker.py`, `read_merge.py`: consume the tag dicts and emit results back.
- `gui/device_manager.py`: `_row_device`, `TAG_DEVICE_COLUMN`; devices/tabs filter which rows are visible.
- `cellWidget(` occurs ~78 times (main_window 50, monitoring_manager 22, device_manager 6) plus any in `gui/widgets/*`, `gui/diagnostics/*`. Grep for `cellWidget(`, `setCellWidget(`, `monitoring_tag_table.`.
- 17 columns, current widgets by index: `0 QLineEdit, 1 QComboBox, 2 QComboBox, 3 QComboBox, 4 QSpinBox, 5 QSpinBox, 6 QComboBox, 7-12 QLineEdit, 13 CheckboxCell, 14 CheckboxCell, 15 QComboBox, 16 QLineEdit`.
  Known meaning from the code: 0 name, 2 mode (Read/Write), 3 type, 4 address, 5 count, 6 format, 9 write value, 10 comment, 11 timestamp, 13 scaling checkbox, 15 device. Derive the rest yourself and record them in `PROGRESS.md`.
- Other callers of the tag list: Profiles tab (`gui/widgets/device_profiles.py` -> `_import_additional_tag_rows`, `.mbmap` import), CSV/session load/save, trend recording, scripts that address tags by name, Address Table.

## 5. Suggested design (you may deviate if you log why)

1. **`TagStore`** (pure Python, `gui/tag_store.py`, no Qt): ordered list of `TagRecord` (`@dataclass(slots=True)`) with a stable `id`, all 17 columns' data, **plus** that tag's alarm / scaling / bit names / expanded flag / group as fields (replaces the row-keyed dicts). Operations: add, bulk add, remove, move, set group, find by name/device, snapshot/restore. Fully unit-tested without Qt.
2. **`TagTableModel(QAbstractTableModel)`** over a *flattened visible list* derived from the store: ungrouped tags, then each group behind a **group header row**, plus **inline bit-child rows** under expanded Bool tags. Headers/children are derived rows, not stored.
3. **Delegates** (`QStyledItemDelegate`): combo, spin, line edit, checkbox. Editors are created on demand; **no persistent editors**.
4. **Look and feel via model roles**, not per-widget stylesheets: selection highlight, alarm colours, read-only/greyed cells, tooltips, bit-row styling. Same colours as today in light and dark theme.
5. **Live values:** poll results update the store and emit `dataChanged` only for rows currently visible (use `viewport` visible-row range; throttle if needed).
6. **Visibility:** device tabs and collapsed groups via `setRowHidden` or a `QSortFilterProxyModel`; must stay cheap at 5,000 rows.
7. **Drag-reorder** via the model (or a drop handler) incl. moving a tag between groups; keep current rules (e.g. disabled while bit rows are expanded, if that is today's behavior; verify).
8. Keep a **thin compatibility shim** only if it reduces churn; at the end `cellWidget(` must not be used for tag data.

## 6. Plan, checkpoints, and the progress log

Create **`PROGRESS.md`** at the repo root on your branch in Stage 0 and update it at every checkpoint (done / next / decisions / measured numbers / open risks). Also commit **this brief** as `docs/handoff-tags-table.md`.
A new session must be able to continue from those two files + the branch.

- **Stage 0: setup and baseline.** `pip install PySide6 pymodbus pyserial psutil`. Create `tools/table_bench/` from appendix A (5 files). Verify Qt offscreen: `python -I tools/table_bench/table_bench.py . 100 10`. If it fails: try `pip install PySide6-Essentials`; if apt exists install `libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1`; still failing -> go to rule 6. Run `gui_write_test.py` (needs `sim_server.py` running in the background, see appendix) and save its output to `PROGRESS.md` as the **behavior baseline**. Open the draft PR.
- **Stage 1: `TagStore` + characterization tests** (pure Python). Write `tests/test_tag_store.py` (plain `python -m unittest`, no new deps) covering add/remove/move/group/bit rows/scaling/alarms/snapshot. Also write characterization tests of the *current* GUI behavior with offscreen Qt (round-trip capture of rows, CSV export -> import equality, grouped order, bit rows expand/collapse, scaling/alarm survive a regroup, write routing). These lock behavior before the swap. Commit, push.
- **Stage 2: put the data in the store, keep the old widgets.** Make the existing `QTableWidget` read/write through the store (widgets become a thin view). All current features and tests still pass. Commit, push. (This isolates data-model bugs from view bugs.)
- **Stage 3: swap the view.** `QTableView` + `TagTableModel` + delegates; group headers, bit rows, selection, highlight, drag-reorder, device filter, collapse/expand, column widths, zoom, themes. Port every `cellWidget(` call site. Commit/push at each feature.
- **Stage 4: live path and writes.** Poll results -> store -> visible-row `dataChanged`; write path (`_write_tag_rows`, confirm dialog, Enter-in-cell write) unchanged in behavior. Run `gui_write_test.py` against the new code.
- **Stage 5: verify and finish.** Run the full benchmark (N=100, 1,000, 2,000, 5,000) and put the before/after table in the PR; tick every item in section 7; update `TEST_ITEMS.md` for the Tags table; delete `PROGRESS.md` and `docs/handoff-tags-table.md` in the final commit (their content goes into the PR description); mark the PR ready for review (not merged).

`PROGRESS.md` template:
```
# Progress
Branch: vibe/tags-table-model-view   Last update: <time>
## Done   ## Next   ## Decisions (what you decided instead of asking, and why)
## Measured numbers (table_bench output, before/after)   ## Open risks / known gaps
## Column map (index, header, data field, editor, read-only?)   ## Call sites ported / remaining (cellWidget grep count)
```

## 7. Behavior that must not change (verify each; list results in the PR)

- Add Tag / Remove Tag / Remove All Tags; groups with collapsible headers; creating/renaming groups; group reassignment.
- Inline **Bit View** child rows under Bool tags (expand/collapse, bit names, per-bit write with Enter, "1/0/true/false").
- Per-tag **alarm** and **scaling** (multiply and linear), engineering value column, raw hex column, timestamp, Enabled checkbox.
- **Write mode:** Write Selected, Write All, Enter-in-cell one-shot write, confirm dialog, "Successfully wrote N tag(s)" counts only real successes, tag on a disconnected device is refused by name, writes go **only** to the tag's own device (`gui_write_test.py`).
- **Live monitoring**, read merging, device tabs / per-device tags, devices connecting/disconnecting.
- Drag-reorder; selection and multi-select; 0/1-based address toggle; Tag Name column auto-width.
- CSV import/export, Save/Load Session, Profiles tab Apply/Download (Local, Community, mbmap), `.mbmap` import, trend recording, scripts that use tag names, Address Table.
- Light/dark theme, zoom, window state.

## 8. Final report (PR description)

Goal, what changed (files), before/after benchmark table, test results (unittest + `gui_write_test.py` output), the section 7 checklist with pass/fail, known gaps, decisions you made, and how to test manually in 5 minutes (open app, Profiles -> apply a large map, scroll, edit, write to a simulated device).

---

# Appendix A: acceptance tests (create these in `tools/table_bench/`)

Run order for the write test: start `sim_server.py` in the background, run `gui_write_test.py`, then check with `readback.py`.
```
python -I tools/table_bench/sim_server.py &                    # two fake meters: unit 5 on :5021, unit 7 on :5022
python -I tools/table_bench/gui_write_test.py .                # drives the real GUI write path
python -I tools/table_bench/readback.py 5021 5 100             # expect 1234
python -I tools/table_bench/readback.py 5022 7 200             # expect 4321
python -I tools/table_bench/readback.py 5021 5 200             # expect 0  (no leak onto the other device)
python -I tools/table_bench/table_bench.py . 2000 10           # fresh process per N
```
Expected `gui_write_test.py` output on a correct build:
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
If a refactor renames the private methods these scripts call (`_import_additional_tag_rows`, `_write_tag_rows`, `_add_monitoring_tag`, `_connect_device`, `_row_device`, `_add_device_record`, `monitoring_manager.get_monitoring_tags`), update the **scripts**, never the behavior.

### `tools/table_bench/sim_server.py`
```python
"""Two fake Modbus TCP devices on localhost: Meter A (unit 5, port 5021), Meter B (unit 7, port 5022).
Holding registers start at 0 everywhere. Run: python sim_server.py"""
import asyncio, sys
from pymodbus.datastore import ModbusDeviceContext, ModbusSequentialDataBlock, ModbusServerContext
from pymodbus.server import StartAsyncTcpServer

def ctx():
    return ModbusDeviceContext(hr=ModbusSequentialDataBlock(0, [0] * 1000), co=ModbusSequentialDataBlock(0, [0] * 1000),
                               ir=ModbusSequentialDataBlock(0, [0] * 1000), di=ModbusSequentialDataBlock(0, [0] * 1000))

async def main():
    a = ModbusServerContext(devices={5: ctx()}, single=False)
    b = ModbusServerContext(devices={7: ctx()}, single=False)
    await asyncio.gather(StartAsyncTcpServer(context=a, address=("127.0.0.1", 5021)),
                         StartAsyncTcpServer(context=b, address=("127.0.0.1", 5022)))
asyncio.run(main())
```

### `tools/table_bench/readback.py`
```python
"""Independent check: read holding registers straight off a simulated device."""
import sys
from pymodbus.client import ModbusTcpClient
port, unit, off = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
c = ModbusTcpClient("127.0.0.1", port=port); c.connect()
r = c.read_holding_registers(off, count=1, device_id=unit)
print(r.registers[0] if not r.isError() else f"ERR {r}")
c.close()
```

### `tools/table_bench/gui_write_test.py`
```python
"""Drive the real ModbusGUI Tags-table write path against two simulated devices.
usage: python gui_write_test.py <code root>"""
import os, sys, tempfile
root = os.path.abspath(sys.argv[1])
os.environ["QT_QPA_PLATFORM"] = "offscreen"
_tmp = tempfile.mkdtemp(prefix="mbl_appdata_")   # keep real settings untouched
os.environ.update(APPDATA=_tmp, LOCALAPPDATA=_tmp, XDG_DATA_HOME=_tmp, XDG_CONFIG_HOME=_tmp, HOME=_tmp)
sys.path[:0] = [root, os.path.join(root, "gui")]

from PySide6.QtWidgets import QApplication, QMessageBox
app = QApplication([])
import theme
theme.apply_theme(app, theme.resolve_mode(theme.load_saved_mode(), app))
# Any unexpected popup would block an unattended run: record and auto-dismiss instead.
popups = []
for fn in ("warning", "critical", "information"):
    setattr(QMessageBox, fn, staticmethod(lambda *a, _f=fn, **k: popups.append((_f, a[1:3])) or QMessageBox.Ok))
from gui.main_window import ModbusGUI
win = ModbusGUI()
logs = []
orig_log = win._log
win._log = lambda m, *a, **k: (logs.append(str(m)), orig_log(m, *a, **k))[1]

def conn(port):
    return {"mode": "tcp", "ip": "127.0.0.1", "port": port}
win.tag_devices.clear()
for name, unit, port in (("Meter A", 5, 5021), ("Meter B", 7, 5022)):
    assert win._add_device_record({"name": name, "unit": unit, "connection": conn(port)}), name
# a third device that is deliberately NOT connected
assert win._add_device_record({"name": "Ghost", "unit": 9, "connection": conn(5999)})
for n in ("Meter A", "Meter B"):
    assert win._connect_device(n, interactive=False), f"could not connect {n}"
win._write_confirm_suppressed = True

rows = {}
for name, dev, addr, val in (("RegA", "Meter A", 101, "1234"), ("RegB", "Meter B", 201, "4321"), ("RegG", "Ghost", 301, "77")):
    win._add_monitoring_tag(tag_name=name, mode="Write", tag_type="Holding Register", address=addr, count=1,
                            value_format="U16", device=dev, write_value=val)
    rows[name] = win.monitoring_tag_table.rowCount() - 1
    assert win._row_device(rows[name]) == dev, (name, win._row_device(rows[name]))

print("== one-shot write of Meter A tag only")
logs.clear(); win._write_tag_rows([rows["RegA"]]); print("\n".join(l for l in logs if "Safety" not in l))
print("== write all three (A, B, Ghost-not-connected)")
logs.clear(); win._write_tag_rows([rows["RegA"], rows["RegB"], rows["RegG"]]); print("\n".join(l for l in logs if "Safety" not in l))
print("popups:", popups)
```

### `tools/table_bench/table_bench.py`
```python
"""Tags-table benchmark with synthetic tags (no network, no library needed).

usage:  python -I table_bench.py <repo root> <N tags> [groups=10]
Run each N in a FRESH process (memory numbers are meaningless otherwise).
Prints: seconds to import, MB of RAM added, KB per tag, number of live Qt widgets, and
a functional check that every tag really is in the table afterwards.
Works on Windows and Linux (offscreen Qt)."""
import os, sys, tempfile, time, gc
root = os.path.abspath(sys.argv[1]); N = int(sys.argv[2]); G = int(sys.argv[3]) if len(sys.argv) > 3 else 10
tmp = tempfile.mkdtemp(prefix="mbl_bench_")
os.environ.update(QT_QPA_PLATFORM="offscreen", APPDATA=tmp, LOCALAPPDATA=tmp, XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, HOME=tmp)
sys.path[:0] = [root, os.path.join(root, "gui")]
import psutil
from PySide6.QtWidgets import QApplication, QMessageBox
app = QApplication([])
import theme; theme.apply_theme(app, theme.resolve_mode(theme.load_saved_mode(), app))
for fn in ("warning", "critical", "information"):
    setattr(QMessageBox, fn, staticmethod(lambda *a, **k: QMessageBox.Ok))
from gui.main_window import ModbusGUI

def synthetic_rows(n, groups):
    rows = []
    for i in range(n):
        kind = i % 5
        row = {"Tag Name": f"Tag {i:05d}", "Group": f"Group {i % groups + 1}" if groups else "", "Mode": "Read",
               "Type": "Holding Register", "Address": 1 + i * 2, "Count": 1, "Format": "U16", "Comment": f"synthetic tag {i}",
               "Enabled": True, "Scale Enabled": False, "Scale Mode": "", "Raw Min": "", "Raw Max": "", "Scaled Min": "",
               "Scaled Max": "", "Factor": "", "Value Type": "", "Bit Names": "", "Expression": ""}
        if kind == 1: row.update(Format="F32_SWAP", Count=2)
        if kind == 2: row.update({"Scale Enabled": True, "Scale Mode": "multiply", "Factor": "0.1", "Value Type": "Real"})
        if kind == 3: row.update(Format="Bool", **{"Bit Names": '{"0": "Run", "1": "Fault", "3": "Ready"}'})
        if kind == 4: row.update(Type="Coil", Format="Bool")
        rows.append(row)
    return rows

win = ModbusGUI(); win.show(); app.processEvents(); proc = psutil.Process(); mb = lambda: proc.memory_info().rss / 1048576
rows = synthetic_rows(N, G)
gc.collect(); base_mb, base_widgets = mb(), len(app.allWidgets())
t = time.perf_counter()
imported, skipped = win._import_additional_tag_rows(rows)
t_import = time.perf_counter() - t
t = time.perf_counter(); app.processEvents(); t_events = time.perf_counter() - t
used = mb() - base_mb
tags_in_table = len(win.monitoring_manager.get_monitoring_tags())
print(f"N={N:5} groups={G:3}: import {t_import:6.2f}s (+{t_events:.2f}s events) | RAM +{used:7.1f} MB = {used / N * 1024:7.1f} KB/tag | "
      f"live QWidgets +{len(app.allWidgets()) - base_widgets} ({(len(app.allWidgets()) - base_widgets) / N:.1f}/tag) | imported={imported} skipped={skipped} tags_in_table={tags_in_table}")
assert imported == N and tags_in_table >= N, "tags missing after import"
```

