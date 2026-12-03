"""Process-wide count of Modbus wire traffic, for the TX/RX indicator.

Every client (TCP and serial) reports each frame it sends or receives here, from
whichever thread pymodbus runs it on, so the lock is the only shared state. The GUI
never gets a callback from this module: it samples snapshot() on a timer, which keeps
Qt out of core/ and makes a burst of frames cost one repaint, not hundreds."""
import threading
import time


class TrafficMonitor:
    def __init__(self):
        self._lock = threading.Lock()
        self.tx_frames = 0
        self.rx_frames = 0
        self.tx_bytes = 0
        self.rx_bytes = 0
        self.last_tx = 0.0  # time.monotonic() of the latest frame, 0.0 = none yet
        self.last_rx = 0.0

    def note(self, sending, nbytes):
        now = time.monotonic()
        with self._lock:
            if sending:
                self.tx_frames += 1
                self.tx_bytes += nbytes
                self.last_tx = now
            else:
                self.rx_frames += 1
                self.rx_bytes += nbytes
                self.last_rx = now

    def snapshot(self):
        """(tx_frames, tx_bytes, last_tx, rx_frames, rx_bytes, last_rx), read together."""
        with self._lock:
            return (self.tx_frames, self.tx_bytes, self.last_tx,
                    self.rx_frames, self.rx_bytes, self.last_rx)


traffic = TrafficMonitor()
