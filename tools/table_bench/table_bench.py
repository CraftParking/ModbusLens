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
