import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "tools", "table_bench")]

from core.modbus_client import ModbusClient
from fake_device import FakeModbusDevice, free_port


class PymodbusCompatibilityTests(unittest.TestCase):
    def test_file_record_read_length_is_a_register_count(self):
        response = Mock()
        response.isError.return_value = False
        response.records = [SimpleNamespace(record_data=b"abcdef")]
        client = Mock()
        client.read_file_record.return_value = response
        modbus = ModbusClient(unit_id=7)
        modbus.client = client
        modbus._connected = True

        result = modbus.read_file_record([(4, 2, 3)])

        records = client.read_file_record.call_args.args[0]
        self.assertEqual(records[0].record_length, 3)
        self.assertEqual(client.read_file_record.call_args.kwargs["device_id"], 7)
        self.assertEqual(result, [{"file_number": 4, "record_number": 2, "record_data": b"abcdef"}])

    def test_tcp_read_and_write_with_installed_pymodbus(self):
        server = FakeModbusDevice(free_port())
        modbus = ModbusClient(ip="127.0.0.1", port=server.port, unit_id=5, timeout=0.2, retries=0)
        try:
            self.assertTrue(modbus.connect(), modbus.last_error)
            self.assertEqual(modbus.read_registers(10, 2), [30, 33])
            self.assertTrue(modbus.write_register(10, 1234), modbus.last_error)
            self.assertEqual(modbus.read_registers(10, 1), [1234])
        finally:
            modbus.disconnect()
            server.close()


if __name__ == "__main__":
    unittest.main()
