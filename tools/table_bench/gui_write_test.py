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
