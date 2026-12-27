import os
import socket
import struct
import sys
import threading
import unittest
from types import SimpleNamespace

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from core.modbus_client import ModbusClient


class EchoServer:
    def __init__(self, echo_delta):
        self.echo_delta = echo_delta
        self.request_value = None
        self.socket = socket.socket()
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        self.socket.listen(1)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        try:
            connection, _ = self.socket.accept()
            with connection:
                connection.settimeout(2)
                data = b""
                while len(data) < 6:
                    data += connection.recv(4096)
                length = struct.unpack(">H", data[4:6])[0]
                while len(data) < 6 + length:
                    data += connection.recv(4096)
                transaction_id = struct.unpack(">H", data[:2])[0]
                pdu = data[6:6 + length]
                unit, function = pdu[0], pdu[1]
                address, value = struct.unpack(">HH", pdu[2:6])
                self.request_value = value
                response = (
                    struct.pack(">HHH", transaction_id, 0, 6)
                    + bytes([unit, function])
                    + struct.pack(">HH", address, (value + self.echo_delta) & 0xFFFF)
                )
                connection.sendall(response)
        finally:
            self.socket.close()

    def close(self):
        self.thread.join(timeout=2)
        self.socket.close()


class WriteEchoValidationTests(unittest.TestCase):
    def test_single_write_reply_must_echo_the_request_value(self):
        cases = [(5, "bits", [True], [False]), (6, "registers", [1234], [1235])]
        for function, attribute, requested, wrong in cases:
            with self.subTest(function=function):
                request = SimpleNamespace(function_code=function, address=10, **{attribute: requested})
                matching = SimpleNamespace(function_code=function, address=10, **{attribute: requested})
                mismatching = SimpleNamespace(function_code=function, address=10, **{attribute: wrong})
                client = ModbusClient()
                client._pending_request = request
                self.assertTrue(client._reply_matches(matching))
                self.assertFalse(client._reply_matches(mismatching))

    def run_write(self, echo_delta):
        server = EchoServer(echo_delta)
        client = ModbusClient(ip="127.0.0.1", port=server.port, unit_id=5, timeout=0.2, retries=0)
        try:
            self.assertTrue(client.connect(), client.last_error)
            result = client.write_register(10, 1234)
            return result, client.foreign_replies_skipped, server.request_value, client.last_error
        finally:
            client.disconnect()
            server.close()

    def test_matching_echo_succeeds_over_real_tcp(self):
        result, skipped, request_value, error = self.run_write(0)
        self.assertTrue(result, error)
        self.assertEqual(skipped, 0)
        self.assertEqual(request_value, 1234)

    def test_wrong_echo_fails_over_real_tcp(self):
        result, skipped, request_value, error = self.run_write(1)
        self.assertFalse(result, error)
        self.assertEqual(skipped, 1)
        self.assertEqual(request_value, 1234)
        self.assertIsNotNone(error)


class MaskWriteEchoTests(unittest.TestCase):
    def test_mask_write_reply_must_echo_address_and_both_masks(self):
        request = SimpleNamespace(function_code=22, address=10, and_mask=0x00FF, or_mask=0x0F00)
        client = ModbusClient()
        client._pending_request = request
        same = SimpleNamespace(function_code=22, address=10, and_mask=0x00FF, or_mask=0x0F00)
        swapped = SimpleNamespace(function_code=22, address=10, and_mask=0x0F00, or_mask=0x00FF)
        other_address = SimpleNamespace(function_code=22, address=11, and_mask=0x00FF, or_mask=0x0F00)
        self.assertTrue(client._reply_matches(same))
        self.assertFalse(client._reply_matches(swapped))
        self.assertFalse(client._reply_matches(other_address))


if __name__ == "__main__":
    unittest.main()
