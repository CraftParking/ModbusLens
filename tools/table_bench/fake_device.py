"""A scriptable fake Modbus TCP device, shared by the polling tests and poll_bench.

mode "live": answers reads/writes after `delay_ms`, logging every request's
start/end perf_counter stamps (plus unit, function, address) into `requests`.
mode "dead": accepts connections and never answers -- every client read times out.
Register values: unwritten addresses read back as (addr * 3) & 0xFFFF so a readback
can tell real data from zeros; writes are stored.
"""
import socket
import struct
import threading
import time


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeModbusDevice:
    """One Modbus TCP device on 127.0.0.1:<port>.

    mode "live": answers reads/writes after `delay_ms`, keeping a per-request log
    (start/end perf_counter stamps, unit, function, address) in `requests`.
    mode "dead": accepts connections and never answers -- every client read times out.
    Register values: unwritten addresses read back as (addr * 3) & 0xFFFF so a readback
    test can tell real data from zeros; writes are stored.
    """

    def __init__(self, port, mode="live", delay_ms=0):
        self.port = port
        self.mode = mode
        self.delay_ms = delay_ms
        self.requests = []  # dicts: start, end, unit, func, addr
        self.values = {}    # (unit, addr) -> int
        self._lock = threading.Lock()
        self._server = socket.socket()
        self._server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server.bind(("127.0.0.1", port))
        self._server.listen(4)
        self._server.settimeout(0.2)
        self._stop = threading.Event()
        self._threads = []
        self._acceptor = threading.Thread(target=self._accept_loop, daemon=True)
        self._acceptor.start()

    def close(self):
        self._stop.set()
        try:
            self._server.close()
        except OSError:
            pass
        for t in self._threads:
            t.join(timeout=1.0)

    def count(self, unit=None, func=None):
        with self._lock:
            return sum(1 for r in self.requests
                       if (unit is None or r["unit"] == unit) and (func is None or r["func"] == func))

    def has_overlap(self):
        with self._lock:
            spans = sorted((r["start"], r["end"]) for r in self.requests)
        return any(b[0] < a[1] - 0.002 for a, b in zip(spans, spans[1:]))

    def _accept_loop(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            conn.settimeout(0.2)
            t = threading.Thread(target=self._serve, args=(conn,), daemon=True)
            t.start()

    def _serve(self, conn):
        try:
            self._serve_inner(conn)
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _serve_inner(self, conn):
        buf = b""
        while not self._stop.is_set():
            try:
                chunk = conn.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while len(buf) >= 7:
                txn, _proto, length = struct.unpack(">HHH", buf[:6])
                if len(buf) < 6 + length:
                    break
                pdu = buf[6:6 + length]
                buf = buf[6 + length:]
                if self.mode == "dead":
                    continue  # accept and ignore: the client's read times out
                self._answer(conn, txn, pdu)

    def _answer(self, conn, txn, pdu):
        start = time.perf_counter()
        if self.delay_ms:
            time.sleep(self.delay_ms / 1000.0)
        unit, func = pdu[0], pdu[1]
        addr = struct.unpack(">H", pdu[2:4])[0]
        if func in (3, 4):
            count = struct.unpack(">H", pdu[4:6])[0]
            data = b"".join(struct.pack(">H", self.values.get((unit, addr + i), (addr + i) * 3 & 0xFFFF))
                            for i in range(count))
            resp = struct.pack(">HH", txn, 0) + struct.pack(">H", len(data) + 3) + bytes([unit, func, len(data)]) + data
        elif func == 6:
            value = struct.unpack(">H", pdu[4:6])[0]
            with self._lock:
                self.values[(unit, addr)] = value
            resp = struct.pack(">HHH", txn, 0, len(pdu)) + pdu  # echo the request PDU
        elif func == 16:
            count = struct.unpack(">H", pdu[4:6])[0]
            for i in range(count):
                value = struct.unpack(">H", pdu[6 + 2 * i:8 + 2 * i])[0]
                with self._lock:
                    self.values[(unit, addr + i)] = value
            resp = struct.pack(">HH", txn, 0) + struct.pack(">H", 5) + bytes([unit, func]) + struct.pack(">HH", addr, count)
        else:
            resp = struct.pack(">HH", txn, 0) + struct.pack(">H", 2) + bytes([unit, func])
        end = time.perf_counter()
        with self._lock:
            self.requests.append({"start": start, "end": end, "unit": unit, "func": func, "addr": addr})
        try:
            conn.sendall(resp)
        except OSError:
            pass
