#!/usr/bin/env python3
"""Regenerate docs/assets/diagrams/*.svg from the models below.

    python tools/build_diagrams.py            # rewrite the SVGs (fails if a figure has a layout problem)
    python tools/build_diagrams.py --check    # build in memory only and verify (used by the tests)

Every figure is a short model built with tools/diagram_kit.py: sizes come from measured text,
positions from sizes, and the kit refuses to emit a figure whose boxes, text or connectors
overlap or overflow. Byte values, CRC and LRC are computed here, never typed.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from diagram_kit import (AMBER, BLUE, GREEN, INK, MUTED, RED, W, Cell, Fig, Graph, Node, Rect,  # noqa: E402
                         ascent, descent, line_height, text_width, wrap)

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "assets", "diagrams")
SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diagram_src")      # draw.io copies for editing


# ---- protocol helpers (values are computed, not typed) ---------------------------------
def crc16(data):
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def lrc(data):
    return (-sum(data)) & 0xFF


def hx(*vals):
    return " ".join(f"{v:02X}" for v in vals)


REQ = bytes([0x05, 0x03, 0x00, 0x64, 0x00, 0x02])           # unit 5, read 2 holding registers at 100
REPLY = bytes([0x05, 0x03, 0x04, 0x01, 0xF4, 0x02, 0xBC])   # registers 100-101 = 500, 700
CRC_REQ = crc16(REQ)
CRC_LO, CRC_HI = CRC_REQ & 0xFF, CRC_REQ >> 8
assert (CRC_LO, CRC_HI) == (0x84, 0x50), (CRC_LO, CRC_HI)
assert lrc(REQ) == 0x92


def field(name, value, tone="white", dash=None, minw=0, **kw):
    return Cell((name, 10, False, MUTED), (value, 13, True, INK), tone=tone, dash=dash, minw=minw, padx=7, pady=6, **kw)


def plain(text, tone="white", size=12, bold=False, minw=0, **kw):
    return Cell((text, size, bold, None), tone=tone, minw=minw, **kw)


def notes(fig, items, size=12, color=MUTED):
    for text, col in items:
        fig.para(text, size, col or color)


# =========================================================================================
FIGS = {}


def fig(name):
    def deco(fn):
        FIGS[name] = fn
        return fn
    return deco


@fig("fig-master-slave-sequence")
def master_slave():
    f = Fig("fig-master-slave-sequence", "Master / slave: one asks, one answers, and a broadcast gets no reply")
    xs = [86, 282, 412, 540]
    heads = [Cell(("Master", 13, True, INK), ("ModbusLens", 11, False, MUTED), tone="blue", minw=104),
             Cell(("Slave 1", 13, True, INK), tone="white", minw=84), Cell(("Slave 2", 13, True, INK), tone="white", minw=84),
             Cell(("Slave 3", 13, True, INK), tone="white", minw=84)]
    rects = []
    for c, x in zip(heads, xs):
        w = c.width()
        r = Rect(x - w / 2, f.y, w, c.height(), "box")
        f.scene.rect(r, "#edf2f9" if c.tone == "blue" else "#ffffff", BLUE if c.tone == "blue" else "#8aa4c4", 1.4, 6)
        f.scene.lines_in(r, c.lines, tone=c.tone)
        rects.append(r)
    top = rects[0].b
    bottom = top + 196
    for r in rects:
        f.scene.line([(r.cx, r.b), (r.cx, bottom)], "#b9c3cf", 1.2, dash="4 4", decor=True)

    def msg(y, x1, x2, color, text, dash=None, label_x=None, lines=1):
        f.scene.line([(x1, y), (x2, y)], color, 1.8, dash, arrow=True, decor=True)
        parts = text if isinstance(text, list) else [text]
        for i, t in enumerate(parts):
            f.scene.text((x1 + x2) / 2 if label_x is None else label_x, y - 7 - (len(parts) - 1 - i) * 14, t, 11, color, True, "middle")

    msg(top + 38, xs[0] + 2, xs[1] - 2, BLUE, "request: slave 1, read HR 0-9")
    msg(top + 90, xs[1] - 2, xs[0] + 2, GREEN, "reply: 10 registers of data")
    msg(top + 170, xs[0] + 2, xs[3] - 2, AMBER, ["broadcast to address 0:", "all slaves act, none reply"],
        dash="6 4", label_x=(xs[0] + xs[1]) / 2)
    f.y = bottom + 14
    f.para("Only the master starts a conversation - slaves wait to be asked. Address 0 means everyone.", 12, MUTED, align="center")
    return f


@fig("fig-rtu-frame")
def rtu_frame():
    f = Fig("fig-rtu-frame", "Modbus RTU frame: silence, address, function, data, CRC, silence")
    f.para("request: read 2 holding registers, device 5", 12, INK, align="center", gap=8)
    sil = lambda: Cell(("silence", 10, False, AMBER), (">= 3.5 ch", 10, False, AMBER), tone="amber", dash="4 3", padx=5, pady=6)
    cells = [sil(), field("addr", f"{REQ[0]:02X}", "green"), field("func", f"{REQ[1]:02X}", "green"),
             field("start hi", f"{REQ[2]:02X}"), field("start lo", f"{REQ[3]:02X}"), field("count hi", f"{REQ[4]:02X}"),
             field("count lo", f"{REQ[5]:02X}"), field("CRC lo", f"{CRC_LO:02X}", "red"), field("CRC hi", f"{CRC_HI:02X}", "red"), sil()]
    rects = f.row(cells, gap=3, uniform=True)
    f.under(rects, [("who and what", 1, 2), ("data", 3, 6), ("CRC-16 of all bytes before it", 7, 8)], size=11,
            colors={"who and what": GREEN, "CRC-16 of all bytes before it": RED})
    f.gap(8)
    f.para(f"Reply: {hx(*REPLY)} <CRC> - 2 registers = 4 data bytes = 0x01F4 (500) and 0x02BC (700).", 12, INK, align="center")
    f.para("The CRC is computed over the whole frame and catches line noise; a frame with a bad CRC is ignored, never answered. "
           "The 3.5-character silences frame the message - a gap in the middle of a frame makes receivers discard it. "
           "At 9600 baud 8N1 that is about 4 ms of silence between frames.", 12, MUTED, align="center")
    f.para("One device talks at a time; the master never sends a second request until the reply (or a timeout) ends this one.",
           12, MUTED, align="center")
    return f


@fig("fig-ascii-frame")
def ascii_frame():
    f = Fig("fig-ascii-frame", "Modbus ASCII frame: every byte as two readable characters")
    f.para(f"same request in RTU: {hx(*REQ)} + CRC (6 raw bytes + CRC)", 12, MUTED, align="center", gap=8)
    chars = [":"] + list(f"{b:02X}" for b in REQ for _ in [0])
    body = "".join(f"{b:02X}" for b in REQ) + f"{lrc(REQ):02X}"
    seq = [":"] + list(body) + ["CR", "LF"]
    tone = {}
    cells = []
    for i, ch in enumerate(seq):
        t = "amber" if ch in (":", "CR", "LF") else ("green" if 1 <= i <= 4 else ("red" if 13 <= i <= 14 else "white"))
        cells.append(Cell((ch, 15, True, INK), tone=t, padx=4, pady=9, minw=30))
    rects = f.row(cells, gap=3, uniform=True)
    f.under(rects, [("start", 0, 0), ("addr", 1, 2), ("func", 3, 4), ("start address", 5, 8), ("count", 9, 12), ("LRC", 13, 14), ("end", 15, 16)],
            size=10, colors={"addr": GREEN, "func": GREEN, "LRC": RED})
    f.gap(8)
    f.para('The leading ":" (0x3A) and the trailing CR/LF frame the message - no timing silence is needed, so terminals and loggers '
           "can follow along. The LRC is a simple byte-sum check (weaker than RTU's CRC).", 12, MUTED)
    f.para("ASCII mode carries half the data per second of RTU at the same baud rate (2 characters per byte) and is rare today - "
           'most "ASCII" devices really want plain RTU.', 12, MUTED)
    f.para("In ModbusLens pick RTU unless the device's manual explicitly says ASCII.", 12, INK)
    return f


@fig("fig-mbap-frame")
def mbap_frame():
    f = Fig("fig-mbap-frame", "Modbus TCP frame: MBAP header (7 bytes) + PDU, byte by byte")
    f.para("A real request: read 2 holding registers from unit 5, registers 100-101", 12, INK, gap=8)
    req = [field("txn id", "00 01", "blue"), field("proto id", "00 00", "blue"), field("length", "00 06", "blue"),
           field("unit id", "05", "blue"), field("function", "03", "green"), field("start reg", "00 64", "green"),
           field("count", "00 02", "green")]
    r = f.row(req, gap=3, align="left")
    f.under(r, [("MBAP header - 7 bytes", 0, 3)], size=10, colors={})
    f.gap(2)
    f.under(r, [("PDU: function + data", 4, 6)], size=10, colors={"PDU: function + data": GREEN})
    f.gap(8)
    f.para("The header says where the reply goes (transaction id), which protocol, how many bytes follow, and which unit.", 11, MUTED)
    f.para("Reply (same MBAP layout, echoed transaction id):", 12, INK, gap=8)
    rep = [field("txn id", "00 01", "blue"), field("proto id", "00 00", "blue"), field("length", "00 07", "blue"),
           field("unit id", "05", "blue"), field("function", "03", "green"), field("byte count", "04", "green"),
           field("reg 100", "01 F4", "green"), field("reg 101", "02 BC", "green")]
    f.row(rep, gap=3, align="left")
    f.gap(10)
    f.para("registers 100-101 hold 0x01F4 = 500 and 0x02BC = 700", 12, INK)
    f.para("The transaction id lets several requests be in flight at once on one TCP connection - the reply is matched by id, "
           "not by order. The unit id travels inside the frame for gateways. The length field counts the bytes that follow it.", 12, MUTED)
    f.para("Port 502. No CRC: TCP already checks delivery.", 12, RED)
    return f


@fig("fig-rtu-over-tcp")
def rtu_over_tcp():
    f = Fig("fig-rtu-over-tcp", "RTU over TCP: an RTU frame inside a plain TCP connection")
    nodes = [Node("pc", ("ModbusLens", 13, True, None), ('"RTU over TCP" mode', 11, False, MUTED), col=0, row=0, tone="blue", minw=150),
             Node("gw", ("Serial-to-Ethernet", 13, True, None), ("gateway (e.g. Waveshare)", 11, False, MUTED), col=2, row=0, minw=170),
             Node("bus", ("RS-485 line", 13, True, None), ("devices 1..N", 11, False, MUTED), col=2, row=1, minw=170)]
    g = Graph(f, nodes, cols=3, vgap=46)
    g.edge("pc", "gw", "r", "l", label="raw RTU bytes over TCP", color=BLUE, both=False)
    g.edge("gw", "bus", "b", "t", label="serial side", color=GREEN)
    f.gap(14)
    f.para("The gateway does NOT build MBAP headers - it just wires the serial line to TCP (any TCP port, often 502 or 8899).",
           12, INK, align="center")
    f.para("Because there is no MBAP header, there is no transaction id: one request at a time on the connection, and the unit id "
           "inside the RTU frame picks the device behind the gateway. The gateway does not check the CRC - it forwards whatever "
           "you send, CRC included.", 12, MUTED, align="center")
    return f


@fig("fig-tcp-vs-rtu")
def tcp_vs_rtu():
    f = Fig("fig-tcp-vs-rtu", "The same request in Modbus TCP and Modbus RTU")
    cw = 66
    f.para("Modbus TCP - Ethernet, port 502", 13, BLUE, True, gap=4)
    tcp = [field("txn id", "00 01", "blue", minw=cw), field("proto", "00 00", "blue", minw=cw), field("length", "00 06", "blue", minw=cw),
           field("unit", "05", "blue", minw=cw), field("func", "03", "green", minw=cw), field("start", "00 64", "green", minw=cw),
           field("count", "00 02", "green", minw=cw)]
    rt = f.row(tcp, gap=4, align="left", uniform=True)
    f.under(rt, [("MBAP header", 0, 3), ("PDU", 4, 6)], size=10, colors={"PDU": GREEN})
    f.gap(10)
    f.para("Modbus RTU - serial RS-485 / RS-232", 13, GREEN, True, gap=4)
    shift = rt[3].x
    rtu = [field("addr", "05", "blue", minw=cw), field("func", "03", "green", minw=cw), field("start", "00 64", "green", minw=cw),
           field("count", "00 02", "green", minw=cw), field("CRC", f"{CRC_LO:02X} {CRC_HI:02X}", "red", minw=cw)]
    rr = f.row(rtu, gap=4, x0=shift, align="left", uniform=True)
    f.under(rr, [("the same PDU", 1, 3), ("CRC-16", 4, 4)], size=10, colors={"the same PDU": GREEN, "CRC-16": RED})
    f.gap(10)
    half = (f.avail - 16) / 2
    y0 = f.y
    left = ["unit id sits in the MBAP header", "no CRC (TCP checks delivery)", "several requests in flight", "no silence needed"]
    right = ["unit id is the first byte", "CRC-16 required", "one request at a time", "3.5-character silence frames each message"]
    yl = yr = y0
    for items, x, col in ((left, f.m, BLUE), (right, f.m + half + 16, GREEN)):
        y = y0
        for t in items:
            for ln in wrap(t, 12, False, half):
                h = line_height(12)
                f.scene.text(x, y + h / 2 + (ascent(12) - descent(12)) / 2, ln, 12, col, False, "start")
                y += h
        yl = max(yl, y)
    f.y = yl + 8
    f.para("Identical function codes, identical data payload - only the envelope differs.", 12, INK, align="center")
    return f


@fig("fig-unit-id-gateways")
def unit_id():
    f = Fig("fig-unit-id-gateways", "Unit ID: the routing number behind a gateway")
    f.para("Request sent to the gateway's IP:", 13, INK, True, gap=8)
    cells = [field("unit ID", "03", "blue", minw=96), field("function", "03", minw=96), field("start", "00 64", minw=96), field("count", "00 02", minw=96)]
    rr = f.row(cells, gap=4, align="left", uniform=True)
    f.gap(8)
    f.para("Only the Unit ID changes from slave to slave - the IP address is always the gateway's.", 12, MUTED, gap=10)
    f.scene.line([(f.m + 40, f.y), (f.m + 40, f.y + 28)], BLUE, 1.8, arrow=True, decor=True)
    f.scene.text(f.m + 52, f.y + 18, "the gateway forwards the frame, Unit ID kept", 11, BLUE, True, "start")
    f.y += 36
    f.para("Who answers:", 13, INK, True, gap=6)
    rows = [("Unit ID 1", "Slave 1 answers", "white"), ("Unit ID 2", "Slave 2 answers", "white"),
            ("Unit ID 3", "Slave 3 answers  <-  this request", "blue")]
    for a, b, tone in rows:
        f.row([Cell((a, 12, tone == "blue", None), tone=tone, minw=110, padx=10, pady=5),
               Cell((b, 12, tone == "blue", None), tone=tone, minw=300, padx=10, pady=5)], gap=4, align="left", uniform=False)
        f.gap(3)
    return f


@fig("fig-four-tables")
def four_tables():
    f = Fig("fig-four-tables", "The four Modbus data tables")
    f.gap(2)
    f.table_card("green", "Coils", "1 bit each per entry", "read / write", "function codes: 01 read, 05 write one, 15 write many")
    f.gap(8)
    f.table_card("red", "Discrete Inputs", "1 bit each per entry", "read-only", "function codes: 02 read")
    f.gap(8)
    f.table_card("green", "Holding Registers", "16 bits each per entry", "read / write", "function codes: 03 read, 06 write one, 16 write many, 22 mask write, 23 read+write")
    f.gap(8)
    f.table_card("red", "Input Registers", "16 bits each per entry", "read-only", "function codes: 04 read")
    f.gap(12)
    f.para("Each table is numbered from 0. The four tables are completely independent: coil 5 and register 5 are different things.",
           12, MUTED, align="center")
    return f


@fig("fig-bits-of-register")
def bits_of_register():
    f = Fig("fig-bits-of-register", "One 16-bit register: bits, unsigned and signed")
    value = 0x8100
    f.para("bit 15 (most significant)  ...  bit 0 (least significant)", 11, MUTED, align="center", gap=6)
    cells = []
    for bit in range(15, -1, -1):
        on = (value >> bit) & 1
        cells.append(Cell((str(on), 14, True, INK), tone="blue" if on else "white", padx=3, pady=7, minw=30, sw=1.6 if on else 1.0))
    rects = f.row(cells, gap=4, uniform=True)
    f.under(rects, [(str(15 - i), i, i) for i in range(16)], size=10)
    f.gap(10)
    f.para(f"0x{value:04X} = 1000 0001 0000 0000", 14, INK, True, align="center", gap=4)
    unsigned = value
    signed = value - 65536
    f.para(f"as unsigned (U16):  32768 + 256 = {unsigned}", 13, GREEN, True, align="center", gap=2)
    f.para(f"as signed (S16, two's complement):  {unsigned} - 65536 = {signed}", 13, RED, True, align="center", gap=8)
    f.para("Same bits, different meaning: choosing the Format in ModbusLens (U16 / S16) decides how the value is shown. "
           f"If a device shows {unsigned} when you expect {signed}, flip the format.", 12, MUTED, align="center")
    return f


@fig("fig-flow-which-function")
def which_function():
    f = Fig("fig-flow-which-function", "Which function code do I need?")
    nodes = [Node("a", "can you write it?", ("(datasheet: R/W)", 11, False, MUTED), col=1, row=0, colspan=2, kind="diamond", bold=True, tone="white"),
             Node("b", "single bit?", ("(on / off)", 11, False, MUTED), col=0, row=1, kind="diamond", bold=True),
             Node("c", "single bit?", ("(on / off)", 11, False, MUTED), col=3, row=1, kind="diamond", bold=True),
             Node("coil", "01 / 05 / 15", ("coils", 11, False, MUTED), col=0, row=2, tone="green", bold=True),
             Node("hold", "03 / 06 / 16 / 22 / 23", ("holding registers", 11, False, MUTED), col=1, row=1, tone="green", bold=True),
             Node("inp", "04", ("input registers", 11, False, MUTED), col=2, row=1, tone="red", bold=True),
             Node("disc", "02", ("discrete inputs", 11, False, MUTED), col=3, row=2, tone="red", bold=True)]
    g = Graph(f, nodes, cols=4, hgap=12, vgap=40, row_gaps={0: 46, 1: 40})
    g.edge("a", "b", "l", "t", label="writable", color=GREEN, label_side="above")
    g.edge("a", "c", "r", "t", label="read-only", color=RED, label_side="above")
    g.edge("b", "coil", "b", "t", label="yes: coil", color=GREEN)
    g.edge("b", "hold", "r", "l", label="no", color=GREEN, label_side="above")
    g.edge("c", "disc", "b", "t", label="yes", color=RED)
    g.edge("c", "inp", "l", "r", label="no", color=RED, label_side="above")
    f.gap(14)
    f.para("Reads: FC 01 / 02 / 03 / 04. Writes: FC 05 / 06 single, FC 15 / 16 multiple. FC 22 sets bits with a mask; FC 23 writes and reads in one request.", 12, MUTED, align="center")
    return f


@fig("fig-fc-read-holding")
def fc_read_holding():
    f = Fig("fig-fc-read-holding", "FC 03 Read Holding Registers: request and reply layout")
    f.para("Request: unit id + function + 4 payload bytes", 13, INK, True, gap=6)
    f.row([field("unit", "05", "blue"), field("func", "03", "green"), field("first register", "00 64", minw=110), field("how many", "00 02", minw=110)],
          gap=4, align="left")
    f.gap(14)
    f.para("Reply: byte count, then 2 bytes per register", 13, INK, True, gap=6)
    f.row([field("unit", "05", "blue"), field("func", "03", "green"), field("byte count", "04"), field("reg 100", "01 F4"), field("reg 101", "02 BC")],
          gap=4, align="left")
    f.gap(14)
    f.para("Max 125 registers per read. An exception instead of data looks like  05 83 02  - the function OR'd with 0x80, then an "
           "exception code (here 02 = illegal data address).", 12, MUTED)
    return f


@fig("fig-fc-write-single")
def fc_write_single():
    f = Fig("fig-fc-write-single", "FC 06 Write Single Register: the reply echoes the request")
    f.para("Request: write 4000 (0x0FA0) to register 100", 13, INK, True, gap=6)
    cells = lambda: [field("unit", "05", "blue"), field("func", "06", "green"), field("register", "00 64", minw=100), field("value", "0F A0", minw=100)]
    f.row(cells(), gap=4, align="left")
    f.gap(14)
    f.para("Success reply: byte-for-byte the same as the request", 13, GREEN, True, gap=6)
    f.row(cells(), gap=4, align="left")
    f.gap(14)
    f.para("If the reply does not match what you sent, something else answered - treat it as a failure.", 12, RED)
    return f


@fig("fig-fc-write-multiple")
def fc_write_multiple():
    f = Fig("fig-fc-write-multiple", "FC 16 (0x10) Write Multiple Registers")
    f.para("Request: write 0x0FA0 (4000) and 0x1F40 (8000) to registers 100-101", 13, INK, True, gap=6)
    f.row([field("unit", "05", "blue"), field("func", "10", "green"), field("start reg", "00 64"), field("quantity", "00 02"),
           field("byte count", "04"), field("reg 100", "0F A0", "green"), field("reg 101", "1F 40", "green")], gap=3, align="left")
    f.gap(14)
    f.para("Reply is short - just an echo of start and quantity:", 13, INK, True, gap=6)
    f.row([field("unit", "05", "blue"), field("func", "10", "green"), field("start reg", "00 64"), field("quantity", "00 02")], gap=3, align="left")
    f.gap(14)
    f.para("Max 123 registers per write. Some devices only accept FC 16 in blocks matching their map - split writes along the block "
           "edges the datasheet shows.", 12, MUTED)
    return f


@fig("fig-fc-bits")
def fc_bits():
    f = Fig("fig-fc-bits", "Bit functions: FC 01/02 read coils and inputs, FC 05 writes a coil")
    f.para("FC 01 request: read 8 coils from 20 to 27", 13, INK, True, gap=6)
    f.row([field("unit", "05", "blue"), field("func", "01", "green"), field("first coil", "00 14", minw=96), field("how many", "00 08", minw=96)],
          gap=4, align="left")
    f.gap(14)
    f.para("Reply: one data byte, coils packed least-significant bit first", 13, INK, True, gap=6)
    f.row([field("unit", "05", "blue"), field("func", "01", "green"), field("byte count", "01", minw=96),
           field("coils 27..20", "0D", "green", minw=96)], gap=4, align="left")
    f.gap(14)
    f.para("0D = 0000 1101: coil 20 is bit 0 (rightmost) - coil 20 ON, 21 OFF, 22 ON, 23 ON, 24-27 OFF.", 12, INK)
    f.para("FC 05 write single coil: value 0xFF00 = ON, 0x0000 = OFF (anything else is illegal).", 12, MUTED)
    return f


@fig("fig-exception-reply")
def exception_reply():
    f = Fig("fig-exception-reply", "The exception reply: function + 0x80, then a reason code")
    f.para("Request  05 03 00 64 00 02  fails with:", 12, INK, align="center", gap=8)
    r = f.row([field("unit id", "05", "blue", minw=110), field("function | 0x80", "83", "red", minw=140), field("exception code", "02", "red", minw=130)],
              gap=4, align="center")
    f.under(r, [("0x03 + 0x80 = 0x83: the error bit is set", 1, 1)], size=10, colors={"0x03 + 0x80 = 0x83: the error bit is set": RED})
    f.gap(8)
    for t in ["01 illegal function - the device does not implement FC 03 (wrong table?)",
              "02 illegal data address - register(s) not in the device's map",
              "03 illegal data value - quantity or value out of range (e.g. 130 registers)",
              "04 server device failure - the device choked on a valid request",
              "06 server device busy - retry later",
              "0A gateway path unavailable / 0B target did not respond - the downstream device is offline"]:
        f.para(t, 12, INK, gap=2)
    return f


@fig("fig-flow-what-to-type")
def what_to_type():
    f = Fig("fig-flow-what-to-type", "What address do I type? (the 40001-style decoders)")
    nodes = [Node("a", 'Datasheet says: 40101 - or 4x101, or "HR 100"', col=0, colspan=3, row=0, tone="blue", bold=True, kind="pill"),
             Node("b", "40101 -> 101 - 1 -> 100: raw address 100", col=0, colspan=3, row=1, bold=True),
             Node("c", "Address Table: start = 100, count = 2", col=0, colspan=3, row=2, bold=True),
             Node("d", "value looks right?", col=1, row=3, kind="diamond", bold=True),
             Node("ok", "done", col=2, row=3, tone="green", kind="pill", bold=True),
             Node("no", "try address - 1", ("or tick 0-Based Addressing", 11, False, MUTED), col=0, row=3, tone="red", bold=True)]
    g = Graph(f, nodes, cols=3, vgap=34, row_gaps={0: 30, 1: 30, 2: 30})
    g.edge("a", "b", "b", "t", label="strip the table digit")
    g.edge("b", "c", "b", "t", label="enter it")
    g.edge("c", "d", "b", "t")
    g.edge("d", "ok", "r", "l", label="yes", color=GREEN, label_side="above")
    g.edge("d", "no", "l", "r", label="no", color=RED, label_side="above")
    f.gap(14)
    f.para('The "40001 convention" means holding register 0. Not every vendor counts the same way.', 12, MUTED, align="center")
    return f


@fig("fig-32-64-bit-regs")
def wide_regs():
    f = Fig("fig-32-64-bit-regs", "Wide values span several registers: 2 for 32-bit, 4 for 64-bit")
    f.para("32-bit value 0x41 20 00 00 (float 10.0) in two consecutive registers:", 12, INK, gap=6)
    f.row([field("reg 100 (high word)", "41 20", "blue", minw=140), field("reg 101 (low word)", "00 00", "blue", minw=140)], gap=4, align="left")
    f.gap(14)
    f.para("64-bit value 0x40 08 00 00 00 00 00 00 (double 3.0) in four registers:", 12, INK, gap=6)
    f.row([field("reg 200 (MSW)", "40 08", "green", minw=100), field("reg 201", "00 00", "green", minw=100),
           field("reg 202", "00 00", "green", minw=100), field("reg 203 (LSW)", "00 00", "green", minw=100)], gap=4, align="left")
    f.gap(14)
    f.para("Reading a 32-bit value is ONE read of 2 registers starting at 100 - ModbusLens stitches the words together. It is never "
           "two separate 1-register reads: the pair must come back from the same moment, or a value changing between reads looks corrupted.", 12, MUTED)
    f.para("Count limit: one request carries at most 125 registers, so a 64-bit value is always safe.", 12, MUTED)
    return f


@fig("fig-byte-order-abcd")
def byte_order():
    f = Fig("fig-byte-order-abcd", "The same float 10.0 in the four byte/word orders (0x41200000)")
    f.gap(2)
    bytes_ = {"A": "41", "B": "20", "C": "00", "D": "00"}
    rows = [("ABCD", "ABCD", 'big-endian "straight" - the common case'), ("CDAB", "CDAB", "word-swapped - the most common confusion"),
            ("BADC", "BADC", "bytes swapped inside each word"), ("DCBA", "DCBA", 'little-endian "reversed"')]
    for name, order, desc in rows:
        y = f.y
        cells = [Cell((ch, 10, False, MUTED), (bytes_[ch], 13, True, INK), tone="blue" if ch in "AB" else "green", padx=6, pady=5, minw=44) for ch in order]
        rects = f.row(cells, gap=3, align="left", x0=96, avail=240, uniform=True)
        f.scene.text(f.m, rects[0].cy + 6, name, 15, BLUE, True, "start")
        x = rects[-1].r + 16
        for i, ln in enumerate(wrap(desc, 12, False, W - f.m - x)):
            f.scene.text(x, rects[0].cy + 4 + (i - (len(wrap(desc, 12, False, W - f.m - x)) - 1) / 2) * 15, ln, 12, MUTED, False, "start")
        f.gap(10)
    f.para("The bytes in the device's registers are fixed; only the NAME of the order changes. ModbusLens calls these ABCD / CDAB / "
           "BADC / DCBA - pick the one that makes the number plausible. (A and B are the high word, C and D the low word.)", 12, MUTED)
    return f


@fig("fig-string-in-registers")
def string_regs():
    f = Fig("fig-string-in-registers", 'Text in registers: "PUMP 1" packed two characters per register')
    f.gap(2)
    cells = [Cell(("reg 10", 10, False, MUTED), ("50 55", 13, True, INK), ("'P' 'U'", 11, False, BLUE), tone="white", minw=110),
             Cell(("reg 11", 10, False, MUTED), ("4D 50", 13, True, INK), ("'M' 'P'", 11, False, BLUE), tone="white", minw=110),
             Cell(("reg 12", 10, False, MUTED), ("20 31", 13, True, INK), ("' ' '1'", 11, False, BLUE), tone="white", minw=110)]
    f.row(cells, gap=4, align="left")
    f.gap(12)
    f.para("0x5055 = 'PU'    0x4D50 = 'MP'    0x2031 = ' 1'  (space, one)", 12, INK, True, gap=8)
    f.para("Two characters per 16-bit register, usually ASCII, often padded with spaces or NULs. Endianness matters for text too: "
           "CDAB order scrambles the pair inside each register.", 12, MUTED)
    f.para("In ModbusLens choose the ASCII / STRING format on a tag or in the Data Decoder to see it; some devices use 1 character "
           "per register instead - check the datasheet.", 12, MUTED)
    return f


@fig("fig-scaling-example")
def scaling():
    f = Fig("fig-scaling-example", "Scaling: raw register value times a factor = engineering units")
    nodes = [Node("raw", ("Device register 40011", 13, True, None), ("raw value: 2305", 12, False, None), col=0, row=0, minw=170),
             Node("eng", ("What it means", 13, True, None), ("230.5 V", 18, True, None), col=2, row=0, tone="green", minw=170)]
    g = Graph(f, nodes, cols=3, vgap=30)
    g.edge("raw", "eng", "r", "l", label="x 0.1", color=BLUE)
    f.gap(14)
    f.para('The datasheet says "measured voltage = register value x 0.1 V". ModbusLens tags have a Scale field: enter 0.1 (and an '
           "Offset if the datasheet adds one: value = raw x scale + offset).", 12, INK)
    f.para("Everywhere the tag appears - Tags Monitoring, Trend, CSV, scripts, alarms - you see 230.5 V, while the wire still carries "
           'plain 2305. Alarms compare scaled values: "> 250" fires above 250 V.', 12, MUTED)
    f.para("Watch the decimal position: 0.1 vs 0.01 is a very common ten-times-off mistake.", 12, RED)
    return f


@fig("fig-address-layers")
def address_layers():
    f = Fig("fig-address-layers", "The same register at every layer")
    nodes = [Node("a", 'Datasheet: "holding register 40101"', col=0, row=0),
             Node("b", "You type address 101 in ModbusLens (1-based mode)", col=0, row=1),
             Node("c", "ModbusLens sends FC 03, starting at offset 100", col=0, row=2, tone="blue", bold=True),
             Node("d", "The device answers with the value it keeps at offset 100", col=0, row=3)]
    g = Graph(f, nodes, cols=1, vgap=26, width=460, left=(W - 460) / 2)
    for x, y in (("a", "b"), ("b", "c"), ("c", "d")):
        g.edge(x, y, "b", "t")
    return f


@fig("fig-address-flow")
def address_flow():
    f = Fig("fig-address-flow", "Choosing the addressing mode from what the datasheet says")
    nodes = [Node("q", "What does the datasheet say?", col=1, row=0, kind="pill", tone="blue", bold=True, colspan=1),
             Node("a", ('"40101" (4x label)', 12, True, None), "drop the block digit, type 101 (1-based)", col=0, row=1),
             Node("b", ('"offset 100"', 12, True, None), "tick 0-Based Addressing, type 100", col=1, row=1),
             Node("c", ("Not sure?", 12, True, None), "read it both ways and compare with the display", col=2, row=1),
             Node("r", "1-based mode (default): ModbusLens subtracts 1 before sending.", "0-based mode: ModbusLens sends the number as-is.",
                  col=0, row=2, colspan=3, tone="blue")]
    g = Graph(f, nodes, cols=3, vgap=34)
    g.edge("q", "a", "b", "t")
    g.edge("q", "b", "b", "t")
    g.edge("q", "c", "b", "t")
    g.edge("a", "r", "b", "t")
    g.edge("b", "r", "b", "t")
    g.edge("c", "r", "b", "t")
    return f


@fig("fig-flow-no-response")
def no_response():
    f = Fig("fig-flow-no-response", "No response at all - work through this list")
    f.row([Cell(("every request times out", 13, True, RED), tone="red", minw=240, pady=9)], align="center")
    f.arrow_down(16)
    steps = ["Right COM port / IP and port? Check Device Manager or netstat, not the adapter's label.",
             "Serial settings match the device? Baud, parity, stop bits - one bit off kills every frame.",
             "RS-485 A/B swapped? Try swapping the pair; check the adapter's TX/RX lights.",
             "Unit ID correct? 1 is common, 255 on some TCP devices; try the Scanner tab.",
             "Only one master on the wire - is another tool still polling? Close it.",
             "TCP: ping the device and check firewalls. Gateway: is the serial side even wired?",
             "Still nothing: power-cycle the device, then try a slower baud rate with a short cable."]
    for i, t in enumerate(steps, 1):
        f.textbox(t, "red" if i == 1 else "white", 12, number=i)
        if i < len(steps):
            f.arrow_down(10)
    return f


@fig("fig-flow-value-wrong")
def value_wrong():
    f = Fig("fig-flow-value-wrong", "A reply arrives, but the value looks wrong")
    nodes = [Node("s", "reply OK, value absurd", col=1, row=0, kind="pill", tone="amber", bold=True),
             Node("q1", "way too large, or odd powers of 10?", col=1, row=1, kind="diamond", bold=True),
             Node("a1", "scale factor:", "2305 x 0.1 = 230.5 V", col=2, row=1, tone="amber", bold=True),
             Node("q2", "plausible but nonsensical?", col=1, row=2, kind="diamond", bold=True),
             Node("a2", "bytes swapped: try another byte order", ("(ABCD / CDAB / BADC / DCBA)", 11, False, MUTED), col=2, row=2, tone="amber", bold=True),
             Node("a3", "still wrong?", "wrong table (input vs holding) or off-by-one address - compare with Raw Data", col=0, row=3, colspan=3, tone="red")]
    g = Graph(f, nodes, cols=3, vgap=34)
    g.edge("s", "q1", "b", "t")
    g.edge("q1", "a1", "r", "l", label="yes", color=AMBER, label_side="above")
    g.edge("q1", "q2", "b", "t", label="no")
    g.edge("q2", "a2", "r", "l", label="yes", color=AMBER, label_side="above")
    g.edge("q2", "a3", "b", "t", label="no")
    return f


@fig("fig-polling-timeline")
def polling_timeline():
    f = Fig("fig-polling-timeline", "Polling timeline: each cycle must finish before the next starts")
    unit = 80
    x0 = 120

    def box(lane_y, start, length, text, tone, h=30, anchor="middle"):
        r = Rect(x0 + start * unit, lane_y, length * unit, h, "box")
        f.scene.rect(r, {"blue": "#edf2f9", "green": "#e9f3ec", "red": "#f8ecec", "amber": "#f8f0e0"}[tone],
                     {"blue": BLUE, "green": GREEN, "red": RED, "amber": AMBER}[tone], 1.3, 5)
        col = {"blue": INK, "green": GREEN, "red": RED, "amber": AMBER}[tone]
        f.scene.lines_in(r, [(text, 11, False, col)], tone=tone)
        return r

    def lane(label, y, color):
        f.scene.text(f.m, y + 20, label, 12, color, True, "start")

    f.gap(4)
    y = f.y
    lane("fast device", y, GREEN)
    a = box(y, 0, 1, "request 1", "blue")
    b = box(y, 1, 1, "reply", "green")
    box(y, 3, 1, "request 2", "blue")
    box(y, 4, 1, "reply", "green")
    f.scene.line([(a.x, y + 40), (x0 + 3 * unit, y + 40)], GREEN, 1.6, arrow=True, decor=True)
    f.scene.text((a.x + x0 + 3 * unit) / 2, y + 58, "poll interval: the next request starts here", 11, GREEN, True, "middle")
    f.y = y + 72
    f.gap(12)
    y = f.y
    lane("slow device", y, RED)
    box(y, 0, 1, "request 1", "blue")
    box(y, 1, 4, "reply arrives after 900 ms ...", "red")
    y2 = y + 40
    box(y2, 3, 1, "request 2", "amber")
    f.scene.text(x0 + 4 * unit + 10, y2 + 20, "sent too early", 11, AMBER, True, "start")
    f.scene.text(f.m, y2 + 20, "interval too short:", 11, AMBER, True, "start")
    f.y = y2 + 36
    f.gap(10)
    f.scene.line([(x0, f.y), (x0 + 5.6 * unit, f.y)], MUTED, 1.6, arrow=True, decor=True)
    f.scene.text(x0 + 5.6 * unit + 4, f.y + 4, "time", 11, MUTED, False, "start")
    f.y += 14
    f.gap(8)
    f.para("Reply 1 is still pending when request 2 goes out: replies overlap and timeouts pile up. Set the poll interval above the "
           "worst-case response time, not the typical one.", 12, MUTED, align="center")
    return f


@fig("fig-register-array")
def register_array():
    f = Fig("fig-register-array", "One holding-register table, three ways of naming its entries")
    f.gap(2)
    cells = []
    for k in range(6):
        hl = k == 2
        cells.append(Cell((f"offset {k}", 11, hl, INK if hl else MUTED), (f"register {k + 1}", 11, hl, None),
                          (f"{40001 + k}", 12, True, BLUE if hl else INK), tone="blue" if hl else "white", minw=88, pady=9, sw=1.8 if hl else 1.2))
    f.row(cells, gap=4, uniform=True)
    f.gap(12)
    f.para("The same entry: wire offset 2, register 3, datasheet label 40003.", 12, INK, True, align="center", gap=4)
    f.para("1-based mode: type 3  |  0-based mode: type 2", 12, MUTED, align="center")
    return f


@fig("fig-rs485-daisychain")
def daisychain():
    f = Fig("fig-rs485-daisychain", "RS-485 daisy chain: one pair, devices tapped in along the line")
    f.gap(4)
    f.para("A --- B (twisted pair)", 12, MUTED, align="center", gap=8)
    bus_y = f.y + 8
    term_w = 34
    left = Rect(f.m + 2, bus_y - 10, term_w, 20, "box")
    right = Rect(W - f.m - 2 - term_w, bus_y - 10, term_w, 20, "box")
    for r in (left, right):
        f.scene.rect(r, "#f8f0e0", AMBER, 1.5, 4)
    f.scene.line([(left.r, bus_y - 3), (right.x, bus_y - 3)], INK, 2.2, decor=True, ends=(left, right))
    f.scene.line([(left.r, bus_y + 3), (right.x, bus_y + 3)], INK, 2.2, decor=True, ends=(left, right))
    f.scene.text(left.cx, bus_y + 24, "120 ohm", 11, AMBER, True, "middle")
    f.scene.text(right.cx, bus_y + 24, "120 ohm", 11, AMBER, True, "middle")
    f.y = bus_y + 40
    cells = [Cell(("Device 1", 13, True, INK), ("unit 1", 11, False, MUTED), tone="blue", minw=120),
             Cell(("Device 2", 13, True, INK), ("unit 2", 11, False, MUTED), tone="blue", minw=120),
             Cell(("Device 3", 13, True, INK), ("unit 3", 11, False, MUTED), tone="blue", minw=120)]
    rects = f.row(cells, gap=60, align="center")
    for r in rects:
        f.scene.line([(r.cx, bus_y + 3), (r.cx, r.y)], BLUE, 1.8, decor=True, ends=(r,))
    f.gap(14)
    f.para("The trunk runs device to device (daisy chain); the taps are short. Termination (120 ohm) only at the two physical ENDS "
           "of the line - not on every device.", 12, MUTED, align="center")
    return f


@fig("fig-rs485-wrong-star")
def wrong_star():
    f = Fig("fig-rs485-wrong-star", "Wrong: star wiring from one point to every device")
    f.gap(2)
    hub = f.row([Cell(("hub", 14, True, RED), ("(one point)", 11, False, MUTED), tone="red", minw=110)], align="center")[0]
    f.gap(54)
    devs = f.row([Cell(("Device", 13, True, INK), ("long branch", 11, False, MUTED), tone="white", minw=120) for _ in range(3)], gap=70, align="center")
    for d in devs:
        f.scene.line([(hub.cx, hub.b), (d.cx, d.y)], RED, 2.2, decor=True, ends=(hub, d))
    f.gap(14)
    f.para("Long, unequal branches reflect signals; reflections corrupt frames at speed. It works sometimes and fails when devices "
           "switch on - the classic intermittent RS-485 bug. Re-wire as a daisy chain.", 12, RED, align="center")
    return f


@fig("fig-ab-naming")
def ab_naming():
    f = Fig("fig-ab-naming", "A and B are not standardized - same pair, opposite names")
    f.para("Vendor conventions differ - check this against YOUR device manual:", 12, INK, gap=8)
    for name, a, b in (("Vendor A (common)", "A = D+ (inverting)", "B = D- (non-inverting)"), ("Vendor B", "A = D- (non-inverting)", "B = D+ (inverting)")):
        f.row([Cell((name, 13, True, INK), tone="blue", minw=180), Cell((a, 12, False, INK), minw=200), Cell((b, 12, False, INK), minw=200)],
              gap=4, align="left")
        f.gap(6)
    f.gap(6)
    f.para("Swapping the pair usually makes everything time out - and costs nothing to try. If a device talks on one vendor's "
           'convention, "A to A" between different vendors may be A to B in reality.', 12, MUTED)
    f.para("Common (signal ground / GND) helps in noisy environments - connect it if both sides offer it.", 12, MUTED)
    f.para("ModbusLens does not care about names: it just opens the COM port. Only the wiring matters.", 12, INK)
    return f


@fig("fig-usb-adapter")
def usb_adapter():
    f = Fig("fig-usb-adapter", "USB to RS-485 adapter: what plugs where")
    nodes = [Node("pc", ("ModbusLens PC", 13, True, None), ("COM port appears", 11, False, MUTED), col=0, row=0, tone="blue", minw=150),
             Node("ad", ("USB-RS485 adapter", 13, True, None), ("A+  B-  GND terminals", 11, False, MUTED), col=1, row=0, minw=160),
             Node("dev", ("Device RS-485 port", 13, True, None), ("D+  D-  GND", 11, False, MUTED), col=2, row=0, minw=150)]
    g = Graph(f, nodes, cols=3, hgap=60, vgap=20)
    g.edge("pc", "ad", "r", "l", label="USB", color=GREEN, both=True, label_side="above")
    g.edge("ad", "dev", "r", "l", label="pair", color=BLUE, both=True, label_side="above")
    f.gap(14)
    f.para('Windows shows it as e.g. "COM3"; Linux as /dev/ttyUSB0 - pick exactly that in ModbusLens.', 12, MUTED, align="center")
    f.para("If the driver did not install, the port never appears - check Device Manager / lsusb first.", 12, MUTED, align="center")
    f.para("USB adapters rarely have termination built in - add 120 ohm at the line ends as shown above.", 12, MUTED, align="center")
    return f


@fig("fig-gateway-topology")
def gateway_topology():
    f = Fig("fig-gateway-topology", "Modbus TCP to RTU through a gateway")
    nodes = [Node("pc", ("ModbusLens", 13, True, None), ("Modbus TCP client", 11, False, MUTED), col=0, row=1, tone="blue", minw=140),
             Node("gw", ("Gateway", 13, True, None), ("TCP 502 <-> RTU", 11, False, MUTED), col=1, row=1, minw=140),
             Node("s1", ("Slave 1", 13, True, None), ("Unit ID 1", 11, False, MUTED), col=2, row=0, minw=110),
             Node("s2", ("Slave 2", 13, True, None), ("Unit ID 2", 11, False, MUTED), col=2, row=1, minw=110),
             Node("s3", ("Slave 3", 13, True, None), ("Unit ID 3", 11, False, MUTED), col=2, row=2, minw=110)]
    g = Graph(f, nodes, cols=3, hgap=112, vgap=22)
    g.edge("pc", "gw", "r", "l", label="Modbus TCP", color=BLUE, both=True, label_side="above")
    f.scene.text((g.nodes["pc"].rect.r + g.nodes["gw"].rect.x) / 2, g.nodes["pc"].rect.cy + 18, "IP + port 502", 10, MUTED, False, "middle")
    g.edge("gw", "s1", "r", "l", color=GREEN)
    g.edge("gw", "s2", "r", "l", label="RS-485", color=GREEN, label_side="above", label_at=0.76)
    g.edge("gw", "s3", "r", "l", color=GREEN)
    f.gap(14)
    f.para("The gateway relays every request to the serial bus (an A/B pair, all slaves on the same wires); the Unit ID inside the "
           "request selects the slave.", 12, MUTED, align="center")
    return f


# =========================================================================================
def build_all():
    """{name: (svg, drawio)} for every figure; raises if any figure has a layout problem."""
    out = {}
    for name, fn in FIGS.items():
        f = fn()
        svg, _ = f.finish()
        out[name] = (svg, f.last_drawio)
    return out


def main():
    check = "--check" in sys.argv
    only = [a for a in sys.argv[1:] if not a.startswith("-")]
    failed = 0
    for name, fn in FIGS.items():
        if only and name not in only:
            continue
        try:
            f_obj = fn()
            svg, height = f_obj.finish()
        except Exception as exc:                       # report every broken figure, not just the first
            failed += 1
            print(f"FAIL {name}: {exc}")
            continue
        if not check:
            with open(os.path.join(OUT, name + ".svg"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(svg)
            os.makedirs(SRC, exist_ok=True)
            with open(os.path.join(SRC, name + ".drawio"), "w", encoding="utf-8", newline="\n") as fh:
                fh.write(f_obj.last_drawio)
        print(f"ok   {name} ({height}px)")
    print(f"{len(FIGS) - failed}/{len(FIGS)} figures ok")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
