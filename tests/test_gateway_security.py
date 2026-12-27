import copy
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_TMP = tempfile.mkdtemp(prefix="mbl_gateway_security_")
os.environ.update(APPDATA=_TMP, LOCALAPPDATA=_TMP, XDG_DATA_HOME=_TMP, XDG_CONFIG_HOME=_TMP, HOME=_TMP)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "gui")]

from PySide6.QtWidgets import QApplication, QMessageBox
import gui.widgets.server_widget as server_widget


class GatewaySecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widget = server_widget.ServerWidget()

    def tearDown(self):
        self.widget.close()

    def test_secure_defaults(self):
        self.assertEqual(self.widget.host_input.text(), "127.0.0.1")
        self.assertFalse(self.widget.gw_allow_writes.isChecked())

    def test_loopback_host_detection(self):
        for host in ("127.0.0.1", "::1", "localhost"):
            with self.subTest(host=host):
                self.assertTrue(server_widget._is_loopback_host(host))
        for host in ("0.0.0.0", "192.0.2.10", "example.com"):
            with self.subTest(host=host):
                self.assertFalse(server_widget._is_loopback_host(host))

    def test_simulator_config_is_independent_per_gateway_start(self):
        original = copy.deepcopy(server_widget.GatewayRelayContext._MINIMAL_CONFIG)
        self.addCleanup(setattr, server_widget.GatewayRelayContext, "_MINIMAL_CONFIG", original)
        seen = []
        configs = []

        def consume(self, config, custom_actions):
            seen.append(config["setup"]["co size"])
            configs.append(config)
            config["setup"]["co size"] = 99

        with patch.object(server_widget.ModbusSimulatorContext, "__init__", new=consume):
            server_widget.GatewayRelayContext(Mock())
            server_widget.GatewayRelayContext(Mock())
        self.assertEqual(seen, [1, 1])
        self.assertIsNot(configs[0], configs[1])
        self.assertEqual(server_widget.GatewayRelayContext._MINIMAL_CONFIG["setup"]["co size"], 1)

    def test_gateway_writes_are_blocked_by_default(self):
        downstream = Mock()
        context = server_widget.GatewayRelayContext(downstream)
        for function, address, values in ((5, 1, [1]), (6, 2, [300]), (15, 3, [1, 0]), (16, 4, [400, 500])):
            with self.subTest(function=function):
                result = context._relay_write(function, address, values)
                self.assertEqual(result, int(server_widget.ExcCodes.ILLEGAL_FUNCTION))
        self.assertEqual(downstream.method_calls, [])

    def test_gateway_writes_forward_after_opt_in(self):
        downstream = Mock()
        downstream.write_coil.return_value = True
        downstream.write_register.return_value = True
        downstream.write_coils.return_value = True
        downstream.write_registers.return_value = True
        context = server_widget.GatewayRelayContext(downstream, allow_writes=True)
        cases = (
            (5, 1, [1], "write_coil", (1, True)),
            (6, 2, [300], "write_register", (2, 300)),
            (15, 3, [1, 0], "write_coils", (3, [True, False])),
            (16, 4, [400, 500], "write_registers", (4, [400, 500])),
        )
        for function, address, values, method, expected in cases:
            with self.subTest(function=function):
                self.assertIsNone(context._relay_write(function, address, values))
                getattr(downstream, method).assert_called_once_with(*expected)

    def test_non_loopback_cancel_precedes_downstream_connection(self):
        self.widget.gateway_mode = True
        self.widget.host_input.setText("192.0.2.10")
        self.widget._build_gateway_context = Mock(return_value=None)
        with patch.object(server_widget.QMessageBox, "question", return_value=QMessageBox.No) as question:
            self.widget._start_server()
        question.assert_called_once()
        self.widget._build_gateway_context.assert_not_called()
        self.assertFalse(self.widget.running)


if __name__ == "__main__":
    unittest.main()
