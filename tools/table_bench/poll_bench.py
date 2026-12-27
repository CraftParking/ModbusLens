"""Measure real poll-cycle behavior of the running GUI against fake devices.

usage: python poll_bench.py <code root> [scenario]
scenarios: same-line, multi-link, mixed-interval, dead-device, write-poll, all (default)

Works on both the pre- and post-per-link-polling code: features that only exist after
the change (per-connection poll intervals, back-off) are used when available and their
absence on the old code is exactly what the before/after comparison shows.
"""
import os, sys, tempfile, time

root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
_tmp = tempfile.TemporaryDirectory(prefix="mbl_poll_bench_")
os.environ.update(APPDATA=_tmp.name, LOCALAPPDATA=_tmp.name, XDG_DATA_HOME=_tmp.name,
                  XDG_CONFIG_HOME=_tmp.name, HOME=_tmp.name)
sys.path[:0] = [root, os.path.join(root, "gui"), os.path.join(root, "tools", "table_bench")]

from fake_device import FakeModbusDevice, free_port

from PySide6.QtWidgets import QApplication, QMessageBox
app = QApplication([])
import theme
theme.apply_theme(app, theme.resolve_mode(theme.load_saved_mode(), app))
for fn in ("warning", "critical", "information", "question"):
    setattr(QMessageBox, fn, staticmethod(lambda *a, **k: QMessageBox.Ok))
from gui.main_window import ModbusGUI

_per_link = None  # set once the window exists


def fresh_window():
    global win, mm
    try:
        win._stop_monitoring()
        win.close()
        app.processEvents()
    except Exception:
        pass
    win = ModbusGUI()
    mm = win.monitoring_manager
    win.tag_devices.clear()
    win._connected_devices.clear()
    win.link_pool.links.clear()
    mm.device_stats.clear()
    for attr in ("_link_poll", "_cycle_links", "_link_cycle_ms"):
        if hasattr(mm, attr):
            getattr(mm, attr).clear()
    win.tag_monitoring_interval.setValue(100)
    global _per_link
    _per_link = hasattr(mm, "_link_settings")


def spin(seconds):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.02)


def setup(devices):
    for record in devices:
        assert win._add_device_record(record), record["name"]
        assert win._connect_device(record["name"], interactive=False), record["name"]
    for i, record in enumerate(devices):
        win._add_monitoring_tag(tag_name=f"T{i}", mode="Read", tag_type="Holding Register",
                                address=str(101 + i), count=1, value_format="U16",
                                device=record["name"])


def conn(port, **extra):
    c = {"mode": "tcp", "ip": "127.0.0.1", "port": port}
    c.update(extra)
    return c


def count_reads(server, unit=None):
    return server.count(func=3, unit=unit)


def report(title, lines):
    print(f"\n== {title} (per-link polling: {'ON' if _per_link else 'OFF -- old global behavior'})")
    for line in lines:
        print("  " + line)


def cycle_ms_of(device):
    if not (hasattr(win, "_device_link_key") and hasattr(mm, "_link_cycle_ms")):
        return "--"
    ms = mm._link_cycle_ms.get(win._device_link_key(device))
    return f"{ms:.0f}" if ms is not None else "--"


def scenario_same_line(n):
    fresh_window()
    port = free_port()
    server = FakeModbusDevice(port, delay_ms=20)
    setup([{"name": f"D{i}", "unit": 5 + i, "connection": conn(port)} for i in range(n)])
    win._start_monitoring()
    spin(1.0)
    base = count_reads(server)
    spin(3.0)
    reads = count_reads(server) - base
    win._stop_monitoring()
    server.close()
    report(f"same line: {n} device(s), one link, 20 ms/request, interval 100 ms",
           [f"{reads} reads in 3.0 s ({reads/3.0:.1f} req/s), last cycle {cycle_ms_of('D0')} ms"])


def scenario_multi_link(n):
    fresh_window()
    servers = [FakeModbusDevice(free_port(), delay_ms=20) for _ in range(n)]
    setup([{"name": f"D{i}", "unit": 5, "connection": conn(s.port)} for i, s in enumerate(servers)])
    win._start_monitoring()
    spin(1.0)
    bases = [count_reads(s) for s in servers]
    spin(3.0)
    reads = [count_reads(s) - b for s, b in zip(servers, bases)]
    win._stop_monitoring()
    for s in servers:
        s.close()
    report(f"separate links: {n} device(s), one link each, 20 ms/request, interval 100 ms",
           [f"{sum(reads)} reads in 3.0 s ({sum(reads)/3.0:.1f} req/s), "
            f"per-device reads {reads}, last cycle {cycle_ms_of('D0')} ms"])


