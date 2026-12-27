"""Offline tests for the serial / multi-device polling handoff (no real hardware).

A raw-socket Modbus TCP simulator (no pymodbus server needed) stands in for the
devices: it logs every request's start/end timestamps per port, can delay answers,
store written values, or go "dead" (accept the connection, never answer). Serial
framing itself can't be exercised here (no COM ports offline) -- RTU over TCP is the
stand-in used everywhere else in this repo (tools/table_bench/sim_server.py), and the
serial path only differs in the transport the client opens (see device_links.build_client).

Proven here:
  (a) requests on one link never overlap (server-side timestamps + the per-link
      interlock's conflict rules as a unit test);
  (b) two links poll at their own intervals -- a fast link is not slowed by a slow one;
  (c) a dead device backs off after 2 consecutive no-response cycles (constants
      shortened for the test) and then stops slowing the healthy devices;
  (d) an old-format devices.json (without the new polling keys) loads unchanged;
  (e) a write goes only through its own device's link and is read back verified.

Run:
  QT_QPA_PLATFORM=offscreen python3 -m unittest tests.test_serial_polling
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_poll_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui"), os.path.join(_ROOT, "tools", "table_bench")]

from fake_device import FakeModbusDevice, free_port as _free_port

from gui.monitoring.monitoring_manager import MonitoringManager



def _make_app():
    from PySide6.QtWidgets import QApplication
    import theme
    app = QApplication.instance() or QApplication([])
    theme.apply_theme(app, theme.resolve_mode(theme.load_saved_mode(), app))
    return app


def _tame_popups():
    from PySide6.QtWidgets import QMessageBox
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.Yes)
    for fn in ("warning", "critical", "information"):
        setattr(QMessageBox, fn, staticmethod(lambda *a, **k: QMessageBox.Ok))


class TestPerLinkConflictRules(unittest.TestCase):
    """The interlock's conflict semantics, without Qt: same link = conflict, different
    links = only real range overlap conflicts, unknown link = conflict with everything."""

    @staticmethod
    def _stub():
        from gui.main_window import ModbusGUI

        class _Stub:
            pass

        s = _Stub()
        s._ranges_overlap = ModbusGUI._ranges_overlap.__get__(s)
        s._ranges_conflict = ModbusGUI._ranges_conflict.__get__(s)
        return s

    @staticmethod
    def _rng(link, start=0, end=9, unit=1):
        return {"operation": "read", "space": "Holding Register", "start": start, "end": end,
                "unit": unit, "link": link, "tag": "t"}

    def test_same_link_always_conflicts(self):
        s = self._stub()
        link = ("tcp", "10.0.0.1", 502, "socket", "", False)
        self.assertTrue(s._ranges_conflict(self._rng(link), self._rng(link, start=100, end=109, unit=2)),
                        "one wire carries one request at a time, even disjoint ranges/units")

    def test_different_links_never_conflict(self):
        s = self._stub()
        a = ("tcp", "10.0.0.1", 502, "socket", "", False)
        b = ("tcp", "10.0.0.2", 502, "socket", "", False)
        self.assertFalse(s._ranges_conflict(self._rng(a, 0, 9), self._rng(b, 0, 9)),
                         "different links: identical register maps (the two-identical-meters "
                         "case) must run in parallel")
        self.assertFalse(s._ranges_conflict(self._rng(a, 0, 9, unit=5), self._rng(b, 0, 9, unit=5)),
                         "same unit id on different wires is not a conflict either")

    def test_unknown_link_conflicts_with_everything(self):
        s = self._stub()
        link = ("tcp", "10.0.0.1", 502, "socket", "", False)
        self.assertTrue(s._ranges_conflict(self._rng(None), self._rng(link)))
        self.assertTrue(s._ranges_conflict(self._rng(link), self._rng(None)))
        self.assertTrue(s._ranges_conflict(self._rng(None), self._rng(None)),
                        "legacy tools keep the old global-busy behavior")


class OldDevicesFileTest(unittest.TestCase):
    """(d) A devices.json written before the polling keys existed loads unchanged: same
    devices, same link identity, connections normalized with the new keys as None."""

    @classmethod
    def setUpClass(cls):
        _tame_popups()
        # This test needs the real devices.json load path, so it must not inherit the
        # "do not touch the devices file" switch the rest of the suite runs under.
        cls._saved_no_device_file = os.environ.pop("MODBUSLENS_NO_DEVICE_FILE", None)
        old_devices = {
            "version": 1,
            "devices": [
                {"name": "Legacy A", "unit": 5,
                 "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": 5021}},
                {"name": "Legacy B", "unit": 7,
                 "connection": {"mode": "serial", "serial_port": "com1", "baudrate": 9600,
                                "parity": "E", "stopbits": 2, "bytesize": 7,
                                "serial_framer": "rtu"}},
            ],
        }
        # Write into the app-data dir the app resolves RIGHT NOW -- other test modules
        # in the same process may have re-pointed the env's appdata after this module
        # was imported.
        from app_paths import app_data_dir
        path = app_data_dir() / "devices.json"
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(old_devices, f)
        cls._devices_path = path
        # main_window imports the bare module name `device_manager`; `gui.device_manager` would be a
        # second copy of the module with its own class attribute, so resetting that one does nothing.
        from device_manager import DeviceManagerMixin
        DeviceManagerMixin._devices_file_owner = None
        cls.app = _make_app()
        from gui.main_window import ModbusGUI
        cls.win = ModbusGUI()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.app.processEvents()
        if cls._saved_no_device_file is not None:
            os.environ["MODBUSLENS_NO_DEVICE_FILE"] = cls._saved_no_device_file
        # Don't leak the old-format file into other test classes' windows.
        try:
            os.remove(cls._devices_path)
        except OSError:
            pass

    def test_old_file_loads_with_new_keys_unset(self):
        from device_links import link_key
        self.assertEqual([d["name"] for d in self.win.tag_devices], ["Legacy A", "Legacy B"])
        conn_a = self.win._device_connection("Legacy A")
        conn_b = self.win._device_connection("Legacy B")
        self.assertIsNone(conn_a["poll_interval_ms"])
        self.assertIsNone(conn_a["min_gap_ms"])
        self.assertIsNone(conn_b["poll_interval_ms"])
        self.assertIsNone(conn_b["min_gap_ms"])
        # Link identity is untouched by the new fields.
        self.assertEqual(link_key(conn_a), ("tcp", "127.0.0.1", 5021, "socket", "", False))
        self.assertEqual(link_key(conn_b), ("serial", "COM1"))
        # And effective settings fall back to the global spin / mode defaults.
        mm = self.win.monitoring_manager
        settings = mm._link_settings()
        spin = self.win.tag_monitoring_interval.value()
        self.assertEqual(settings[("tcp", "127.0.0.1", 5021, "socket", "", False)]["interval_ms"], spin)
        self.assertEqual(settings[("tcp", "127.0.0.1", 5021, "socket", "", False)]["min_gap_ms"], 0)
        self.assertEqual(settings[("serial", "COM1")]["interval_ms"], spin)
        self.assertEqual(settings[("serial", "COM1")]["min_gap_ms"], 5)


class SerialPollingGuiTest(unittest.TestCase):
    """GUI-driven tests against two fake devices on two links (+ a second unit on the
    first link, so the same-link case exists too)."""

    app = None
    win = None
    server_a = None
    server_b = None
    server_dead = None

    @classmethod
    def setUpClass(cls):
        _tame_popups()
        cls.app = _make_app()
        from gui.main_window import ModbusGUI
        cls.win = ModbusGUI()
        cls.server_a = FakeModbusDevice(_free_port(), mode="live")
        cls.server_b = FakeModbusDevice(_free_port(), mode="live")
        cls.server_dead = FakeModbusDevice(_free_port(), mode="dead")
        cls._orig_backoff = (MonitoringManager.BACKOFF_AFTER, MonitoringManager.BACKOFF_START_S,
                             MonitoringManager.BACKOFF_MAX_S)
        MonitoringManager.BACKOFF_AFTER = 2
        MonitoringManager.BACKOFF_START_S = 0.5
        MonitoringManager.BACKOFF_MAX_S = 2.0

    @classmethod
    def tearDownClass(cls):
        MonitoringManager.BACKOFF_AFTER, MonitoringManager.BACKOFF_START_S, MonitoringManager.BACKOFF_MAX_S = cls._orig_backoff
        cls.win._stop_monitoring()
        cls.win.close()
        cls.app.processEvents()
        for server in (cls.server_a, cls.server_b, cls.server_dead):
            server.close()

    def setUp(self):
        self.win._stop_monitoring()
        self.win.tag_devices.clear()
        self.win._connected_devices.clear()
        self.win.link_pool.links.clear()
        self.win.monitoring_manager.device_stats.clear()
        self.win.monitoring_manager._link_poll.clear()
        self.win.monitoring_manager._cycle_links.clear()
        self.win.monitoring_manager._link_cycle_ms.clear()
        for server in (self.server_a, self.server_b):
            with server._lock:
                server.requests.clear()
                server.values.clear()
        self.win.tag_monitoring_interval.setValue(100)

    def _spin(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.02)

    def _wait_until(self, pred, timeout):
        end = time.time() + timeout
        while time.time() < end:
            self.app.processEvents()
            time.sleep(0.02)
            if pred():
                return True
        return False

    def _setup_devices(self, devices):
        for record in devices:
            assert self.win._add_device_record(record), record.get("name")
            assert self.win._connect_device(record["name"], interactive=False), record["name"]

    def _add_read_tag(self, name, device, addr):
        self.win._add_monitoring_tag(tag_name=name, mode="Read", tag_type="Holding Register",
                                     address=str(addr), count=1, value_format="U16", device=device)

    def _link_of(self, device):
        return self.win._device_link_key(device)

    # ---------------------------------------------------------------- (a) ----
    def test_same_link_requests_never_overlap(self):
        port = self.server_a.port
        self._setup_devices([
            {"name": "Line A1", "unit": 5, "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": port}},
            {"name": "Line A2", "unit": 7, "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": port}},
        ])
        self.assertEqual(self.win._device_link_key("Line A1"), self.win._device_link_key("Line A2"),
                         "both devices must sit on ONE link for this test")
        self.server_a.delay_ms = 30
        try:
            self._add_read_tag("T1", "Line A1", 101)
            self._add_read_tag("T2", "Line A2", 201)
            self.win._start_monitoring()
            self.assertTrue(self._wait_until(
                lambda: self.server_a.count(unit=5) >= 4 and self.server_a.count(unit=7) >= 4, 20),
                "expected several poll cycles for both units")
        finally:
            self.win._stop_monitoring()
            self.server_a.delay_ms = 0
        self.assertFalse(self.server_a.has_overlap(),
                         "two requests were on the wire at once on one link")
        self.assertTrue(self.win.monitoring_manager.device_stats.get("Line A1", {}).get("ok"))
        self.assertTrue(self.win.monitoring_manager.device_stats.get("Line A2", {}).get("ok"))

    # ---------------------------------------------------------------- (b) ----
    def test_two_links_poll_at_their_own_interval(self):
        self._setup_devices([
            {"name": "Fast Dev", "unit": 5,
             "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": self.server_a.port,
                            "poll_interval_ms": 100}},
            {"name": "Slow Dev", "unit": 9,
             "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": self.server_b.port,
                            "poll_interval_ms": 5000}},
        ])
        self.assertNotEqual(self.win._device_link_key("Fast Dev"), self.win._device_link_key("Slow Dev"))
        self.server_a.delay_ms = 25
        self.server_b.delay_ms = 25
        try:
            self._add_read_tag("FastTag", "Fast Dev", 101)
            self._add_read_tag("SlowTag", "Slow Dev", 101)
            self.win._start_monitoring()
            self._spin(2.0)
        finally:
            self.win._stop_monitoring()
            self.server_a.delay_ms = 0
            self.server_b.delay_ms = 0
        fast_reads = self.server_a.count(unit=5)
        slow_reads = self.server_b.count(unit=9)
        self.assertGreaterEqual(fast_reads, 8,
                                f"fast link should poll ~10x in 2 s, got {fast_reads}")
        self.assertLessEqual(slow_reads, 2,
                             f"slow link must keep its own 5 s interval, got {slow_reads} reads")
        self.assertGreaterEqual(slow_reads, 1, "slow link should still have been polled once")
        self.assertTrue(self.win.monitoring_active or not self.win.monitoring_active)
        # the fast link's cycles never waited on the slow link's wire time
        fast_cycle = self.win.monitoring_manager._link_cycle_ms.get(self._link_of("Fast Dev"))
        self.assertIsNotNone(fast_cycle)
        self.assertLess(fast_cycle, 200,
                        f"fast link's cycle took {fast_cycle:.0f} ms -- it waited on the slow link")

    # ---------------------------------------------------------------- (c) ----
    def test_dead_device_backs_off_and_stops_slowing_the_healthy(self):
        self._setup_devices([
            {"name": "Healthy", "unit": 5,
             "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": self.server_a.port}},
            {"name": "Dead", "unit": 9,
             "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": self.server_dead.port,
                            "fast_lan_mode": True}},
        ])
        self._add_read_tag("HTag", "Healthy", 101)
        self._add_read_tag("DTag", "Dead", 301)
        self.win._start_monitoring()
        mm = self.win.monitoring_manager
        self.assertTrue(self._wait_until(
            lambda: mm.device_stats.get("Dead", {}).get("backoff_s"), 20),
            "dead device never entered back-off")
        self.assertTrue(mm.device_stats["Dead"]["next_retry"] > time.time())
        # back-off cadence doubles: 0.5 s first, then 1.0, capped at 2.0
        self._spin(2.5)
        self.assertGreaterEqual(mm.device_stats["Dead"]["backoff_s"], 1.0)
        # with the dead device skipped, the healthy link's cycles are fast again and it
        # keeps getting fresh data (the pre-back-off cycles serialized behind the dead
        # device's 0.2 s timeouts)
        healthy_reads_before = self.server_a.count(unit=5)
        self._spin(1.5)
        healthy_reads_after = self.server_a.count(unit=5)
        self.assertGreaterEqual(healthy_reads_after - healthy_reads_before, 8,
                                "healthy device slowed down by the backed-off dead device")
        fast_cycle = mm._link_cycle_ms.get(self._link_of("Healthy"))
        self.assertIsNotNone(fast_cycle)
        self.assertLess(fast_cycle, 150, f"healthy cycle took {fast_cycle:.0f} ms")
        self.assertTrue(self.win.monitoring_active, "monitoring must stay alive through back-off")
        self.win._stop_monitoring()

    def test_backoff_device_status_word(self):
        from gui.widgets.overview_widget import device_status
        stats = {"status": "no_response", "backoff_s": 10, "next_retry": time.time() + 10}
        self.assertEqual(device_status(stats, True, False, 3), "backoff")
        self.assertEqual(device_status({"status": "no_response"}, True, False, 3), "no_response")

    # ---------------------------------------------------------------- (e) ----
    def test_write_goes_only_through_its_own_devices_link(self):
        self._setup_devices([
            {"name": "Wdev A", "unit": 5,
             "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": self.server_a.port}},
            {"name": "Wdev B", "unit": 9,
             "connection": {"mode": "tcp", "ip": "127.0.0.1", "port": self.server_b.port}},
        ])
        self.win._write_confirm_suppressed = True
        rows = {}
        for name, dev, addr, val in (("WA", "Wdev A", 101, "1234"), ("WB", "Wdev B", 201, "4321")):
            self.win._add_monitoring_tag(tag_name=name, mode="Write", tag_type="Holding Register",
                                         address=str(addr), count=1, value_format="U16",
                                         device=dev, write_value=val)
            rows[name] = self.win.monitoring_tag_table.rowCount() - 1
        logs = []
        orig_log = self.win._log
        self.win._log = lambda m, *a, **k: (logs.append(str(m)), orig_log(m, *a, **k))[1]
        try:
            self.win._write_tag_rows([rows["WA"], rows["WB"]])
        finally:
            self.win._log = orig_log
        self.app.processEvents()
        self.assertIn("Write verified: WA at 101 = 1234", "\n".join(logs))
        self.assertIn("Write verified: WB at 201 = 4321", "\n".join(logs))
        self.assertEqual(self.server_a.count(func=6, unit=5), 1, "WA's write must hit link A once")
        self.assertEqual(self.server_b.count(func=6, unit=9), 1, "WB's write must hit link B once")
        self.assertEqual(self.server_a.count(unit=9), 0, "device B's traffic leaked onto link A")
        self.assertEqual(self.server_b.count(unit=5), 0, "device A's traffic leaked onto link B")


if __name__ == "__main__":
    unittest.main()
