"""Global TX / RX activity lights for the status bar.

Two small pills, "TX" and "RX". Each blinks like a hardware LED the moment ModbusLens sends
or receives a Modbus frame on ANY connection (TCP or serial, any tab, any device): hard on,
hard off, no fade. Like the pulse stretcher in real RS-485 converters, every blink is held
on long enough to be seen and followed by a short dark gap, so back-to-back frames read as
separate flashes and a busy line looks like a flickering light. Blue marks what we send and orange what comes back: two colours that are far
apart in hue, readable for colour-blind users, and not the red/green already used for
connection state.
"""
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from core.traffic import traffic

# (dark theme, light theme) -- the light variants are deeper so they keep contrast on white.
TX_COLORS = ("#19D3FF", "#0A8FC4")
RX_COLORS = ("#FFA21A", "#D96F00")

ON_S = 0.065     # each flash is held on this long, so even one fast frame is visible
OFF_S = 0.050    # then forced dark this long, so the next frame is a separate flash
TICK_MS = 15


class _Blinker:
    """Turns "a frame happened at time T" into a hardware-style on/off pulse."""

    def __init__(self):
        self.on_until = 0.0
        self.off_until = 0.0
        self.handled = 0.0

    def lit(self, last, now):
        if now < self.on_until:
            return True
        if now < self.off_until:
            return False
        if last > self.handled:  # a frame arrived while dark: flash
            self.handled = last
            self.on_until = now + ON_S
            self.off_until = self.on_until + OFF_S
            return True
        return False


class TrafficIndicator(QWidget):
    PILL_W = 46
    PILL_H = 20
    GAP = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(self.PILL_W * 2 + self.GAP + 4, self.PILL_H + 4)
        self._levels = (0.0, 0.0)
        self._blinkers = (_Blinker(), _Blinker())
        self._tooltip_key = None
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._tick()

    def _tick(self):
        tx_frames, tx_bytes, last_tx, rx_frames, rx_bytes, last_rx = traffic.snapshot()
        now = time.monotonic()
        levels = (1.0 if self._blinkers[0].lit(last_tx, now) else 0.0,
                  1.0 if self._blinkers[1].lit(last_rx, now) else 0.0)
        key = (tx_frames, rx_frames)
        if key != self._tooltip_key:
            self._tooltip_key = key
            self.setToolTip(
                f"Modbus traffic on all connections\n"
                f"TX (sent):     {tx_frames} frames, {tx_bytes} bytes\n"
                f"RX (received): {rx_frames} frames, {rx_bytes} bytes"
            )
        if levels != self._levels:
            self._levels = levels
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        pal = self.palette()
        dark = pal.window().color().lightness() < 128
        idle_dot = pal.mid().color()
        idle_text = pal.windowText().color()
        idle_text.setAlpha(150)
        font = QFont(self.font())
        font.setBold(True)
        font.setPointSizeF(max(7.5, font.pointSizeF() - 1))
        p.setFont(font)
        for i, (label, colors, level) in enumerate((("TX", TX_COLORS, self._levels[0]),
                                                     ("RX", RX_COLORS, self._levels[1]))):
            lit = QColor(colors[0] if dark else colors[1])
            x = 2 + i * (self.PILL_W + self.GAP)
            rect = QRectF(x, 2, self.PILL_W, self.PILL_H)
            # pill: border and a soft wash pick up the colour as it lights
            border = QColor(idle_dot)
            border.setAlpha(110)
            if level > 0:
                border = QColor(lit)
                border.setAlpha(int(110 + 145 * level))
                wash = QColor(lit)
                wash.setAlpha(int(70 * level))
                p.setBrush(QBrush(wash))
            else:
                p.setBrush(Qt.NoBrush)
            p.setPen(QPen(border, 1.2))
            p.drawRoundedRect(rect, self.PILL_H / 2, self.PILL_H / 2)
            # LED with a glow
            cx, cy = x + 11, 2 + self.PILL_H / 2
            if level > 0:
                glow = QRadialGradient(cx, cy, 9)
                c0 = QColor(lit)
                c0.setAlpha(int(200 * level))
                c1 = QColor(lit)
                c1.setAlpha(0)
                glow.setColorAt(0.0, c0)
                glow.setColorAt(1.0, c1)
                p.setPen(Qt.NoPen)
                p.setBrush(QBrush(glow))
                p.drawEllipse(QRectF(cx - 9, cy - 9, 18, 18))
                dot = QColor(lit)
                dot.setAlpha(int(90 + 165 * level))
            else:
                dot = QColor(idle_dot)
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(dot))
            p.drawEllipse(QRectF(cx - 3.5, cy - 3.5, 7, 7))
            # label
            text = QColor(lit) if level > 0.05 else idle_text
            p.setPen(text)
            p.drawText(QRectF(x + 19, 2, self.PILL_W - 22, self.PILL_H), Qt.AlignVCenter | Qt.AlignLeft, label)
        p.end()