def scenario_mixed_interval():
    fresh_window()
    fast, slow = FakeModbusDevice(free_port(), delay_ms=25), FakeModbusDevice(free_port(), delay_ms=25)
    if _per_link:
        win.tag_monitoring_interval.setValue(100)
        setup([{"name": "Fast", "unit": 5, "connection": conn(fast.port, poll_interval_ms=100)},
               {"name": "Slow", "unit": 9, "connection": conn(slow.port, poll_interval_ms=5000)}])
        note = "per-connection intervals: Fast 100 ms, Slow 5000 ms"
    else:
        win.tag_monitoring_interval.setValue(1000)
        setup([{"name": "Fast", "unit": 5, "connection": conn(fast.port)},
               {"name": "Slow", "unit": 9, "connection": conn(slow.port)}])
        note = "ONE global interval must serve both links: 1000 ms (the old compromise)"
    win._start_monitoring()
    spin(1.0)
    f0, s0 = count_reads(fast), count_reads(slow)
    spin(5.5)
    f1, s1 = count_reads(fast) - f0, count_reads(slow) - s0
    win._stop_monitoring()
    fast.close(); slow.close()
    report(f"mixed intervals: fast + slow link, 25 ms/request ({note})",
           [f"fast link: {f1} reads in 5.5 s ({f1/5.5:.2f} req/s), cycle {cycle_ms_of('Fast')} ms",
            f"slow link: {s1} reads in 5.5 s ({s1/5.5:.2f} req/s -- its own 5 s cadence)"])


def scenario_dead_device():
    fresh_window()
    alive = FakeModbusDevice(free_port(), delay_ms=10)
    dead = FakeModbusDevice(free_port(), mode="dead")
    setup([{"name": "Alive", "unit": 5, "connection": conn(alive.port)},
           {"name": "Gone", "unit": 9, "connection": conn(dead.port, fast_lan_mode=True)}])
    win._start_monitoring()
    spin(1.0)  # the first cycles: every one serializes behind the dead device's timeout
    early = cycle_ms_of("Alive")
    a0 = count_reads(alive, unit=5)
    spin(6.0)
    a1 = count_reads(alive, unit=5) - a0
    late = cycle_ms_of("Alive")
    backoff = mm.device_stats.get("Gone", {}).get("backoff_s")
    active = win.monitoring_active
    win._stop_monitoring()
    alive.close(); dead.close()
    lines = [f"healthy device's cycle while the dead device was failing every cycle: {early} ms"]
    if backoff is not None:
        lines.append(f"after back-off (dead device retried every {backoff:.0f} s): "
                     f"{a1} healthy reads in 6 s ({a1/6.0:.1f} req/s), cycle {late} ms, "
                     f"monitoring still active: {active}")
    else:
        lines.append(f"no back-off support: {a1} healthy reads in 6 s ({a1/6.0:.1f} req/s), "
                     f"cycle {late} ms -- the dead device costs its timeout EVERY cycle, "
                     f"monitoring still active: {active}")
    report("one dead device (0.2 s timeout, fast LAN) + one healthy device", lines)


def scenario_write_poll():
    fresh_window()
    rd, wr = FakeModbusDevice(free_port(), delay_ms=25), FakeModbusDevice(free_port(), delay_ms=5)
    setup([{"name": "Reader", "unit": 5, "connection": conn(rd.port)}])
    # the write tag must exist before monitoring starts -- write_poll_timer is only
    # armed by _restart_monitoring_timers when a Write-mode tag is already present
    assert win._add_device_record({"name": "Writer", "unit": 9, "connection": conn(wr.port)})
    assert win._connect_device("Writer", interactive=False)
    win._add_monitoring_tag(tag_name="W", mode="Write", tag_type="Holding Register",
                            address="201", count=1, value_format="U16", device="Writer",
                            write_value="4321")
    win._start_monitoring()  # continuous read cycles on link 1, write poll on link 2
    spin(0.5)
    w0 = count_reads(wr)
    spin(5.0)
    writes = count_reads(wr) - w0
    win._stop_monitoring()
    rd.close(); wr.close()
    report("write-mode readback on a second link while reads run flat out on the first",
           [f"{writes} write-tag polls reached the wire in 5 s "
            f"(the old global busy flag skipped the whole write poll whenever a read cycle ran)"])


def main():
    scenarios = {"same-line": scenario_same_line, "multi-link": scenario_multi_link,
                 "mixed-interval": scenario_mixed_interval, "dead-device": scenario_dead_device,
                 "write-poll": scenario_write_poll}
    wanted = sys.argv[2:] if len(sys.argv) > 2 else ["all"]
    if wanted == ["all"]:
        wanted = list(scenarios)
    for name in wanted:
        if name in ("same-line", "multi-link"):
            for n in (1, 5, 10):
                scenarios[name](n)
        else:
            scenarios[name]()
    print("\ndone")


main()
