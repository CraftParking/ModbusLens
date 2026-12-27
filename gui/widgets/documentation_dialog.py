import re

from PySide6.QtCore import QEvent, QRectF, QUrl, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QTextCursor, QTextDocument
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QListWidget, QTextBrowser, QPushButton, QSplitter,
    QLineEdit, QLabel, QWidget, QCheckBox,
)

from app_paths import resource_path

_IMG_SRC_RE = re.compile(r'<img\s[^>]*src="([^"]+)"')
_IMG_WIDTH_RE = re.compile(r'(<img\s[^>]*?)\s+width="(\d+)"')


def _diagram_image(rel_src):
    """Render a docs/assets figure (SVG diagram or PNG screenshot) into a 2x QImage
    for the in-app viewer.

    DOCS html uses the exact same <img src="assets/..."> markup as the
    website (docs/documentation.html is the reference copy of the same manual), so a
    figure is stored once in docs/assets/ and both surfaces show it. From a
    source checkout the file is found next to the repo's docs/ folder; from a PyInstaller
    bundle the build scripts ship docs/assets/diagrams and the screenshots the manual
    uses (the PNGs listed in DOC_SCREENSHOTS) into the bundle (see build_exe.py
    and build_appimage.py -- same resource_path pattern as assets/icon.ico). Returns
    None when the file is missing or invalid, in which case the viewer simply shows the
    img's alt text -- documentation stays readable, just not illustrated.
    """
    path = resource_path("docs", *rel_src.split("/"))
    if not path.is_file():
        return None
    if path.suffix.lower() != ".svg":
        image = QImage(str(path))
        if image.isNull():
            return None
        # The page markup shows screenshots at a logical width of 800 px (width="800").
        # Hand the viewer the full-resolution pixels at the device-pixel ratio that makes
        # that logical size exact, so it is sharp and never wider than the page says.
        image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(max(1.0, image.width() / 800.0))
        return image
    renderer = QSvgRenderer(str(path))
    if not renderer.isValid():
        return None
    size = renderer.defaultSize()
    if size.isEmpty():
        return None
    dpr = 2.0
    image = QImage(int(size.width() * dpr), int(size.height() * dpr),
                   QImage.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(dpr)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    renderer.render(painter, QRectF(0, 0, size.width(), size.height()))
    painter.end()
    return image


DOCS = [
    ("How to Read This Manual", """
<h2>How to Read This Manual</h2>
<p>This manual is written to be read in whichever direction your problem points. You do not
need to read it front to back, and nothing later depends on something earlier that you skipped.
Every chapter ends with <b>Related topics</b> links so you can jump sideways; the app shows the
same chapters under <b>Help &gt; Documentation</b>, and the website serves the identical text at
the ModbusLens documentation page.</p>
<h3>The three parts</h3>
<p><b>Modbus basics</b> (the first block) explains the protocol itself: masters and slaves, RTU
and TCP, Unit IDs, the four data tables, function codes, addressing, byte order, scaling, timing
and wiring. Read these if Modbus concepts - not ModbusLens - are the puzzle. They assume you can
plug in a cable but not that you have ever used a Modbus tool.</p>
<p><b>The app guide</b> (the middle block) walks through ModbusLens one tab and dialog at a time:
connecting, the Address Table, Tags, Profiles, Raw Data, Trend, Server, Script, Scanner and the
diagnostic tools. Most windows have a screenshot of the real application right after their introduction. Read these when you know what you want to do and need the clicks.</p>
<p><b>Tutorials, how-to guides and appendices</b> (the final block) are task-shaped. Tutorials are
end-to-end walkthroughs you can follow against the built-in simulator with no hardware. How-to
guides are short recipes in the form "how do I ...". Appendices are pure reference: function
codes, exception codes, limits, serial settings, a catalog of every message the app can show you,
file formats, and an alphabetical index.</p>
<h3>Conventions</h3>
<p><b>Bold</b> marks things you can click or see on screen. <code>Monospace</code> marks values
you type, wire bytes, and file names. Wire bytes are written as hex pairs (<code>05 03 00 64</code>).
Addresses are 1-based numbers unless a chapter says otherwise; <b>Addressing In Depth</b> covers
the 0-based convention.</p>
<p>Figures are numbered <i>Figure N</i> in document order and tables <i>Table N</i>. Diagrams are
theme-neutral cards: they render identically in the light and dark themes and in print.</p>
<h3>If you are in a hurry</h3>
<p>Read <b>Quick Start: Your First Conversation</b> (ten minutes, no hardware), then
<b>Tutorial 1: First Read with the Built-In Simulator</b>. When something behaves unexpectedly,
open the message catalog in <b>Appendix G</b>, look up what the app just told you, and follow the
link it gives. When the <i>device</i> behaves unexpectedly, start at <b>Common Problems: a
Decision Table</b>.</p>
<h3>Related topics</h3>
<p>Quick Start: Your First Conversation | What is Modbus? | Appendix G: Message Catalog</p>
"""),
    ("What's New in This Version", """
<h2>What's New in This Version</h2>
<p>This chapter summarizes what changed recently, newest first. The same list lives in
<b>Help &gt; About &gt; Changelog</b> inside the app; the website changelog page mirrors it.</p>
<h3>Documentation</h3>
<p>The manual grew from 40 to 68 chapters: a How-to-Read guide, What's New, an installation
chapter, five hands-on tutorials, 58 short how-to guides, and twelve appendices (glossary,
function codes, exception codes, addressing, data formats, serial reference, a catalog of every
app message collected from the source, shortcuts, file formats, limits, resources and an
alphabetical index). Every fact-stating chapter now carries numbered figures and tables; every
tab guide opens with a screenshot of the real window.</p>
<h3>Devices and connections</h3>
<p>Per-device everything: every device keeps its own connection and Unit ID, and devices behind
one gateway share one link. Select several devices in the top bar for Device Settings or
Connect/Disconnect Selected. Optional interface binding lets a multi-homed machine (VPN +
Ethernet + Wi-Fi) choose the NIC it connects through. Fast LAN Mode drops retries and uses a
short timeout so a dropped device is noticed immediately.</p>
<h3>Diagnostics</h3>
<p>Raw Data shows the real TX/RX wire bytes for every transaction, with decoded exceptions,
latency and statistics, plus a Frame Viewer that decodes each frame field by field. Serial
Discovery sweeps baud/parity/stop-bit/Unit-ID combinations to find a serial device's real
settings. The Scanner finds which addresses respond on a connected device.</p>
<h3>Profiles and register maps</h3>
<p>Device Profiles save a device's Address Table range and Tags as a reusable template; the
Profiles tab browses the open .mbmap register-map library and applies maps or local profiles as
Tags in one step. Community browsing and sharing are under development and disabled.</p>
<h3>Scripting, server, decoder</h3>
<p>The Script tab runs repeatable write/wait/read test sequences with IF/REPEAT logic against a
live device or ModbusLens's own Server simulator. The Server tab acts as a Modbus TCP slave -
including gateway mode that relays to one downstream serial device. The Data Decoder pastes raw
hex and shows it as U16 through F64, HEX, binary, ASCII, BCD and bits in all four byte/word
orders, with no connection needed.</p>
<h3>Related topics</h3>
<p>Menus &amp; Toolbars | Files and Folders | Where to Go Next</p>
"""),
            ("What is Modbus?", """
<h2>What is Modbus?</h2>
<p>Modbus is a communication protocol invented in 1979 by Modicon for its programmable logic
controllers (PLCs). In plain terms, it is a set of rules that lets one device ask another device
"what is the value at register 40011?" or "set coil 17 to ON" - and get a straight answer back.
A request names a function (read or write), an address and a quantity; a response returns the
data or an error code. That is the whole idea.</p>

<h3>Why it is everywhere</h3>
<ul>
<li><b>Simple.</b> The core protocol fits on a few pages. Devices with tiny and cheap processors
can implement it, which is why it turned up in energy meters, drives, sensors, gateways, solar
inverters and building controllers of every price class.</li>
<li><b>Vendor-neutral.</b> A meter from one manufacturer and a PLC from another speak it the same
way. If a device's datasheet says "Modbus TCP" or "Modbus RTU", you can talk to it with any
Modbus tool - no vendor software required.</li>
<li><b>Stable.</b> A device bought in 2005 speaks the same Modbus as one built last month. The
specifications are free to download from modbus.org, and they have barely changed in decades.</li>
</ul>

<h3>What Modbus does <i>not</i> do</h3>
<ul>
<li><b>No meaning.</b> Modbus moves raw 16-bit registers and raw bits. Whether register 40011
holds "temperature in tenths of a degree", a signed pressure, or the low word of a 32-bit float
is decided entirely by the device maker's <b>register map</b> - the table in the device's manual
that lists what each address means. The protocol itself has no data types, no units and no
names.</li>
<li><b>No security.</b> Anyone who can reach the port can read and write everything. There is no
password, no login and no encryption in the classic protocol. Treat Modbus like a serial cable:
something you only expose to networks and people you trust.</li>
<li><b>No discovery.</b> Nothing in the protocol tells you which addresses exist or what they
mean. You get that from the device's register map - or you probe and observe, which is exactly
what ModbusLens's <b>Scanner</b>, <b>Raw Data</b> and <b>Address Table</b> tools are for.</li>
</ul>

<h3>Where ModbusLens comes in</h3>
<p>ModbusLens is a Modbus <b>master/client</b> for testing, commissioning and troubleshooting:
it asks, devices answer. It can also play the slave/server side itself (the <b>Server</b> tab) so
you can test other people's software. Read <b>Masters, Slaves, Clients and Servers</b> next for
what those words mean, or jump straight to <b>Getting Started</b> to connect to your first
device.</p>

<p align="center"><img src="assets/diagrams/fig-master-slave-sequence.svg" alt="A master polls a slave: request, reply, then the next request" width="640"></p>
<p align="center"><i>Figure 1 - Sequence diagram: the master sends request 1, slave 1 replies, then request 2 goes to slave 2.</i></p>
"""),

    ("Masters, Slaves, Clients and Servers", """
<h2>Masters, Slaves, Clients and Servers</h2>
<p>Modbus is strictly one-directional at any moment: the <b>master</b> sends a request, and the
<b>slave</b> sends exactly one response. A slave never speaks unless spoken to - it cannot push a
value, announce an alarm or interrupt. On Modbus TCP the same roles are called <b>client</b>
(master) and <b>server</b> (slave). The word pairs are interchangeable and both appear in
manuals; this documentation uses master/slave and client/server to mean the same thing.</p>

<h3>What this means in practice</h3>
<ul>
<li><b>Everything is polling.</b> If a value changes on the device, your screen keeps showing
the old value until you ask again. There is no "push". How often ModbusLens asks is set per
connection - see <b>Connecting to a Device</b>.</li>
<li><b>One conversation at a time per link.</b> A slave answers one request before starting the
next. On a serial line all devices share that single conversation channel; on TCP each
connection is its own. ModbusLens queues requests per connection and never sends a second
request over the same link before the answer (or timeout) comes back.</li>
<li><b>A serial line has one master.</b> Two masters on one RS-485 line will fight over the
slaves. TCP is more forgiving - a server can accept several client connections - but many small
devices still serve one connection at a time.</li>
<li><b>Broadcasts get no answer.</b> On RTU, slave address 0 means "all of you": every slave
executes a broadcast write, and none of them replies. Useful for commands where you don't need
confirmation; useless for reading anything.</li>
<li><b>Timeouts are normal.</b> Because the master drives everything, a dead or slow device shows
up as requests that simply get no answer. How a master reacts to that (retry, give up, mark the
device offline) is its own policy - ModbusLens backs off politely and marks the device, see
<b>Overview</b>.</li>
</ul>

<h3>Where ModbusLens fits</h3>
<p>ModbusLens is normally the master/client: it reads and writes values on PLCs, meters, drives
and gateways. The <b>Server</b> tab flips the roles - ModbusLens then acts as a slave/server, so
you can test SCADA software, historians or a colleague's script against something you fully
control. <b>Script</b> and <b>Trend</b> automate the asking. See <b>Server Mode</b> for the
slave side and <b>Scripting</b> for repeatable test sequences.</p>
"""),

    ("The Three Flavours: RTU, ASCII and TCP", """
<h2>The Three Flavours: RTU, ASCII and TCP</h2>
<p>Modbus is one set of commands carried over three different transports. The commands ("read
holding register 40011", "write coil 17") are identical in all of them; only the packaging on
the wire differs. A device speaks whichever flavour its hardware was built for, and the two ends
must use the same one.</p>

<h3>Modbus RTU - the industrial workhorse</h3>
<p>Compact binary frames over a serial line (RS-232 point-to-point, or RS-485 with many devices
on one two-wire bus). Every frame ends with a 16-bit CRC checksum, so a corrupted frame is
detected and discarded rather than acted on. RTU is efficient - a read of ten registers is about
eight bytes out and twenty-five bytes back - but it is strict about timing: frames must be
separated by about 3.5 character times of silence, and both ends must agree on port, baud rate,
parity and stop bits (see <b>Timing: How Fast Can I Poll?</b> and <b>RS-485 Wiring and Serial
Settings</b>).</p>

<p align="center"><img src="assets/diagrams/fig-rtu-frame.svg" alt="Modbus RTU frame anatomy: address, function, data, CRC" width="640"></p>
<p align="center"><i>Figure 2 - A real Modbus RTU request with slave address, function code, data bytes and CRC.</i></p>
<h3>Modbus ASCII - the museum piece</h3>
<p>The same protocol in a human-readable wrapper: every data byte is sent as two ASCII
hexadecimal characters, frames start with a colon and end with carriage return/line feed, and
integrity is protected by an LRC checksum instead of a CRC. It is roughly twice as slow as RTU
and is rare today; it survives mostly in very old installations. ModbusLens's client connections
speak Modbus TCP and Modbus RTU over serial; ASCII appears only as an option for the serial
framing when the <b>Server</b> tab acts as a serial gateway.</p>

<p align="center"><img src="assets/diagrams/fig-ascii-frame.svg" alt="Modbus ASCII frame: every byte as two readable characters" width="640"></p>
<p align="center"><i>Figure 3 - The same request encoded in Modbus ASCII with start/end markers.</i></p>
<h3>Modbus TCP - the modern one</h3>
<p>The same commands packed into Ethernet frames: a small MBAP header (containing a transaction
number and the Unit ID) replaces the slave address and CRC, and TCP itself takes care of
delivery and integrity. Default port is 502. A single Ethernet segment can carry many separate
conversations at once, and a <b>gateway</b> can translate between TCP on one side and RTU on the
other - the gateway uses the Unit ID inside the TCP frame to decide which serial slave to ask
(see <b>Modbus TCP Specifics</b>).</p>

<p align="center"><img src="assets/diagrams/fig-mbap-frame.svg" alt="Modbus TCP frame anatomy: MBAP header plus PDU, byte by byte" width="640"></p>
<p align="center"><i>Figure 4 - A real Modbus TCP request split into MBAP header and PDU bytes with labels.</i></p>
<h3>Which one do I have?</h3>
<ul>
<li>A device with screw terminals labelled A/B (or D+/D-) and a baud rate in the manual:
<b>RTU</b> over RS-485.</li>
<li>A device with an RJ45 or M12 Ethernet socket and an IP address: <b>TCP</b>.</li>
<li>An old installation where a printout of a conversation shows lots of readable hex
characters between colons: possibly <b>ASCII</b> - rare, and worth confirming with the vendor
before assuming.</li>
</ul>
<p>In ModbusLens you pick the flavour in the connection settings of each device: switch between
<b>Modbus TCP</b> (IP address + port) and <b>Modbus Serial</b> (COM port + baud rate + parity).
See <b>Connecting to a Device</b> for the step-by-step.</p>

<p align="center"><img src="assets/diagrams/fig-rtu-over-tcp.svg" alt="RTU over TCP: raw RTU bytes inside a plain TCP connection" width="640"></p>
<p align="center"><i>Figure 5 - ModbusLens sends raw RTU bytes over TCP to a serial-to-Ethernet gateway.</i></p>

<p align="center"><img src="assets/diagrams/fig-tcp-vs-rtu.svg" alt="The same request as Modbus TCP and as Modbus RTU, side by side" width="640"></p>
<p align="center"><i>Figure 6 - Side-by-side comparison of one request encoded as TCP and RTU.</i></p>
"""),

    ("Unit IDs (Slave Addresses)", """
<h2>Unit IDs (Slave Addresses)</h2>
<p>Every request carries a <b>Unit ID</b> - also called slave address, slave ID or station
address - which names the device the request is for. It is a number from 1 to 247; on a serial
line every device listens to every frame and answers only to its own number. On Modbus TCP the
Unit ID rides inside the frame's MBAP header (see <b>Modbus TCP Specifics</b>).</p>

<h3>Valid numbers</h3>
<table cellspacing="6">
<tr><td><b>0</b></td><td>Broadcast on RTU: everyone executes, nobody replies. Never useful for reading.</td></tr>
<tr><td><b>1 - 247</b></td><td>Normal slave addresses. 1 is the most common factory default.</td></tr>
<tr><td><b>248 - 255</b></td><td>Reserved by the specification; avoid them. Some devices use 255 (0xFF) as a "don't care" value on TCP.</td></tr>
</table>
<p align="center"><i>Table 1 - Special Unit ID values.</i></p>

<h3>Unit IDs on TCP: routing, not addressing</h3>
<p>On Modbus TCP the IP address already selects the device, so the Unit ID often looks
pointless - but it still travels in every frame, and what it does depends on what is behind the
IP address:</p>
<ul>
<li><b>Device with its own Ethernet port:</b> it usually answers whatever Unit ID you send
(1 and 255 are the common habits), or ignores it entirely. If it doesn't respond, try Unit ID 1
before anything else.</li>
<li><b>Gateway to a serial bus:</b> the Unit ID is <i>everything</i>. The gateway forwards the
request to the serial slave with that address. Talking to a meter behind a gateway means using
the meter's serial address as the Unit ID.</li>
<li><b>Embedded multi-device server:</b> some devices with several logical instruments inside
use different Unit IDs to select between them.</li>
</ul>

<p align="center"><img src="assets/diagrams/fig-unit-id-gateways.svg" alt="Unit ID: the routing number behind a gateway" width="640"></p>
<p align="center"><i>Figure 7 - A request carrying Unit ID 3 and the gateway routing it to slave 3.</i></p>
<h3>Common mistakes</h3>
<ul>
<li><b>Wrong Unit ID on RTU:</b> the device hears the request but stays silent - it looks
exactly like a wiring problem or a dead device. If a device is connected but never answers,
check the Unit ID first (ModbusLens's <b>Find Unit IDs...</b> scans for the ones that
respond).</li>
<li><b>Duplicate addresses on one line:</b> two slaves answering as Unit ID 3 corrupt each
other's replies with colliding bytes. Devices answer one at a time only when their addresses
differ.</li>
<li><b>Assuming the sticker:</b> devices are returned, reconfigured and given defaults that
differ from the label. When in doubt, scan.</li>
</ul>
<p>In ModbusLens the Unit ID is part of each device's connection settings, next to the IP
address or serial parameters - see <b>Connecting to a Device</b>.</p>
"""),

    ("The Four Data Tables", """
<h2>The Four Data Tables</h2>
<p>A Modbus device exposes exactly four kinds of data. Every read and every write targets one of
them. Each entry in a table is just a number: the protocol carries raw bits and raw 16-bit
registers, and it is the device's register map that says "register 40011 is the outside
temperature, in tenths of a degree".</p>

<table cellspacing="6">
<tr><td><b>Table</b></td><td><b>Contains</b></td><td><b>Access</b></td><td><b>Typical use</b></td></tr>
<tr><td>Coils</td><td>single bits</td><td>read and write</td><td>commands and switchable state: start/stop, open/close, enable/disable, reset</td></tr>
<tr><td>Discrete Inputs</td><td>single bits</td><td>read only</td><td>on/off signals from the process: door closed, fault present, running, limit reached</td></tr>
<tr><td>Holding Registers</td><td>16-bit words</td><td>read and write</td><td>setpoints, configuration, measurements you are allowed to change, and most calculated values</td></tr>
<tr><td>Input Registers</td><td>16-bit words</td><td>read only</td><td>measurements and counters produced by the device: temperatures, flows, energy totals</td></tr>
</table>
<p align="center"><i>Table 2 - The four Modbus data tables.</i></p>

<p align="center"><img src="assets/diagrams/fig-four-tables.svg" alt="The four Modbus data tables and their function codes" width="640"></p>
<p align="center"><i>Figure 8 - Coils, discrete inputs, holding registers and input registers with sizes and function codes.</i></p>
<h3>The two rules that follow from this</h3>
<ul>
<li><b>Read-only is not a suggestion.</b> Discrete Inputs and Input Registers cannot be written
- the device simply refuses (exception 01 or 02). Writable values live in Coils and Holding
Registers. If you find yourself fighting a write that never sticks, check whether you are
pointed at the read-only table.</li>
<li><b>Bits and registers are different universes.</b> Coil 0 and Holding Register 0 are two
completely unrelated values that happen to share a number. Datasheets make this easy to miss.</li>
</ul>

<h3>Why datasheets say things like "40101"</h3>
<p>Vendor manuals label the tables with leading digits that encode the table type - a convention
inherited from the original PLC memory layout, not part of the protocol:</p>
<table cellspacing="6">
<tr><td><b>Label style</b></td><td><b>Means</b></td><td><b>Example</b></td></tr>
<tr><td>0xxxx</td><td>Coils</td><td>00107 = coil 107 (or coil 106 - see below)</td></tr>
<tr><td>1xxxx</td><td>Discrete Inputs</td><td>10033 = discrete input 33</td></tr>
<tr><td>3xxxx</td><td>Input Registers</td><td>30011 = input register 11</td></tr>
<tr><td>4xxxx</td><td>Holding Registers</td><td>40101 = holding register 101</td></tr>
</table>
<p align="center"><i>Table 3 - Datasheet label styles decoded.</i></p>
<p>Whether "40101" means the 101st register or the 100th is the oldest trap in Modbus: some
vendors mean "register number 101" and others mean "protocol offset 100". See
<b>Addressing Basics</b> for the whole story, and <b>Addressing In Depth</b> for the full
conversion tables.</p>

<h3>How many are there?</h3>
<p>The protocol allows 65536 entries in each table (offsets 0-65535), but any given device
implements only a slice of that - often a few dozen registers. Asking for an address the device
does not have returns exception 02, "illegal data address". A single read can span at most 2000
bits or 125 registers, which is also the maximum ModbusLens will request in one go.</p>

<table>
<tr><th>Limit</th><th>Value</th></tr>
<tr><td>Address range of each table</td><td>0 - 65535 (65536 entries)</td></tr>
<tr><td>Max bits per read (FC 01/02)</td><td>2000</td></tr>
<tr><td>Max registers per read (FC 03/04)</td><td>125</td></tr>
<tr><td>Max coils per write (FC 15)</td><td>1968</td></tr>
<tr><td>Max registers per write (FC 16)</td><td>123</td></tr>
<tr><td>Asking for an address the device lacks</td><td>Exception 02, "illegal data address"</td></tr>
</table>
<p align="center"><i>Table 4 - Modbus size limits.</i></p>
<p align="center"><img src="assets/diagrams/fig-bits-of-register.svg" alt="One 16-bit register shown as bits, unsigned and signed" width="640"></p>
<p align="center"><i>Figure 9 - Register bits with weights, unsigned and signed interpretation.</i></p>
"""),

    ("Function Codes and Exception Responses", """
<h2>Function Codes and Exception Responses</h2>
<p>Every Modbus request starts with a <b>function code</b> - a one-byte number saying what to
do: which table, read or write, one value or many. The response either returns the data with the
same function code, or turns the code into an <b>exception</b>: function code + 128 (0x80), plus
one byte naming the problem. Learning to read those two numbers turns "the device won't talk to
me" into a precise sentence like "you asked for an address this device doesn't have".</p>

<p align="center"><img src="assets/diagrams/fig-flow-which-function.svg" alt="Which function code do I need?" width="640"></p>
<p align="center"><i>Figure 10 - Decision flow: writable or read-only, single bit or register, leading to the right function code.</i></p>
<h3>The function codes you will actually meet</h3>
<table cellspacing="6">
<tr><td><b>Code</b></td><td><b>Name</b></td><td><b>What it does</b></td></tr>
<tr><td>01 (0x01)</td><td>Read Coils</td><td>Read up to 2000 coil states.</td></tr>
<tr><td>02 (0x02)</td><td>Read Discrete Inputs</td><td>Read up to 2000 read-only bit states.</td></tr>
<tr><td>03 (0x03)</td><td>Read Holding Registers</td><td>Read up to 125 16-bit registers. The most used function in Modbus.</td></tr>
<tr><td>04 (0x04)</td><td>Read Input Registers</td><td>Read up to 125 read-only registers.</td></tr>
<tr><td>05 (0x05)</td><td>Write Single Coil</td><td>Set one coil ON (0xFF00) or OFF (0x0000).</td></tr>
<tr><td>06 (0x06)</td><td>Write Single Register</td><td>Set one 16-bit register to a value.</td></tr>
<tr><td>08 (0x08)</td><td>Diagnostics</td><td>Sub-code driven tests: loopback, restart communications, read/clear diagnostic counters. Serial-line territory; many TCP devices don't implement it.</td></tr>
<tr><td>15 (0x0F)</td><td>Write Multiple Coils</td><td>Set up to 1968 coils in one request.</td></tr>
<tr><td>16 (0x10)</td><td>Write Multiple Registers</td><td>Set up to 123 registers in one request.</td></tr>
<tr><td>17 (0x11)</td><td>Report Slave ID</td><td>Vendor-defined identification blob (often run/count/ID bytes).</td></tr>
<tr><td>22 (0x16)</td><td>Mask Write Register</td><td>Set/clear individual bits inside one register using AND/OR masks.</td></tr>
<tr><td>23 (0x17)</td><td>Read/Write Multiple Registers</td><td>One write followed by one read in a single atomic request.</td></tr>
<tr><td>43 (0x2B)</td><td>Encapsulated Interface Transport</td><td>Mainly MEI type 14: <i>Read Device Identification</i> - vendor name, product name, version, serial number. Great first probe of an unknown device.</td></tr>
</table>
<p align="center"><i>Table 5 - Function codes you will actually meet.</i></p>
<p>ModbusLens's everyday tabs use 01-06, 15 and 16; its <b>Diagnostic Functions</b> tool exposes
the rarer ones (07, 08, 11, 12, 17, 20, 21, 22, 24 and 43) for interoperability testing - see
<b>Diagnostic Functions</b>.</p>

<p align="center"><img src="assets/diagrams/fig-fc-read-holding.svg" alt="FC 03 Read Holding Registers: request and reply layout" width="640"></p>
<p align="center"><i>Figure 11 - FC 03 request for two registers and the byte-level reply.</i></p>
<p align="center"><img src="assets/diagrams/fig-fc-write-single.svg" alt="FC 06 Write Single Register: the reply echoes the request" width="640"></p>
<p align="center"><i>Figure 12 - FC 06 request writing 4000 to register 100 and the identical reply.</i></p>
<p align="center"><img src="assets/diagrams/fig-fc-write-multiple.svg" alt="FC 16 (0x10) Write Multiple Registers" width="640"></p>
<p align="center"><i>Figure 13 - FC 16 request writing two registers and its short confirmation reply.</i></p>
<p align="center"><img src="assets/diagrams/fig-fc-bits.svg" alt="Bit functions: FC 01/02 read coils and inputs, FC 05 writes a coil" width="640"></p>
<p align="center"><i>Figure 14 - FC 01 request for 8 coils and the packed single-byte reply.</i></p>
<h3>Exception codes: what the device is trying to tell you</h3>
<table cellspacing="6">
<tr><td><b>Code</b></td><td><b>Spec name</b></td><td><b>In plain language</b></td></tr>
<tr><td>01</td><td>ILLEGAL FUNCTION</td><td>"I don't do that function." Usually a device that skips functions it has no use for - or a TCP/RTU mix-up.</td></tr>
<tr><td>02</td><td>ILLEGAL DATA ADDRESS</td><td>"That address doesn't exist here." The single most useful exception: your offset or count runs past the device's real map.</td></tr>
<tr><td>03</td><td>ILLEGAL DATA VALUE</td><td>"I understand the request but not the values." Bad count (0 or over the limit), a coil value that isn't 0x0000/0xFF00, or a write value the device rejects.</td></tr>
<tr><td>04</td><td>SERVER DEVICE FAILURE</td><td>"I tried and failed internally." The device's firmware hit an error executing a legal request. Retry a few times; if it persists, that's a device problem.</td></tr>
<tr><td>05</td><td>ACKNOWLEDGE</td><td>"Accepted, still working - ask me later." Long operations (some writes to slow EEPROM) answer this instead of blocking.</td></tr>
<tr><td>06</td><td>SERVER DEVICE BUSY</td><td>"Come back later." The device is occupied; slow your polling down.</td></tr>
<tr><td>08</td><td>MEMORY PARITY ERROR</td><td>"My own memory is suspect." Rare; treat the device as unreliable.</td></tr>
<tr><td>10 (0x0A)</td><td>GATEWAY PATH UNAVAILABLE</td><td>"I'm a gateway and I can't reach the network behind me."</td></tr>
<tr><td>11 (0x0B)</td><td>GATEWAY TARGET DEVICE FAILED TO RESPOND</td><td>"I'm a gateway and the serial slave behind me didn't answer." The classic symptom of a wrong Unit ID behind a gateway.</td></tr>
</table>
<p align="center"><i>Table 6 - Modbus exception codes.</i></p>
<p>Codes 07, 09 and 12 (0x0C) appear only in vendor extensions or older spec revisions - if you
see one, the device's manual is the authority. In ModbusLens every exception is logged in the
<b>Raw Data</b> tab with its code, and tools that hit one report it inline (see
<b>Troubleshooting</b> for the decision table that maps exceptions to causes).</p>

<p align="center"><img src="assets/diagrams/fig-exception-reply.svg" alt="The exception reply: function + 0x80, then a reason code" width="640"></p>
<p align="center"><i>Figure 15 - Exception reply structure with the most common exception codes.</i></p>
<h3>Limits: whose rule is it?</h3>
<p>The specification caps request sizes: a read carries at most 2000 bits or 125 registers, a
multiple-write at most 1968 coils or 123 registers. These are <i>protocol</i> limits. A device
may support far less - 16 or 32 registers per read is common on small devices - and it answers
exception 02 or 03 when you overreach. ModbusLens enforces the spec numbers (reads 2000
bits / 125 registers, block writes 1968 coils / 123 registers) and lets you dial down from
there; see <b>Address Table</b> and <b>Tags Monitoring</b>.</p>
"""),

    ("Addressing Basics", """
<h2>Addressing Basics</h2>
<p>Addressing is where most Modbus confusion lives, so here is the short version. The full
conversion tables, the vendor dialects and a worked example are in <b>Addressing In Depth</b>.</p>

<h3>One address, two numbers</h3>
<p>The protocol on the wire counts from <b>zero</b>: the first entry in each table is offset 0,
and a request says "starting at offset N, give me M values". But the human-facing convention
counts from <b>one</b>: register "number 1" is the first register. To make it worse, datasheets
mix both styles, sometimes within one table. So the same physical register may be called:</p>
<ul>
<li><b>offset 10</b> - what the wire carries (0-based);</li>
<li><b>register 40111</b> - datasheet label, holding-register block (4) + 1-based number 111;</li>
<li><b>register 40110</b> - the same datasheet label written in a different vendor's dialect.</li>
</ul>
<p>All three can name the same register. This is why "the device returns the wrong value" is
so often "both ends counted from a different corner".</p>

<h3>How ModbusLens handles it</h3>
<p>The <b>Address Table</b> defaults to 1-based addressing: the address you type (1-65536) is
converted to the wire offset by subtracting one, so "address 1" reads the first value in the
table - matching the "register number" style of most datasheets. Tick <b>0-Based Addressing</b>
if your datasheet speaks in raw protocol offsets (0-65535) instead. The choice affects the
Address Table session you are working in, and ModbusLens logs which mode is active. Whichever
mode you are in, the <b>Raw (Hex)</b> column and the <b>Raw Data</b> tab always show the
untouched bytes, so a disagreement between you and the device is visible immediately.</p>

<h3>The practical method</h3>
<ol>
<li>Find the value in the datasheet and note its label <i>and</i> its block (4xxxx holding
register, 3xxxx input register, etc.).</li>
<li>Start with the obvious reading. If the value is plausible - temperature near room
temperature, not 5,7-digits of garbage - you likely have it.</li>
<li>If the value is shifted by one (e.g. you see your neighbour's value), flip the
0/1-based assumption and re-read.</li>
<li>Sanity-check with a second related address (the datasheet usually groups them) before you
trust the mapping or write anything.</li>
</ol>

<p align="center"><img src="assets/diagrams/fig-flow-what-to-type.svg" alt="What address do I type? (the 40001-style decoders)" width="640"></p>
<p align="center"><i>Figure 16 - Flow: strip the table prefix from a 40001-style datasheet address, try it, and adjust if needed.</i></p>
<h3>Reading a value is safe; writing needs certainty</h3>
<p>An off-by-one on a read costs you nothing. The same mistake on a write changes a neighbouring
value - possibly a setpoint on real equipment. See <b>Writing Safely</b> before your first
write, and <b>Data Types and Byte Order</b> for why even a correctly-addressed 16-bit read can
still look like garbage.</p>
"""),

    ("Data Types and Byte Order", """
<h2>Data Types and Byte Order</h2>
<p>Modbus's native data type is exactly one thing: the <b>16-bit register</b>, plus the single
bit. Everything else - temperatures, 32-bit counters, floating-point values, text - is built by
the device maker out of consecutive registers, and the protocol never tells you how. Reading a
correct address and still seeing nonsense almost always means the <i>type</i> or the <i>byte
order</i> is wrong, not the connection.</p>

<h3>One register, two readings</h3>
<p>A register is 16 bits. As an <b>unsigned</b> integer it runs 0-65535; as a <b>signed</b>
integer the same bits run -32768 to 32767. 0xFFFF is either 65535 or -1. If a value that should
go slightly negative shows up as something near 65535 (or vice versa), the device meant it
signed and your viewer read it unsigned.</p>

<p align="center"><img src="assets/diagrams/fig-32-64-bit-regs.svg" alt="Wide values span several registers: 32-bit uses 2, 64-bit uses 4" width="640"></p>
<p align="center"><i>Figure 17 - A 32-bit float stored across two registers and a 64-bit double across four.</i></p>
<h3>Two registers, four orders</h3>
<p>A 32-bit value spans two registers. The protocol sends register N, then N+1 - but which
<i>half</i> of the value goes in which register, and how the two bytes inside each register are
laid out, is a vendor choice. With bytes named A (most significant) through D (least
significant), the value 0x12345678 (= 305,419,896) can appear as:</p>

<table cellspacing="6">
<tr><td><b>Name</b></td><td><b>Register N</b></td><td><b>Register N+1</b></td><td><b>Character</b></td></tr>
<tr><td>ABCD (big-endian)</td><td>0x1234</td><td>0x5678</td><td>The "normal" order, most common</td></tr>
<tr><td>CDAB (word swap)</td><td>0x5678</td><td>0x1234</td><td>Very common on some device families</td></tr>
<tr><td>BADC (byte swap per word)</td><td>0x3412</td><td>0x7856</td><td>Uncommon, but real</td></tr>
<tr><td>DCBA (little-endian)</td><td>0x7856</td><td>0x3412</td><td>Rare</td></tr>
</table>
<p align="center"><i>Table 7 - The same two registers under every interpretation.</i></p>

<p>The same four layouts apply to IEEE-754 floats. The float 1.0 is 0x3F800000, so it reads as
registers <b>0x3F80, 0x0000</b> in ABCD and <b>0x0000, 0x3F80</b> in CDAB - a value of 1.0 that
shows up as "0.0 and a big number" is a word-swap symptom, not a broken device.</p>

<p align="center"><img src="assets/diagrams/fig-byte-order-abcd.svg" alt="The same float 10.0 in the four byte/word orders (0x41200000)" width="640"></p>
<p align="center"><i>Figure 18 - ABCD, CDAB, BADC and DCBA byte orders of the same value.</i></p>
<h3>Larger and stranger types</h3>
<ul>
<li><b>64-bit integers and double floats</b> span four registers, with the same four word
orders plus more permutations.</li>
<li><b>Text</b> is usually two characters per register. Which character comes first inside the
register is again a vendor choice, which is why text sometimes arrives with each
pair of characters swapped.</li>
<li><b>Booleans inside registers</b> are common: bit 0 might mean "running", bit 3 "fault". You
need the register map's bit list, and a hex view.</li>
</ul>

<p align="center"><img src="assets/diagrams/fig-string-in-registers.svg" alt="Text in registers: characters packed two per register" width="640"></p>
<p align="center"><i>Figure 19 - The string PUMP 1 packed two characters per register.</i></p>
<h3>Tools for sorting it out</h3>
<p>ModbusLens shows the raw bytes behind every value in the Address Table's <b>Raw (Hex)</b>
column and, in full transaction detail, in the <b>Raw Data</b> tab. The <b>Data Decoder</b> tab
re-interprets a block of registers as different types, byte orders and bit layouts side by side,
so you can find the interpretation that makes physical sense - then use the Address Table or
Tags with that reading. For values over time, <b>Trend</b> graphs whatever decoding you settled
on. See also <b>Scaling and Engineering Units</b> for the "right value, wrong decimal point"
problem.</p>
"""),

    ("Scaling and Engineering Units", """
<h2>Scaling and Engineering Units</h2>
<p>A Modbus register carries a whole number from 0 to 65535 - no decimal points, no units. When
a device wants to report 23.65 degrees, it sends the integer 2365 and the register map says
"scale factor 0.01, unit degrees Celsius". Reading the right address with the right byte order
and still getting "2365" usually means you are looking at an <b>unscaled raw value</b>, which is
exactly what the protocol gives you.</p>

<h3>The common scaling patterns</h3>
<ul>
<li><b>Fixed decimals:</b> divide by 10, 100 or 1000. "2365 with 2 decimals" = 23.65. The
datasheet calls this "resolution 0.01" or "2 implied decimal places".</li>
<li><b>Offset plus scale:</b> value = raw x factor + offset. Common for temperatures that can go negative on an unsigned register, e.g. -40 degrees stored as 0 at some reference. ModbusLens has no separate offset box: use <b>Linear (Min/Max)</b> scaling and give two raw values with the values they should show (for example raw 0 = -40 and raw 1000 = 60).</li>
<li><b>Span mapping:</b> 0-10000 means 0-100%, or 4-20 mA mapped to 0-16000. Check whether the
zero point is a real zero or the bottom of a 4 mA span - off-by-four-milliamp errors live
here.</li>
<li><b>Bitfields:</b> one register holds several true/false flags at fixed bit positions, listed
separately in the register map.</li>
</ul>

<p align="center"><img src="assets/diagrams/fig-scaling-example.svg" alt="Scaling: raw register value times a factor = engineering units" width="640"></p>
<p align="center"><i>Figure 20 - Raw value 2305 scaled by 0.1 becomes 230.5 V.</i></p>
<table>
<tr><th>Pattern</th><th>Example</th><th>Where the error hides</th></tr>
<tr><td>Fixed decimals</td><td>raw 2365, resolution 0.01 = 23.65</td><td>decimal point in the wrong place</td></tr>
<tr><td>Offset plus scale</td><td>value = raw x factor + offset</td><td>forgetting the offset (negative temperatures)</td></tr>
<tr><td>Span mapping</td><td>0-10000 = 0-100%; 4-20 mA = 0-16000</td><td>the 4 mA span read as a true zero</td></tr>
<tr><td>Bitfield</td><td>one register, several true/false flags</td><td>reading the whole register as a number</td></tr>
</table>
<p align="center"><i>Table 8 - The four common scaling patterns.</i></p>
<h3>How to find the scale when the manual is vague</h3>
<ol>
<li>Find a physical value you can verify - a temperature you can also feel or measure with
another instrument, a speed shown on the device's own display.</li>
<li>Read the raw value at the same moment (Address Table, one row, or Tags).</li>
<li>The ratio raw/known gives the factor (2365 raw at 23.65 real = x0.01). One clean sample
settles decimals; two samples settle signs and offsets.</li>
<li>Watch the value change once: if the device's display moves 1.0 while raw moves 100, the
factor is 0.01 - one moving pair is more trustworthy than a datasheet table.</li>
</ol>

<h3>What ModbusLens shows</h3>
<p>ModbusLens deliberately shows you the raw values the device sent - in the Address Table, in
Tags, and over time in Trend - because applying a wrong scale silently is worse than seeing the
integer. Use the <b>Data Decoder</b> to explore interpretations, and keep the scale factor in
the tag name or notes ("Temperature /100, degC") so the next person doesn't rediscover it. Tags
watch raw values over time; a value stepping by 100 is the same physical degree as one stepping
by 1.</p>

<p>Related: <b>Data Types and Byte Order</b> for getting the number itself right first, and the
device's register map, which remains the only authoritative source for units and factors.</p>
"""),

    ("Timing: How Fast Can I Poll?", """
<h2>Timing: How Fast Can I Poll?</h2>
<p>Modbus has no push and no events: fresh values cost one request each. How fast you can poll
is a matter of bytes on the wire and how quickly the device answers - and on a shared serial
line, of everyone's requests added together.</p>

<h3>The arithmetic, with real numbers</h3>
<p>Serial links send 10 bits per byte (start bit, 8 data, stop), so at <b>9600 baud</b> one byte
takes about <b>1.04 ms</b>. A read of 10 holding registers is 8 bytes out and 25 bytes back - 33
bytes, roughly 34 ms on the wire. Add the device's own turnaround time (typically 5-50 ms for a
small device) and one poll cycle lands at 40-80 ms: <b>roughly 10-20 polls per second</b> against
one device on a 9600-baud line. At 115200 baud the same exchange shrinks to ~3 ms on the wire,
and the device's turnaround time becomes the bottleneck.</p>

<p>Modbus RTU also requires ~3.5 character times of silence between frames - about 3.6 ms at
9600 baud. (Above 19200 baud the specification fixes this at 1.75 ms rather than scaling it.)
The silence is what marks frame boundaries, which is why a chatty master can starve a line
rather than merely slow it.</p>

<p>Modbus TCP moves the same 33 bytes in well under a millisecond on a LAN, so the device's
processor becomes the limit - anything from under a millisecond to tens of milliseconds per
request. Behind a TCP-to-serial gateway, the serial side's arithmetic applies again, and the
gateway handles one serial transaction at a time no matter how many clients are knocking.</p>

<table>
<tr><th>Step</th><th>9600 baud</th><th>115200 baud</th></tr>
<tr><td>One byte on the wire (10 bits)</td><td>1.04 ms</td><td>0.09 ms</td></tr>
<tr><td>10-register read, 33 bytes</td><td>~34 ms</td><td>~3 ms</td></tr>
<tr><td>Device turnaround (typical small device)</td><td>5-50 ms</td><td>5-50 ms</td></tr>
<tr><td>RTU silence between frames (3.5 chars)</td><td>~3.6 ms</td><td>1.75 ms (fixed above 19200)</td></tr>
<tr><td>One poll cycle, all in</td><td>~40-80 ms</td><td>~10-55 ms</td></tr>
</table>
<p align="center"><i>Table 9 - One poll cycle, step by step.</i></p>
<p align="center"><img src="assets/diagrams/fig-polling-timeline.svg" alt="Polling timeline: each cycle must finish before the next starts" width="640"></p>
<p align="center"><i>Figure 21 - Fast and slow devices on a timeline showing overlap when the interval is too short.</i></p>
<h3>Practical polling advice</h3>
<ul>
<li><b>Poll at the slowest rate you can accept.</b> A pressure that matters every 5 seconds
gains nothing from 10 requests per second - and every request you don't send is free capacity
for the rest of the line.</li>
<li><b>Batch related values into one wide read.</b> One read of 20 registers costs one
turnaround; twenty one-register reads cost twenty. If your device's map puts related values
together, read them together.</li>
<li><b>Split fast values from slow ones.</b> Give the fast-changing values a short interval and
everything else a long one - on separate tag groups or separate intervals rather than one
compromise rate.</li>
<li><b>Expect failures to cost time.</b> A request to a dead device waits for its timeout. Ten
tags on a dead device at a 1 s timeout can eat several seconds per cycle if they retry blindly -
which is why ModbusLens backs a device off (see below) instead of hammering it.</li>
</ul>

<h3>How ModbusLens schedules polls</h3>
<p>Each connection gets its own <b>poll interval</b> and <b>minimum gap</b> in its connection
settings (Auto picks a sensible default), and requests to different devices on different links
run independently - a slow device on one link never delays a fast device on another. Requests
destined for the same serial line still take turns, as the protocol demands. When a device
stops answering, ModbusLens marks it <b>backing off</b> after a few failed cycles and widens the
retry spacing (starting at 10 s, up to 60 s) so a dead device costs the healthy ones almost
nothing; it resumes automatically when the device answers. The current round-trip time of the
monitoring cycle is shown in the <b>Overview</b> tab. See <b>Connecting to a Device</b> for the
interval settings and <b>Overview</b> for the status displays.</p>
"""),

    ("RS-485 Wiring and Serial Settings", """
<h2>RS-485 Wiring and Serial Settings</h2>
<p>Most serial Modbus devices sit on an <b>RS-485</b> bus: a two-wire differential line that can
carry dozens of devices over distances up to about 1200 m at modest baud rates. Getting the
wiring and the settings right is what separates "the device answers instantly" from "the device
answers sometimes".</p>

<h3>The wires</h3>
<ul>
<li><b>A and B</b> (also labelled D0/D1, Data+/Data-, or SIA/SIB - and annoyingly, some vendors
swap the names): the differential pair. Every device's A goes to the same wire, every B to the
other. If a whole line stays silent, try swapping A and B once - it is the classic fix.</li>
<li><b>Common / signal ground:</b> many installations also connect a ground reference between
devices. It carries almost no current; it exists to keep the two wires inside their common-mode
voltage range. Don't use it as a power ground.</li>
<li><b>Daisy chain, not star:</b> the bus runs from device to device to device. Long stubs
(branches) to individual devices cause reflections - an occasional-garbage symptom.</li>
<li><b>Termination:</b> a 120 ohm resistor across A/B at each <i>physical end</i> of the line
(and nowhere else) for longer lines or high baud rates. Missing or excessive termination shows
up as corrupted frames at speed that vanish at low baud rates.</li>
<li><b>Biasing:</b> weak pull-up/pull-down resistors that hold the idle line at a defined state.
Usually built into one device or the master adapter. Without bias, some adapters hear noise as
phantom start bits.</li>
</ul>

<p align="center"><img src="assets/diagrams/fig-usb-adapter.svg" alt="A typical USB-to-RS-485 adapter: what the LEDs mean" width="640"></p>
<p align="center"><i>Figure 22 - USB adapter with TX, RX and power LEDs on the serial side.</i></p>
<p align="center"><img src="assets/diagrams/fig-rs485-daisychain.svg" alt="RS-485 daisy chain: one pair, devices tapped in along the line" width="640"></p>
<p align="center"><i>Figure 23 - Correct RS-485 wiring with 120 ohm termination at both ends.</i></p>
<p align="center"><img src="assets/diagrams/fig-rs485-wrong-star.svg" alt="Wrong: star or tree wiring creates reflections and ghosts" width="640"></p>
<p align="center"><i>Figure 24 - Incorrect star-wired RS-485 topology with stubs.</i></p>
<h3>The settings - every one must match</h3>
<p>Serial framing only works when both ends agree on all four parameters. ModbusLens's serial
connection settings offer exactly these:</p>
<table cellspacing="6">
<tr><td><b>Setting</b></td><td><b>Usual value</b></td><td><b>Note</b></td></tr>
<tr><td>Baud rate</td><td>9600 or 19200</td><td>Older meters often 1200-4800; modern devices up to 115200. All devices on one line share one rate.</td></tr>
<tr><td>Data bits</td><td>8</td><td>7 survives from the ASCII era; RTU needs 8.</td></tr>
<tr><td>Parity</td><td>Even</td><td>The Modbus spec's default is Even. None and Odd exist - all devices on the line must match.</td></tr>
<tr><td>Stop bits</td><td>1 (2 when parity is None)</td><td>The spec's convention: with no parity, use 2 stop bits. Many devices accept either.</td></tr>
</table>
<p align="center"><i>Table 10 - Serial settings every device on the line must share.</i></p>

<p align="center"><img src="assets/diagrams/fig-ab-naming.svg" alt="A and B are not standardized - vendors disagree" width="640"></p>
<p align="center"><i>Figure 25 - Different vendors label the RS-485 A and B lines oppositely.</i></p>
<h3>Diagnosing a serial line</h3>
<ul>
<li><b>No reply at all, every time:</b> wrong COM port, wrong baud, swapped A/B, or the device's
Unit ID isn't what you think (see <b>Unit IDs</b> - ModbusLens's <b>Find Unit IDs...</b> can
confirm).</li>
<li><b>Replies but with CRC errors / garbled bytes:</b> mismatched parity or stop bits, bad
termination, or noise - drop the baud rate as a test.</li>
<li><b>Works alone, fails with others on the line:</b> termination/biasing, a star-tapped stub,
or two devices sharing a Unit ID.</li>
<li><b>Works for a while, then stops:</b> two masters, or a device that stops responding when
its buffer overflows - slow the poll rate (see <b>Timing: How Fast Can I Poll?</b>).</li>
</ul>
<p>RS-232 point-to-point devices skip the bus wiring but use exactly the same settings table.
See <b>Connecting to a Device</b> for the ModbusLens side and <b>Serial Discovery</b> for
scanning a line automatically.</p>
"""),

    ("Modbus TCP Specifics", """
<h2>Modbus TCP Specifics</h2>
<p>Modbus TCP carries the same commands as RTU, wrapped in TCP/IP on Ethernet (default port
<b>502</b>). The serial address byte and CRC are replaced by an <b>MBAP header</b>, and TCP itself takes care of delivery and error checking (the frame carries no CRC) - but new behaviours appear that serial never had.</p>

<h3>The MBAP header</h3>
<p>Every TCP frame starts with seven bytes: a <b>transaction identifier</b> you choose, a
protocol identifier (always 0), a length, and the <b>Unit ID</b>. The transaction identifier is
how the client matches a response to its request - on TCP a client may even have several
requests in flight. When you read raw frames in ModbusLens's <b>Raw Data</b> tab, the first
bytes of a TCP exchange are this header, not the slave address.</p>

<h3>Connections, not bus silence</h3>
<ul>
<li><b>A TCP session is a connection.</b> The client connects to port 502 and keeps the socket
open. ModbusLens keeps one connection per device and re-establishes it if the link drops.</li>
<li><b>Servers limit connections.</b> Small embedded devices often accept only one or a few
simultaneous clients. If your device answers ModbusLens but another tool can't connect (or vice
versa), you have met the connection limit - not a fault.</li>
<li><b>No broadcast.</b> TCP has no equivalent of RTU's address-0 broadcast; every request names
one server and gets one reply.</li>
<li><b>No CRC.</b> There is no checksum in a Modbus TCP frame - TCP's own checksums cover it. A
"crc error" report on a TCP link means the tool is misreading framing, not a bad wire.</li>
</ul>

<table>
<tr><th>Fact</th><th>Value</th></tr>
<tr><td>Default Modbus TCP port</td><td>502 (ModbusLens pre-fills it; change to match the device)</td></tr>
<tr><td>Gateway ports</td><td>Whatever the gateway manual says - 502 and 8899 are common</td></tr>
<tr><td>Broadcast</td><td>None. Every request names exactly one server and gets one reply</td></tr>
<tr><td>CRC</td><td>None. TCP's own checksums cover delivery</td></tr>
<tr><td>Connection limit</td><td>Set by the device; small embedded servers accept only one or a few clients</td></tr>
<tr><td>Gateway serial side</td><td>One RTU transaction at a time, no matter how many TCP clients</td></tr>
</table>
<p align="center"><i>Table 11 - Modbus TCP ports and connection facts.</i></p>
<h3>Gateways: TCP in front, RTU behind</h3>
<p>A <b>gateway</b> accepts TCP connections and translates them to serial requests. The Unit ID
in each MBAP header selects the serial slave - so reading a meter behind a gateway means
connecting TCP to the gateway's IP and using the meter's serial address as Unit ID. Gateways are
also where the exception codes 10 (0x0A) and 11 (0x0B) come from: the gateway couldn't reach its
serial side, or the serial slave didn't answer (see <b>Function Codes and Exception
Responses</b>). A gateway serializes everything: ten TCP clients still share one serial line's
speed, and one impatient client's timeouts can clog the queue for everyone.</p>

<p align="center"><img src="assets/diagrams/fig-gateway-topology.svg" alt="Modbus TCP to RTU through a gateway" width="640"></p>
<p align="center"><i>Figure 26 - ModbusLens as TCP client talks to a gateway that relays to RS-485 slaves.</i></p>
<h3>Firewalls and addresses</h3>
<p>TCP problems tend to be IP problems: wrong address, device on a different subnet, a firewall
dropping port 502, or a device that only accepts connections from configured client IPs. A quick
test from a terminal - <code>telnet &lt;device-ip&gt; 502</code> or an equivalent port check -
tells you whether the problem is Modbus or network. In ModbusLens, a device that won't connect
shows its state on the Overview card; see <b>Connecting to a Device</b> for the settings and
<b>Troubleshooting</b> for the decision table.</p>
"""),

    ("Common Problems: a Decision Table", """
<h2>Common Problems: a Decision Table</h2>
<p>Most Modbus faults are one of a dozen familiar shapes. Work top to bottom: find your
symptom, do the check, then follow the reference into the detailed topic.</p>

<table cellspacing="6">
<tr><td><b>Symptom</b></td><td><b>Most likely causes, in order</b></td><td><b>Check / fix</b></td></tr>
<tr><td>TCP: nothing connects</td><td>Wrong IP; different subnet; firewall blocks port 502; connection limit reached; device serves other IPs only</td><td>Ping the device, then a port-502 check; disconnect other clients; see <b>Modbus TCP Specifics</b></td></tr>
<tr><td>RTU: no reply at all</td><td>Wrong COM port or baud; A/B swapped; wrong Unit ID; device powered down</td><td>Fix framing settings; swap A/B once; run <b>Find Unit IDs...</b>; see <b>RS-485 Wiring</b></td></tr>
<tr><td>Connects but every read times out</td><td>Wrong Unit ID; device busy; framing mismatch; link half-broken</td><td>Scan Unit IDs; drop the poll interval; check parity/stop bits; reseat wiring</td></tr>
<tr><td>Exception 01 on every request</td><td>Function not implemented by device; TCP/RTU mix-up; Unit ID points at a gateway, not a slave</td><td>Try FC 03 first; confirm the device type; see <b>Function Codes</b></td></tr>
<tr><td>Exception 02 (illegal data address)</td><td>Address doesn't exist; count runs past the end of the map; off-by-one past the real table</td><td>Reduce the count to 1; shift the address; consult the register map; see <b>Addressing Basics</b></td></tr>
<tr><td>Exception 03 (illegal data value)</td><td>Count 0 or over the limit; bad coil payload; value the device rejects on write</td><td>Halve the count; check the write value's range; see <b>Function Codes</b></td></tr>
<tr><td>Values are garbage but stable</td><td>Wrong byte order; wrong scaling; wrong table (input vs holding); wrong data type</td><td>Open <b>Data Decoder</b>; try CDAB; check the register map; see <b>Data Types and Byte Order</b></td></tr>
<tr><td>Value looks 100x too big</td><td>Missing decimal scaling (raw 2365 means 23.65)</td><td>Derive the factor from a known value; see <b>Scaling and Engineering Units</b></td></tr>
<tr><td>RTU: occasional CRC/garbled frames</td><td>Parity/stop-bit mismatch; noise; missing termination; baud too high for the wiring</td><td>Match framing; drop the baud rate; fix termination; see <b>RS-485 Wiring</b></td></tr>
<tr><td>Works alone, fails on a shared line</td><td>Duplicate Unit IDs; star wiring stubs; missing biasing; another master talking</td><td>Check IDs; rewire as a daisy chain; add termination/bias; see <b>RS-485 Wiring</b></td></tr>
<tr><td>Device answers for a while, then goes silent</td><td>Polling too fast for the device; request overlapping device's own work; overheating of cheap RS-485 adapters</td><td>Slow the interval; widen the min gap; see <b>Timing</b></td></tr>
<tr><td>Device marked offline, everything else slows</td><td>Dead device eating the shared line's time with timeouts</td><td>Expected: ModbusLens backs the dead device off automatically; see <b>Overview</b></td></tr>
<tr><td>Write succeeds but the value reverts</td><td>Device overrides it from its own logic; writing the wrong table; EEPROM write-back race</td><td>Watch the tag over a few seconds; check for a config/save register; see <b>Writing Safely</b></td></tr>
</table>
<p align="center"><i>Table 12 - Symptom-first decision table.</i></p>

<h3>Two habits that shorten every hunt</h3>
<ul>
<li><b>Keep Raw Data open.</b> The exact bytes of each request and answer - with exceptions
decoded - end every argument about what actually happened. See <b>Raw Data</b>.</li>
<li><b>Change one thing at a time.</b> Address, then count, then framing, then wiring. The
decision table only works when the symptom you started from is still the symptom you are
fixing.</li>
</ul>

<p align="center"><img src="assets/diagrams/fig-flow-no-response.svg" alt="No response at all - work through this list" width="640"></p>
<p align="center"><i>Figure 27 - Checklist flow for a device that never answers: port, serial settings, wiring, unit id, master conflicts.</i></p>

<p align="center"><img src="assets/diagrams/fig-flow-value-wrong.svg" alt="A reply arrives, but the value looks wrong" width="640"></p>
<p align="center"><i>Figure 28 - Flow for absurd values: check scale factor, then byte order, then table and address.</i></p>
"""),

    ("Writing Safely", """
<h2>Writing Safely</h2>
<p>Reading Modbus values is normally harmless (a few devices clear a counter or latch a flag when it is read, and polling too hard can slow or silence a device). <b>Writing changes what a machine does.</b> A
coil can start a motor, open a valve, silence an alarm or reset a controller; a holding register
can be a setpoint, a configuration value or a counter the process depends on. The protocol has
no undo, no confirmation dialog and no access control - the safety comes from the person holding
the mouse.</p>

<h3>Before your first write to any device</h3>
<ol>
<li><b>Read the register first.</b> Confirm the address holds what the datasheet says it holds,
at the value you expect, before you change it.</li>
<li><b>Know what is connected.</b> On a test bench, a write is information. On a production
line, the same write is an event. If you are not sure what the device controls, don't write
yet.</li>
<li><b>Write one value, not a block.</b> Single writes (FC 05/06) can only affect one address.
Reserve block writes (FC 15/16) for when you know the whole block's meaning - a typo in a block
write can stomp a dozen unrelated settings at once.</li>
<li><b>Write during a safe moment.</b> Not while the process is transitioning, not while
another engineer is commissioning on the same line, not right before handover.</li>
<li><b>Note what you changed.</b> Old value, new value, time. ModbusLens's log and the Raw Data
tab give you the record; your notes give you the context.</li>
</ol>

<h3>Repeated-write and wear traps</h3>
<ul>
<li><b>Some devices save every register write to non-volatile memory.</b> A monitoring loop
that writes a register once per second can wear out the device's flash and flood its bus.
Writes are for control, not for signalling - if you find yourself polling a "last command"
register or writing constants to keep something alive, look for the device's intended
mechanism instead.</li>
<li><b>Watch the value after writing.</b> Some devices accept the write and then revert it when
their own logic recomputes - the value came back because the device disagrees, not because the
write failed. See <b>Troubleshooting</b>.</li>
<li><b>Don't write through a gateway blindly.</b> Exception 11 means the gateway found no
slave; a write to the wrong Unit ID behind a gateway goes to a device you didn't mean. See
<b>Modbus TCP Specifics</b>.</li>
</ul>

<h3>How ModbusLens helps</h3>
<p>Writes in ModbusLens are always explicit actions you initiate - from the Address Table, the
Tags tab, or a Script command. The Tags path is careful by design: it pauses monitoring while
the write is in flight (a safety interlock, so a poll can't interleave with your write), skips
the write if the device already matches, and verifies by reading the value back - the log shows
"Write verified" or the reason it didn't happen. Every write is also visible as raw frames in
the <b>Raw Data</b> tab. There is no background process that writes values on its own:
ModbusLens only writes when you tell it to. See <b>Address Table</b>, <b>Tags Monitoring</b>
and <b>Scripting</b> for the write workflows.</p>
"""),

    ("Where to Go Next", """
<h2>Where to Go Next</h2>
<p>You now have the vocabulary the rest of the documentation uses. Continue with
<b>Getting Started</b> to connect to your first device, or use this page as a reference: the
official specifications are free, and the glossary below decodes the jargon you will meet in
datasheets and forums.</p>

<h3>The official specifications</h3>
<ul>
<li><b>MODBUS Application Protocol Specification V1.1b3</b> (modbus.org) - the function codes,
exception codes and request-size limits. Everything in <b>Function Codes and Exception
Responses</b> comes from here.</li>
<li><b>MODBUS over Serial Line Specification and Implementation Guide V1.02</b> - RTU framing,
the 3.5-character silence, addressing, the RS-485 recommendations behind <b>RS-485 Wiring and
Serial Settings</b>.</li>
<li><b>MODBUS Messaging on TCP/IP Implementation Guide V1.0b</b> - the MBAP header and
connection behaviour behind <b>Modbus TCP Specifics</b>.</li>
</ul>
<p>Where a vendor's manual disagrees with the specification, the vendor's manual wins in
practice - device makers take liberties, and knowing the spec is how you notice which liberties
they took.</p>

<h3>Glossary</h3>
<table cellspacing="6">
<tr><td><b>Term</b></td><td><b>Meaning</b></td></tr>
<tr><td>Master / Client</td><td>The side that sends requests. ModbusLens in its normal role.</td></tr>
<tr><td>Slave / Server</td><td>The side that answers. PLCs, meters, drives - and ModbusLens's Server tab.</td></tr>
<tr><td>Coil</td><td>A read/write single bit (on/off). Table 0xxxx.</td></tr>
<tr><td>Discrete Input</td><td>A read-only single bit. Table 1xxxx.</td></tr>
<tr><td>Holding Register</td><td>A read/write 16-bit word. Table 4xxxx.</td></tr>
<tr><td>Input Register</td><td>A read-only 16-bit word. Table 3xxxx.</td></tr>
<tr><td>Unit ID</td><td>The 1-247 address of a slave, carried in every request.</td></tr>
<tr><td>Function code (FC)</td><td>The one-byte operation number (read, write...) that starts every request.</td></tr>
<tr><td>Exception</td><td>A refusal answer: FC + 0x80 plus a reason byte. See <b>Function Codes</b>.</td></tr>
<tr><td>Register map</td><td>The vendor's table of what each address means, its type and its scale. The single most useful document for any device.</td></tr>
<tr><td>Poll / polling</td><td>Asking the same address regularly, because slaves never push.</td></tr>
<tr><td>MBAP header</td><td>The 7-byte header on Modbus TCP frames (transaction ID, protocol ID, length, Unit ID).</td></tr>
<tr><td>RTU / ASCII</td><td>The two serial framings: compact binary with CRC, or readable hex with LRC.</td></tr>
<tr><td>CRC / LRC</td><td>The checksums that let a receiver discard corrupted frames.</td></tr>
<tr><td>Gateway</td><td>A translator between Modbus TCP and Modbus RTU; routes by Unit ID.</td></tr>
<tr><td>Off-by-one</td><td>The 0-based vs 1-based counting trap. See <b>Addressing Basics</b>.</td></tr>
<tr><td>Word swap</td><td>A byte-order variant (CDAB...) that makes 32-bit values look scrambled. See <b>Data Types and Byte Order</b>.</td></tr>
</table>
<p align="center"><i>Table 13 - Glossary of terms used in this manual.</i></p>

<h3>The path through this manual</h3>
<p>The Basics chapters (this one and the seven before it) cover the protocol. The chapters from
<b>Getting Started</b> onward are the ModbusLens manual itself: one topic per tab and tool,
each with steps, what you should see, and what usually goes wrong. The <b>Troubleshooting</b>
chapter and the decision table in <b>Common Problems</b> are where to go when a real device is
not behaving - and <b>Tips &amp; Safety</b> collects the habits that keep hardware and data
safe.</p>
"""),

    ("Addressing In Depth", """
<h2>Addressing In Depth</h2>
<p><b>Addressing Basics</b> gave you the rule of thumb; this chapter is the reference you keep
open while wiring a register map into ModbusLens. It covers the full 0-based/1-based conversion
table, the five-digit and six-digit datasheet label styles, the hex notation some datasheets
use, the vendor dialects you will actually meet, an off-by-one cheat sheet, and one complete
worked example from datasheet to verified read.</p>

<h3>Two counting systems, four tables</h3>
<p>Everything in Modbus is addressed twice: once the way humans label it, once the way the wire
carries it. The protocol itself counts from zero - a request literally says "starting at offset
100, give me 1 register". Datasheets and vendor software usually count from one - "register
number 101". ModbusLens sits between the two and translates:</p>

<p align="center"><img src="assets/diagrams/fig-address-layers.svg" alt="Four layers: datasheet label 40101, ModbusLens address 101, wire offset 100, device value at offset 100" width="640"></p>
<p align="center"><i>Figure 29 - The same register at every layer: datasheet label, what you type, what the wire carries, what the device holds.</i></p>

<p>The same entry in a table can therefore be called by at least three names. For the fourth
entry of the holding-register table:</p>

<p align="center"><img src="assets/diagrams/fig-register-array.svg" alt="A row of register boxes with offsets 0-5 on top, register numbers 1-6 below, and datasheet labels 40001-40006 at the bottom" width="640"></p>
<p align="center"><i>Figure 30 - One table, three namings: wire offset, 1-based register number, and the datasheet label with its block digit.</i></p>

<h3>The full conversion table</h3>
<p>Memorize the first and last rows; everything between follows. "ModbusLens (default)" is the
1-based mode the Address Table and Tags start in; "0-based mode" is what the
<b>0-Based Addressing</b> checkbox switches to.</p>

<table cellspacing="6">
<tr><td><b>Position in the table</b></td><td><b>Wire offset (0-based)</b></td><td><b>ModbusLens, default 1-based</b></td><td><b>ModbusLens, 0-based mode</b></td></tr>
<tr><td>first entry</td><td>0</td><td>1</td><td>0</td></tr>
<tr><td>2nd</td><td>1</td><td>2</td><td>1</td></tr>
<tr><td>3rd</td><td>2</td><td>3</td><td>2</td></tr>
<tr><td>10th</td><td>9</td><td>10</td><td>9</td></tr>
<tr><td>11th</td><td>10</td><td>11</td><td>10</td></tr>
<tr><td>101st</td><td>100</td><td>101</td><td>100</td></tr>
<tr><td>1000th</td><td>999</td><td>1000</td><td>999</td></tr>
<tr><td>9999th</td><td>9998</td><td>9999</td><td>9998</td></tr>
<tr><td>10000th</td><td>9999</td><td>10000</td><td>9999</td></tr>
<tr><td>10001st</td><td>10000</td><td>10001</td><td>10000</td></tr>
<tr><td>40001st</td><td>40000</td><td>40001</td><td>40000</td></tr>
<tr><td>last (65536th)</td><td>65535</td><td>65536</td><td>65535</td></tr>
</table>
<p align="center"><i>Table 14 - Wire offsets versus what you type in ModbusLens, for every table (coils, discrete inputs, input registers, holding registers alike).</i></p>

<p>Two details worth noticing: the table holds 65536 entries, so in 1-based mode the last
address is 65536 (offset 65535) - and an address of 65535 in 1-based mode is the
second-to-last entry, a classic source of "one off from the end" errors. And the conversion is
the same for all four tables; there is no separate coil or register arithmetic.</p>

<h3>Datasheet labels: five digits and six digits</h3>
<p>The leading block digit in a datasheet label encodes the table. Two label styles are in
wide use - the classic five-digit form and a six-digit form that reaches the full 65536-entry
space:</p>

<table cellspacing="6">
<tr><td><b>Label style</b></td><td><b>Table</b></td><td><b>Classic 5-digit range</b></td><td><b>Extended 6-digit range</b></td></tr>
<tr><td>0xxxx</td><td>Coils</td><td>00001 - 09999</td><td>000001 - 065536</td></tr>
<tr><td>1xxxx</td><td>Discrete Inputs</td><td>10001 - 19999</td><td>100001 - 165536</td></tr>
<tr><td>2xxxx</td><td>-</td><td colspan="2">not used by the convention (unassigned block)</td></tr>
<tr><td>3xxxx</td><td>Input Registers</td><td>30001 - 39999</td><td>300001 - 365536</td></tr>
<tr><td>4xxxx</td><td>Holding Registers</td><td>40001 - 49999</td><td>400001 - 465536</td></tr>
</table>
<p align="center"><i>Table 15 - Datasheet label styles, classic five-digit and extended six-digit. The label minus the block digit is the 1-based number: 40101 means "holding register number 101", i.e. wire offset 100.</i></p>

<p>The six-digit style (for example 401234) is common vendor behaviour popularized by Modicon/
Schneider documentation; some vendors extend it differently or keep using five digits past
49999 by wrapping. When a map goes beyond 9999 entries, confirm with the vendor which style
applies before trusting the labels.</p>

<h3>Hex addresses</h3>
<p>Some datasheets - and most protocol analyzers - print addresses in hexadecimal. The rules
stay the same, only the ink changes: <code>0x0064</code> is 100 decimal, so a holding register
quoted as "offset 0x0064" is the same as offset 100, which ModbusLens's default 1-based mode
wants you to type as <b>101</b>. Two traps: <code>0x63</code> is 99, not 100 (one more off-by-one
waiting to happen), and hex/decimal confusion doubles the apparent error when a count is also
misread. ModbusLens's address fields take decimal; the <b>Raw (Hex)</b> column and the
<b>Raw Data</b> tab show the actual bytes, where the offset appears in hex - <code>00 64</code>
for offset 100.</p>

<h3>Off-by-one cheat sheet</h3>
<table cellspacing="6">
<tr><td><b>Symptom</b></td><td><b>What it means</b></td><td><b>Fix</b></td></tr>
<tr><td>The value you read matches a <i>neighbouring</i> line of the datasheet</td><td>Classic off-by-one: you and the vendor count from different corners</td><td>Flip the 0-Based checkbox (or move one row up/down in the map) and re-read</td></tr>
<tr><td>Address 1 gives exception 02; address 2 works</td><td>The device counts from 0 and has no entry at offset 1</td><td>Switch to 0-based mode, or keep 1-based and mentally shift</td></tr>
<tr><td>Reads look right; a write lands on the wrong value</td><td>The write used a different (wrong) convention than the verified read</td><td>Never write until the same address has been read-verified; see <b>Writing Safely</b></td></tr>
<tr><td>The <b>Scanner</b> finds your expected pattern exactly one row off</td><td>Same off-by-one, seen from the sweep side</td><td>Adopt the scanner's offset; note the convention in your profile</td></tr>
<tr><td>A block read fails near the end of a bank</td><td>The count runs past the last implemented entry</td><td>Shrink the count; split the read; see <b>Address Table</b></td></tr>
<tr><td>Everything is shifted by exactly one register after a certain point</td><td>The map skips an unimplemented entry the datasheet numbered anyway</td><td>Trust the device, not the sheet; document the gap in your tag names</td></tr>
</table>
<p align="center"><i>Table 16 - Off-by-one symptoms and fixes. All of them are cheap on a read and expensive on a write.</i></p>

<h3>Vendor dialects you will actually meet</h3>
<ul>
<li><b>The subtract-one family (most vendors):</b> the printed number is the 1-based register
number. Label 40101 = offset 100. This is what ModbusLens's default mode assumes.</li>
<li><b>The as-is family (some devices):</b> the printed number is already the raw wire offset.
"Register 100" means offset 100 - in ModbusLens's default mode you would type 101, or just tick
0-based and type 100.</li>
<li><b>PLC-style shorthand:</b> software that drops the block digit - you enter 101 for label
40101. Same arithmetic as the subtract-one family, only the datasheet's typography differs.</li>
<li><b>Six-digit extended labels:</b> 400001-465536 for holding registers, as in Table 15.</li>
</ul>
<p>Stranger quirks exist - register maps that restart per function code, banks with their own
base offsets, "page" addressing - and they are all vendor-specific. This documentation does not
guess at them; the worked-example method below verifies any convention in about a minute,
and <b>Common Problems</b> collects the symptoms.</p>

<h3>A complete worked example</h3>
<p>Suppose an energy meter's register map says:</p>

<table cellspacing="6">
<tr><td><b>Label</b></td><td><b>Meaning</b></td><td><b>Table</b></td><td><b>Notes</b></td></tr>
<tr><td>40101</td><td>Ambient temperature</td><td>Holding Register</td><td>signed, scale 0.01 degC</td></tr>
<tr><td>00105</td><td>Relay 1 closed</td><td>Coil</td><td>0 = open, 1 = closed</td></tr>
<tr><td>40110 - 40111</td><td>Total energy</td><td>2 Holding Registers</td><td>32-bit unsigned, ABCD (high word first), scale 0.01 kWh</td></tr>
</table>
<p align="center"><i>Table 17 - Worked register-map excerpt.</i></p>

<ol>
<li><b>Temperature.</b> Label 40101: drop the block digit - 1-based number 101, wire offset
100. ModbusLens default mode: type <b>101</b>, count 1. On the wire (Raw Data shows it):
request <code>01 03 00 64 00 01</code> + CRC - note the offset appears as <code>00 64</code>
(= 100). Response <code>01 03 02 09 41</code>: raw value 0x0941 = 2369; with scale 0.01 that is
<b>23.69 degrees</b> - plausible, the mapping is confirmed.</li>
<li><b>Relay coil.</b> Label 00105: 1-based number 105, wire offset 104. In the Address Table's
Coil row, type <b>105</b>. A read (FC 01) shows the bit; a write (FC 05) - only after you have
confirmed what the relay switches (see <b>Writing Safely</b>).</li>
<li><b>Energy, 32-bit.</b> Labels 40110-40111: 1-based numbers 110 and 111, offsets 109 and
110. Read address <b>110</b> with count <b>2</b> (one request covers both words). Suppose the
raw registers come back as 0x0001 and 0x68F1: high word first (ABCD) gives
0x000168F1 = 92401, times 0.01 = <b>924.01 kWh</b>. If instead you see 0x68F1 followed by
0x0001, the device uses CDAB - the word order trap from <b>Data Types and Byte Order</b>.</li>
<li><b>Verify on the wire.</b> Keep <b>Raw Data</b> open while doing this: the request for the
energy pair reads <code>01 03 00 6D 00 02</code> + CRC - offset <code>00 6D</code> = 109,
count 2. What the device answered is displayed byte-for-byte, so there is never a question
about who said what.</li>
</ol>

<h3>Mapping it in ModbusLens</h3>
<p align="center"><img src="assets/diagrams/fig-address-flow.svg" alt="Flow chart: datasheet style 40101 leads to typing 101 in 1-based mode; style offset 100 leads to 0-based mode and typing 100; unsure means read both ways and compare" width="640"></p>
<p align="center"><i>Figure 31 - Choosing the addressing mode from what the datasheet says.</i></p>

<ol>
<li><b>Address Table</b> for interactive checks: pick the table type, type the address, set the
count. Tick <b>0-Based Addressing</b> only when your source speaks in raw offsets; the log line
announces the active mode each time it changes. Both modes and their ranges are listed in Table 14.</li>
<li><b>Tags</b> for anything you will look at more than once: same convention, its own
0-Based checkbox remembered separately from the Address Table's, plus type, count and byte
order per tag. Save the set as a <b>Profile</b> so the mapping survives the project (see
<b>Tags Monitoring</b> and <b>Device Profiles</b>).</li>
<li><b>Scanner</b> when the map is unknown or suspected wrong: sweep a range and look for the
pattern the datasheet promises - a temperature that tracks reality, not 65535s. See
<b>Scanner</b>.</li>
<li><b>Raw Data</b> always: the offsets and exception codes on the wire are the ground truth
both you and the datasheet are guessing at. See <b>Raw Data</b>.</li>
</ol>

<p>When a mapping refuses to behave, take the symptom to the decision table in
<b>Common Problems</b> - most of its rows are, at heart, addressing problems.</p>
"""),

    ("Quick Start: Your First Conversation", """
<h2>Quick Start: Your First Conversation</h2>
<p>This ten-minute tutorial runs Modbus against itself: the <b>Server</b> tab pretends to be a
device, and the rest of the app talks to it over your own machine's network stack. No hardware,
no risk - but every byte takes the same path a real device would see. Afterwards you'll have
connected a device, read and written registers, and watched live values in Tags and Trend.</p>

<h3>1. Start the built-in device</h3>
<ol>
<li>Open the <b>Server</b> tab (the tabs run along the top edge of the window).</li>
<li>Keep the defaults: <b>Port 5020</b>, <b>Unit ID 1</b>.</li>
<li>Click <b>Start Server</b>. The status line shows the server is running and waiting for
clients.</li>
</ol>

<h3>2. Connect a client to it</h3>
<ol>
<li>Open the <b>Overview</b> tab. A new window starts with one device, "Device 1".</li>
<li>Click <b>Device Settings</b> (top right). Choose <b>Modbus TCP</b>, set the IP to
<code>127.0.0.1</code>, the port to <b>5020</b>, Unit ID <b>1</b>, and click OK.</li>
<li>Click <b>Connect</b> on the device's card (or <b>Connect All</b>). The card turns green:
<b>Connected</b>.</li>
</ol>

<h3>3. Read something</h3>
<ol>
<li>Open the <b>Address Table</b> tab. Leave the device dropdown at Device 1.</li>
<li>Pick the function <b>Read Holding Registers (3)</b>, Start Address <b>1</b>, Count
<b>5</b>.</li>
<li>Click <b>Create Table</b>. Five rows appear, all <code>0</code> - the server's registers
start empty. The <b>Raw (Hex)</b> column shows the same bytes the wire carried
(<code>0000</code> per register).</li>
</ol>

<h3>4. Write something</h3>
<ol>
<li>Switch the function to <b>Write Single Register (6)</b>, Start Address <b>1</b>, and click
<b>Create Table</b>.</li>
<li>Double-click the row's Value cell, type <code>1234</code>, and press Enter. The write goes
out, and the server accepts it.</li>
<li>Switch back to <b>Read Holding Registers (3)</b>, Start Address 1, Count 5, and
<b>Create Table</b> again: the first row now reads 1234.</li>
<li>Open the <b>Server</b> tab once more: its value view (Start Address 0, Count 20) shows the
same 1234 at offset 0. Two tabs, two ends of one wire - and the <b>Raw Data</b> tab has every
request and response byte of the whole conversation.</li>
</ol>

<h3>5. Watch it live</h3>
<ol>
<li>Open the <b>Tags</b> tab and click <b>Add Tag</b>. Name it <code>Setpoint</code>, type
<b>Holding Register</b>, Address <b>1</b>, Count <b>1</b>, Mode <b>Write</b>. Add a second one,
<code>Echo</code>, same address, Mode <b>Read</b>.</li>
<li>Click <b>Start Monitoring</b>. Both rows show their live values; the <b>Cycle</b> readout
next to the interval shows how long each poll round takes.</li>
<li>Go back to the <b>Server</b> tab and type a different number into the register's value cell
in its table. Within one poll interval, the Tags tab's <code>Echo</code> row shows the new
value - that's polling doing its job (see <b>Timing: How Fast Can I Poll?</b>).</li>
<li>Open the <b>Trend</b> tab, add a pen for <code>Echo</code>, change the server's register a
few times, and watch the step in the graph.</li>
</ol>

<h3>Where to go next</h3>
<p>You've now used every core mechanic: connect, read, write, monitor, trend. The natural next
steps: point a device at <i>real</i> hardware (<b>Connecting to a Device</b>), learn why the
address you typed reads the register you expected (<b>Addressing Basics</b>, then
<b>Addressing In Depth</b>), and give your tags units and scales (<b>Tags Monitoring</b>).
When something doesn't answer, take the symptom to <b>Common Problems</b> - and keep
<b>Raw Data</b> open while you debug.</p>
"""),

    ("Installing ModbusLens", """
<h2>Installing ModbusLens</h2>
<p>ModbusLens ships as ready-to-run downloads from the
<a href="https://github.com/CraftParking/ModbusLens/releases">Releases page</a>: a Windows
installer, a portable Windows executable, and a Linux AppImage. There is no ready-made macOS download: on macOS you run ModbusLens from the source code. On Windows and Linux there is no Python to install - everything runs from the download.</p>
<h3>Windows installer (recommended)</h3>
<ol>
<li>Download <code>ModbusLens-Setup-x.x.x.exe</code> from the Releases page.</li>
<li>Run it. It asks for admin rights once, because it installs into Program Files.</li>
<li>Finish. ModbusLens appears in the Start Menu, with an optional desktop shortcut.</li>
</ol>
<p>Updates: a newer Setup.exe recognizes the installed version as an update and upgrades in
place. Uninstalling: use <b>Apps &amp; Features</b> (Settings &gt; Apps) like any Windows
program. Uninstalling does not delete your data - devices, tags and settings live in
<code>%APPDATA%/ModbusLens</code> and survive reinstalling.</p>
<h3>Windows portable</h3>
<p><code>ModbusLens_vX.X.X.exe</code> needs no installation: put it anywhere and run it. It
unpacks itself at start, which on some machines - non-ASCII Windows usernames, aggressive
antivirus - can make it fail to launch. If the portable exe will not start, use the installer
instead; it is the same application.</p>
<h3>Linux AppImage</h3>
<ol>
<li>Download <code>ModbusLens-x.x.x-x86_64.AppImage</code>.</li>
<li><code>chmod +x ModbusLens-x.x.x-x86_64.AppImage</code></li>
<li>Run it. On a system without FUSE, run <code>./ModbusLens-*.AppImage --appimage-extract-and-run</code>
instead.</li>
</ol>
<h3>First start</h3>
<p>On first start ModbusLens creates its data folder (see <b>Files and Folders</b>) and opens
with no devices. Add one on the Overview tab, or start the built-in simulator on the Server tab
and connect to <code>127.0.0.1</code> - no hardware required (see <b>Tutorial 1</b>).</p>
<h3>Optional: Npcap on Windows</h3>
<p>ARP Mode (MAC/vendor lookup) and raw packet capture need Npcap,
<a href="https://npcap.com/#download">npcap.com</a>. Enable <i>WinPcap compatible mode</i> during
its install, then restart ModbusLens. Without Npcap everything else still works - discovery falls
back to the parallel TCP scan. Scapy is bundled with the app; Npcap is the only separate piece,
because it is a system driver.</p>
<h3>Uninstalling completely</h3>
<p>Remove the program (Apps &amp; Features on Windows; delete the AppImage on Linux), then delete
the data folder <code>%APPDATA%/ModbusLens</code> (Windows) or
<code>~/.local/share/ModbusLens</code> (Linux) to remove devices, tags, profiles and settings.</p>
<h3>Related topics</h3>
<p>Getting Started | Files and Folders | Tutorial 1: First Read with the Built-In Simulator</p>
"""),
    ("Tutorial 1: First Read with the Built-In Simulator", """
<h2>Tutorial 1: First Read with the Built-In Simulator</h2>
<p>This tutorial takes you from a fresh install to your first successful Modbus read, using only
ModbusLens and your own machine. Time: about ten minutes. Hardware needed: none. If you have
already worked through <b>Quick Start: Your First Conversation</b>, this is the same road walked
more slowly, with the reasons explained at each step.</p>
<h3>Step 1: Start the simulator</h3>
<ol>
<li>Open the <b>Server</b> tab. ModbusLens contains a real Modbus TCP slave - not a recording,
a live one that answers requests.</li>
<li>Leave the defaults: port <code>5020</code>, Unit ID <code>1</code>. Port 502 is the official
Modbus port; 5020 keeps the simulation off privileged ports and away from any real device.</li>
<li>Click <b>Start Server</b>. The status line changes from Stopped to listening.</li>
</ol>
<h3>Step 2: Add a device that points at it</h3>
<ol>
<li>Open the <b>Overview</b> tab. A new window starts with one device, Device 1.</li>
<li>Click <b>Device Settings</b>. Choose <b>Modbus TCP</b>, set the IP to <code>127.0.0.1</code>
- the universal "this same machine" address - port <code>5020</code>, Unit ID <code>1</code>.
Click OK.</li>
<li>Click <b>Connect</b>. The device card turns green: Connected. If it does not, the
<b>Raw Data</b> tab and <b>Appendix G: Message Catalog</b> will tell you why.</li>
</ol>
<h3>Step 3: Read five registers</h3>
<ol>
<li>Open the <b>Address Table</b> tab. Choose function <b>Read Holding Registers (3)</b>, start
address <code>1</code>, count <code>5</code>, and click <b>Create Table</b>.</li>
<li>Five rows appear, all showing <code>0</code>. That is correct: a freshly started server's
registers are empty, and "read succeeded, value is zero" is a real answer, not an error. The
difference matters - a device that cannot answer shows nothing at all, while a device that
answers with zeros has just proven the whole path works.</li>
</ol>
<h3>Step 4: Make a value and read it back</h3>
<ol>
<li>Switch to <b>Write Single Register (6)</b>, address <code>1</code>, and <b>Create Table</b>.
Double-click the value cell, type <code>1234</code>, press Enter.</li>
<li>Switch back to <b>Read Holding Registers (3)</b>, address 1, count 5, <b>Create Table</b>.
The first row now reads <code>1234</code>.</li>
<li>Open the <b>Raw Data</b> tab: you will see the write (function <code>06</code>, register <code>0001</code>, value <code>04 D2</code>) and the
read (function <code>03</code>, register <code>0001</code>, count <code>0005</code>) with their replies, byte for byte. This is the same view you
will use to debug real devices.</li>
</ol>
<p>That is the complete loop: connect, read, write, verify. Every other chapter in this manual
elaborates one part of it.</p>
<h3>Related topics</h3>
<p>Quick Start: Your First Conversation | Installing ModbusLens | Connecting to a Device | Raw Data</p>
"""),
    ("Tutorial 2: Poll, Scale and Graph a Value", """
<h2>Tutorial 2: Poll, Scale and Graph a Value</h2>
<p>Goal: turn a raw register that changes over time into a named, scaled value on a live graph.
Built entirely on the simulator - the same steps apply to real hardware. Time: ten minutes.</p>
<h3>Step 1: Start the pieces</h3>
<ol>
<li>Server tab: <b>Start Server</b> (defaults).</li>
<li>Overview tab: connect Device 1 to <code>127.0.0.1:5020</code> (see <b>Tutorial 1</b>).</li>
</ol>
<h3>Step 2: Give the simulator something to watch</h3>
<p>In the Server tab's data space view (Holding Registers, start 0, count 20, <b>Load</b>), type a
number into a register - say <code>2305</code> into the row for offset 9. Every value you type
here is immediately the "device's" live value.</p>
<h3>Step 3: Create a tag with a scale factor</h3>
<ol>
<li>Open the <b>Tags</b> tab, click <b>Add Tag</b>. Name: <code>Voltage</code>. Device:
Device 1. Type: <b>Holding Register</b>. Address: <code>10</code> (the 1-based name for offset 9
- see <b>Addressing Basics</b>). Count: 1. Mode: Read.</li>
<li>Set the scale factor to <code>0.1</code>: the tag now displays <code>230.5</code> where the
wire carries <code>2305</code>. This is the datasheet pattern "resolution 0.1" - see
<b>Scaling and Engineering Units</b>.</li>
<li>Click <b>Start Monitoring</b>. The row shows the raw and scaled values side by side and
refreshes every poll interval.</li>
</ol>
<h3>Step 4: Put it on a trend</h3>
<ol>
<li>Open the <b>Trend</b> tab, click <b>Add Pen</b>, choose the Voltage tag, OK.</li>
<li>Click <b>Start Trend</b>. The graph begins plotting.</li>
<li>Go back to the Server tab and change the register a few times. Within one poll interval each
change appears as a step in the graph.</li>
</ol>
<h3>Step 5: Leave it running the right way</h3>
<p>Poll interval and gap-between-requests are per-connection settings in <b>Device Settings</b>
(see <b>Timing: How Fast Can I Poll?</b> for the arithmetic). For a simulator you can poll as fast
as you like; on real serial hardware keep the interval well above the worst-case reply time.</p>
<h3>Related topics</h3>
<p>Tags Monitoring | Trend | Scaling and Engineering Units | Timing: How Fast Can I Poll?</p>
"""),
    ("Tutorial 3: Write Safely", """
<h2>Tutorial 3: Write Safely</h2>
<p>Writes are the only Modbus operation with consequences: the wrong register on a real device can
stop a pump or clear a production counter. This tutorial builds the write-safety habit on the
simulator, where mistakes are free. Read <b>Writing Safely</b> before your first write to real
hardware.</p>
<h3>Step 1: Start and connect</h3>
<p>Server tab: <b>Start Server</b>. Overview tab: connect Device 1 to <code>127.0.0.1:5020</code>.</p>
<h3>Step 2: Write from the Address Table, with a bound</h3>
<ol>
<li>Address Table tab: function <b>Write Single Register (6)</b>, address <code>1</code>, count
1, <b>Create Table</b>.</li>
<li>Double-click the value cell, type a value, press Enter. The write goes out immediately - the
Address Table is a power tool, which is exactly why write bounds exist.</li>
<li>Set a <b>write bound</b> for the table (a minimum and maximum the entered value must stay
within). Now typing a value outside the bound is rejected before it reaches the wire. Bounds are
the single most effective guard against fat-fingered writes.</li>
</ol>
<h3>Step 3: Write from a tag, with a read-back partner</h3>
<ol>
<li>Tags tab: add <code>Setpoint</code>, Holding Register, address 1, mode <b>Write</b>; add
<code>Echo</code>, same address, mode <b>Read</b>.</li>
<li>Start monitoring. Change Setpoint's value; Echo shows what the device actually holds after the
write. A write is not finished when it is sent - it is finished when the read-back confirms it.</li>
</ol>
<h3>Step 4: Script a guarded sequence</h3>
<ol>
<li>Script tab, enter: <code>WRITE HR 1 = 3700</code>, <code>WAIT 200</code>, <code>LET v = HR 1</code> and <code>IF v == 3700 THEN LOG "write confirmed"</code>. Script addresses are raw 0-based protocol offsets. Compile checks the syntax before anything is sent.</li>
<li>Run it. The console shows each step. Scripts are how you repeat a write test ten times
identically instead of ten times hopefully.</li>
</ol>
<h3>The habit</h3>
<p>For every real device: read the register first, note the value, write, read back, compare.
Know whether the address is 0-based or 1-based before writing (see <b>Addressing In Depth</b>).
One address off on a read wastes a minute; one address off on a write can waste a day.</p>
<h3>Related topics</h3>
<p>Writing Safely | Address Table | Tags Monitoring | Scripting</p>
"""),
    ("Tutorial 4: Find an Unknown Register Map", """
<h2>Tutorial 4: Find an Unknown Register Map</h2>
<p>A device with no datasheet, or a datasheet that lies. Goal: locate the registers that actually
carry data, figure out their format, and leave them saved as tags. Works against the simulator or
a real device.</p>
<h3>Step 1: Connect and sweep the addresses</h3>
<ol>
<li>Connect the device (simulator: see <b>Tutorial 1</b>).</li>
<li>Open the <b>Scanner</b> tab. Choose function <b>03 Holding</b>, start <code>0</code>, end
<code>9999</code>, probe timeout <code>100</code> ms, and click <b>Start Scan</b>.</li>
<li>The scanner probes each address in turn and color-codes the results: responds, value changes,
no reply, exception. On the simulator everything answers; on a real device you will typically see
a few islands of real registers.</li>
</ol>
<h3>Step 2: Narrow to what changes</h3>
<p>Values that never change are usually configuration or constants; the interesting registers are
the ones that move. Wiggle the physical quantity (or edit values in the Server tab if you are
practicing) and re-scan, or watch the value-change classification while the process runs.</p>
<h3>Step 3: Decode one register by hand</h3>
<ol>
<li>Raw Data tab: find a read reply and copy its data bytes.</li>
<li>Open <b>Diagnostics &gt; Decode Registers</b>: paste the hex, and try byte/word
orders. <code>41 48 00 00</code> as ABCD is the float <code>12.5</code> - if a suspicious register
pairs up into a plausible float, you have found a 32-bit value spanning two registers (see
<b>Data Types and Byte Order</b>).</li>
</ol>
<h3>Step 4: Save the findings</h3>
<ol>
<li>Back in the Scanner, click <b>Create Tags...</b> to turn the hits into named tags, or
<b>Export CSV...</b> to keep the map.</li>
<li>For the permanent record, save the whole arrangement as a <b>Device Profile</b> (Profiles
tab): Address Table ranges plus Tags under one name, reusable on any connection.</li>
</ol>
<h3>Related topics</h3>
<p>Scanner | Data Decoder | Raw Data | Device Profiles</p>
"""),
    ("Tutorial 5: Simulate a Device for Your PLC or SCADA", """
<h2>Tutorial 5: Simulate a Device for Your PLC or SCADA</h2>
<p>Reverse direction: ModbusLens as the slave, your own software as the master. Goal: stand in for
a device that does not exist yet (or is at the supplier) so PLC/SCADA development can start
today.</p>
<h3>Step 1: Configure the server</h3>
<ol>
<li>Server tab. Mode: <b>Modbus TCP</b>. Address: <code>127.0.0.1</code> (default, this PC only).
To accept connections from other computers, explicitly confirm a non-loopback address; the simulator has no
authentication and its registers are writable, so use that only on a trusted network. Port: <code>5020</code> for
practice, <code>502</code> if your master insists and you have the right to bind it.</li>
<li>Click <b>Start Server</b>. The status line shows the address:port it is listening on.</li>
</ol>
<h3>Step 2: Point your master at it</h3>
<p>In your PLC/SCADA/other tool, create a Modbus TCP master with IP = this machine's address, port
<code>5020</code>, Unit ID <code>1</code>. Read holding registers - ModbusLens's server answers
FC 03/04 reads and FC 06/16 writes from its own data space.</p>
<h3>Step 3: Feed it values</h3>
<p>Edit register values in the Server tab's Data Space View and watch them appear in your master
within one poll cycle. Writes from your master appear the same way. This turns "does my polling
logic work?" into a question you can answer before the hardware arrives.</p>
<h3>Step 4: Script the story</h3>
<p>A static device is a poor test. On the <b>Script</b> tab, target the server and write a loop
that changes a register every second (WRITE, WAIT, REPEAT). Now your master sees a device with
behavior - ramping values, thresholds crossed - and you can test alarms and trends, not just
connectivity.</p>
<h3>Step 5: Gateway mode, when you need "almost real"</h3>
<p>Server tab gateway mode: give the server one downstream serial device. Requests your master
sends that the server cannot answer from its own data space are relayed to that serial device, and
its replies come back - a TCP front for a real RTU device. The Gateway Activity log shows every
relayed request, which is also the cleanest way to see exactly what a third-party master sends.</p>
<h3>Related topics</h3>
<p>Server Mode | Scripting | Timing: How Fast Can I Poll?</p>
"""),
                            ("Getting Started", """
<h2>Getting Started</h2>
<p>ModbusLens is a Modbus TCP and RTU client built for testing, commissioning, and troubleshooting
industrial devices - PLCs, drives, meters, and gateways. It combines the things you'd normally
reach for several separate tools to do: reading and writing coils/registers, monitoring named
tags on several devices at once, graphing values over time, simulating a slave device, running
repeatable test scripts, and scanning a network for Modbus devices.</p>

<h3>What you need before you start</h3>
<ul>
<li>Each device's <b>Modbus TCP</b> address/port, or its <b>Modbus RTU</b> serial settings
(COM port, baud rate, parity) if it's a serial device.</li>
<li>Each device's <b>Unit ID</b> (also called Slave ID or Station Address) - commonly 1, but check
the device's manual or DIP switches/configuration. Several devices behind one gateway or on one
RS-485 line share the connection and differ only by Unit ID.</li>
<li>Ideally, the device's register map - which addresses hold which values, and in what format.
If you don't have one, the <b>Raw (Hex)</b> column and the Address Table are good tools for
reverse-engineering it safely (read-only first).</li>
</ul>

<h3>Basic workflow</h3>
<ol>
<li>Open the <b>Overview</b> tab (the first tab). A new window starts with one device, "Device 1".
Set its connection with <b>Device Settings</b> (top right), or its card's &#8942; menu &gt;
<b>Edit Device...</b> &gt; <b>Connection Settings...</b>: IP address, port (usually 502) and Unit
ID - or switch to Modbus Serial and enter the serial parameters instead.</li>
<li>Add any further devices with <b>Add Device</b>, <b>Add from Profile...</b> (a device plus a
saved profile's tags) or <b>Find Unit IDs...</b> (asks each Unit ID over a connected device's
link).</li>
<li>Click <b>Connect All</b> (top right), or <b>Connect</b> on one device's card. Each device's
pill in the top bar and its card show its status - green when connected/online.</li>
<li>Use the tabs to work with the devices: <b>Address Table</b> for quick reads/writes,
<b>Profiles</b> for reusable device templates, <b>Tags</b> for named live monitoring,
<b>Raw Data</b> for the untouched bytes behind every transaction, <b>Trend</b> for graphing,
<b>Server</b> to act as a slave device yourself, <b>Script</b> to automate a test sequence, and
<b>Scanner</b> to find which addresses respond. With two or more devices, the single-device tools
(Address Table, Script, Scanner, Diagnostic Functions) each have their own <b>Device</b> dropdown;
Tags and Trend pens carry their own device.</li>
</ol>
<p>The status bar at the bottom shows "N of M device(s) connected" and the version.</p>

<h3>Menu bar</h3>
<p>See the <b>Menus &amp; Toolbars</b> topic on the left for a full, step-by-step list of every
menu and option and exactly where to find it.</p>


<h3>Where to go from here</h3>
<p>From here, <b>Quick Start: Your First Conversation</b> walks through a first connection in a
few minutes; the <b>Modbus Basics</b> topics at the top of the list explain how the protocol
itself works if you have never used Modbus before; and each remaining topic on the left covers
one part of the app in detail. If something isn't behaving the way you expect, check
<b>Troubleshooting</b> and the <b>FAQ</b>; <b>Settings Reference</b> lists every option with its
range and default, and <b>Keyboard Shortcuts</b> collects the key combinations in one place.</p>
"""),

    ("Menus & Toolbars", """
<h2>Menus &amp; Toolbars</h2>
<p>Every menu, every option, and exactly what it does - a full reference for navigating the app.
The menu bar sits at the very top of the window, below the title bar.</p>

<h3>File menu</h3>
<ol>
<li><b>New Window</b> - opens a second, fully independent ModbusLens window with its
own device list, tabs, and Server tab. See <b>Multiple Windows</b> for details.</li>
<li><b>New Session</b> - disconnects every device, stops monitoring, and clears the current
window's logs and monitoring results. Doesn't close the window or remove your devices, Tags or
script - just resets the live state.</li>
<li><b>Save Session</b> / <b>Load Session</b> - saves or loads a single <code>.mlsession</code>
file bundling the <b>device list</b> (each device's name, Unit ID, its own connection - TCP or
serial, framing, Fast LAN Mode, interface binding - and its Overview settings: pinned values,
paused, profile, write bounds), the Tags list (including each tag's device, group, scaling and
bit names - not alarm settings), the Address Table's current range config, and the Trend pages
and pens - everything
<b>Export/Import CSV</b> doesn't cover on its own (CSV is Tags only). Loading a session disconnects
every device and replaces the device list, but deliberately does not connect for you, so loading a
file can never be the thing that reaches real equipment. A session saved before devices existed
loads as one device, "Device 1".</li>
<li><b>Restore Last Workspace on Startup</b> - the checkable switch for the automatic
workspace described below: when ticked, the first ModbusLens window restores the workspace saved
on the last run; when unticked, it starts empty. Changing it takes effect the next time
ModbusLens starts - the current run keeps saving its workspace either way, so unticking it for
one session never loses anything.</li>
<li><b>Exit</b> - closes this window (saving its settings first).</li>
</ol>
<p><b>Your workspace is saved automatically.</b> The first ModbusLens window keeps the same
content as Save Session - devices, Tags, the Address Table range and Trend pages - saved every
minute and when you close it, and restores it the next time ModbusLens starts, as long as
<b>Restore Last Workspace on Startup</b> (above) is ticked. Like Load Session,
restoring never connects anything; click Connect All when you're ready. Save Session is still the
way to keep several setups or move one to another PC.</p>

<h3>View menu</h3>
<ol>
<li><b>Theme</b> - a submenu with three options: <b>Light</b>, <b>Dark</b>, and
<b>Follow System</b> (matches your OS setting). Only one is active at a time. Picking a different
one asks to confirm, then restarts ModbusLens to apply it - the theme is set once at startup
rather than switched live. If any device is connected, it doesn't force-disconnect to restart:
the switch is queued (the menu shows your new choice right away) and ModbusLens asks "Restart now
to apply the &lt;theme&gt; theme?" only once every device has been manually disconnected -
answering No just leaves it running on the current theme until you restart some other way.</li>
</ol>

<h3>Tools menu</h3>
<ol>
<li><b>Device Settings...</b> - the same as <b>Device Settings</b> on the top bar: edits one
device's connection (with several devices it asks which; a connected device has to be
disconnected first). See <b>Connecting to a Device</b>.</li>
<li><b>IP Configuration</b> - a quick, read-only ipconfig-style view of this machine's own network
adapters (name, IP, subnet). Useful for figuring out which subnet to scan or connect on before
you know a device's address.</li>
<li><b>Show Safety Warning Again</b> - re-shows the startup safety notice (if you ticked "Don't show
this warning again" on it) and saves whatever you choose there.</li>
</ol>

<h3>Diagnostics menu</h3>
<ol>
<li><b>Network Discovery &amp; Diagnostics</b> - opens the network scanning dialog (fast TCP scan,
optional ARP mode, Modbus detection). See <b>Troubleshooting &gt; Network Discovery</b>.</li>
<li><b>Find Devices</b> - one dialog for both kinds of discovery: <b>Transport</b> "TCP (Network
Scan)" or "Serial (Parameter Sweep)", <b>Start Scan</b> / <b>Stop Scan</b> / <b>Clear
Results</b>, and a results table (Transport, Target, Parameters, Unit ID). Select a result and
click <b>Apply to Device...</b> (or double-click it) to open Connection Settings
pre-filled for the device you pick, or <b>Export CSV...</b> to save every result to a file. Not the same as the Overview's <b>Find Unit IDs...</b>, which
sweeps Unit IDs over an already connected link.</li>
<li><b>Serial Discovery</b> - sweeps common baud rate/parity/stop-bit/Unit ID combinations against
a COM port to find which one a serial device actually speaks. See <b>Serial Discovery</b>.</li>
<li><b>Modbus Diagnostic Functions</b> - the function codes beyond basic read/write: Read Exception
Status, Diagnostics (Loopback, Restart Communications, Read Diagnostic Register, Clear Counters),
Get Comm Event Counter/Log, Report Server ID, Read/Write File Record, Mask Write Register, Read FIFO
Queue, and Read Device Information. See <b>Diagnostic Functions</b>.</li>
<li><b>Decode Registers</b> - opens a standalone hex decoder, no connection required. See the
<b>Data Decoder</b> topic.</li>
<li><b>System Logs</b> - opens a dialog with the full, scrollable System Logs history (the same
color-coded write/connect/error log shown live in the app). Handy when you need to scroll back
further than fits on screen. <b>Ctrl+scroll wheel</b> zooms its text size in and out.</li>
<li><b>Clear All Logs</b> - clears the System Logs and the Raw Data tab's transaction history
(not the Show Statistics counters - those have their own Reset). This can't be undone.</li>
</ol>

<h3>Help menu</h3>
<ol>
<li><b>Documentation</b> - this dialog.</li>
<li><b>About</b> - version number, a feature list, the Support link, and an <b>Updates</b> tab
that checks GitHub Releases for a newer version.</li>
</ol>

<h3>Top bar (below the menu bar)</h3>
<p>Always visible: one <b>pill per device</b> - a status dot, the device's name and its status
word (Online, Disconnected, Reconnecting..., No response, ...). <b>Click a pill to select it</b> -
it highlights there, purely local to the top bar (it doesn't switch tabs or jump to the Overview).
Click again to deselect; click more than one to select several at once. On the right:</p>
<ul>
<li><b>Device Settings</b> - edit a device's connection. Greyed out until something's selected.
With exactly one device selected it opens straight away; with none or several selected it shows a
menu of "Name -- target, Unit N" instead (connected devices are greyed out - disconnect first).</li>
<li><b>Connect Selected</b> / <b>Disconnect Selected</b> - act only on whatever's currently
highlighted in the top bar.</li>
<li><b>Connect All</b> - connects every device that isn't connected; any that fail are listed
together in one message.</li>
<li><b>Disconnect All</b> - disconnects every device (and stops monitoring).</li>
</ul>
<p>Each button is only enabled when there's something for it to do.</p>
"""),

    ("Connecting to a Device", """
<h2>Connecting to a Device</h2>
<p>Every device has its own connection and Unit ID. Open a device's connection from its Overview
card (&#8942; &gt; <b>Edit Device...</b> &gt; <b>Connection Settings...</b>), from the Add Device
dialog, or with <b>Device Settings</b> on the top bar (Tools &gt; Device Settings... does the
same). Choose <b>Modbus TCP</b> or <b>Modbus Serial (RTU/ASCII)</b> under <b>Connection Type</b>,
fill in the fields for that mode, and click <b>Save Settings</b>. A connected device can't be
edited - disconnect it first.</p>
<p align="center"><img src="assets/connection-settings.png" alt="Connection Settings for a Modbus TCP device: the connection type at the top, the target IP address, port and Unit ID, the network interface, and the per-connection Polling group with the poll interval and the minimum gap between requests." width="800"></p>
<p align="center"><i>Figure 32 - Connection Settings for a Modbus TCP device: the connection type at the top, the target IP address, port and Unit ID, the network interface, and the per-connection Polling group with the poll interval and the minimum gap between requests.</i></p>

<h3>Adding a device</h3>
<p><b>Add Device</b> (Overview, or the Tags tab) asks for a <b>Name</b> (required, unique - case
doesn't matter), its <b>Connection</b> (starts as a copy of the first device's; change it with
<b>Connection Settings...</b>) and its <b>Unit ID</b> (0-255, suggested as the next free one on
that connection). Two devices on the same connection need different Unit IDs; the same Unit ID on
two different gateways is fine. Devices with identical connection settings automatically share
one link - see <b>Overview</b>. A serial port can only carry one set of line settings, so a second
device on a COM port that's already in use with different baud/parity/framing is refused.</p>

<h3>Modbus TCP (Target Device (TCP))</h3>
<ul>
<li><b>IP Address</b> - the target device, PLC, or gateway's Modbus TCP address.</li>
<li><b>Port</b> - usually 502 for standard Modbus TCP (ModbusLens's own Server tab defaults to
5020).</li>
<li><b>Unit ID</b> - see below.</li>
<li><b>Network Interface</b> - <b>Auto (let OS choose route)</b> is the default: it fills in a
local interface's IP as a convenience when Target IP is blank (e.g. testing against ModbusLens's
own Server tab), but otherwise leaves routing entirely to the OS. Picking a specific interface
instead actually binds the outgoing TCP socket to it - useful on a multi-homed machine (VPN +
Ethernet + Wi-Fi all up at once) where the OS's default route isn't the NIC you actually want the
connection to go out of. If you need the full picture - every adapter's IP and subnet mask -
<b>Tools &gt; IP Configuration</b> shows all of them at once, like running <code>ipconfig</code>.</li>
<li><b>Fast LAN Mode</b> - a short (200ms) timeout and no retries, for a local network where a
timeout means the device is actually gone rather than just momentarily slow. It also changes how
Tags monitoring reacts to a failed poll - see <b>Tags Monitoring</b>. It's part of the device's
connection, so two devices at the same IP:port but with different Fast LAN, framing or interface
settings use two separate TCP connections.</li>
<li><b>Framing</b> - <b>Modbus TCP (standard)</b> is the default MBAP framing almost every device
uses. Switch to <b>RTU over TCP</b> only for a transparent serial-to-Ethernet gateway (e.g. a
Waveshare RS485-TO-ETH running in TCP Server/passthrough mode) that tunnels raw RTU frames
(with CRC16) over a plain TCP socket instead of translating them to real Modbus-TCP framing. Many of these gateways forward every reply to every connected client, so if another master (a SCADA, Node-RED, ...) polls the same gateway, its replies reach ModbusLens too - they're recognised and skipped, since a reply has to match the request's function code and register count (or write echo). A reply from the same unit with the same function and count can't be told apart in RTU, which carries no transaction ID, so keep polling slow on a shared bus.</li>
<li><b>Find Devices...</b> - closes the dialog and opens Diagnostics &gt; Find Devices with the
TCP network scan selected.</li>
</ul>

<h3>Modbus Serial (Target Device (Serial))</h3>
<ul>
<li><b>COM Port</b> - the port the device is connected to (via USB-RS485/RS232 adapter or a native
serial port); detected ports are listed, and you can type one too.</li>
<li><b>Baud Rate</b> (1200-115200, or type another), <b>Parity</b> (None/Even/Odd), <b>Stop
Bits</b> (1/2), <b>Byte Size</b> (7/8) - must match the device's configuration exactly, or
communication will fail or return garbage.</li>
<li><b>Framing</b> - <b>RTU (binary)</b> (the default and far more common) or <b>ASCII</b>
(hex-encoded, human-readable on the wire, framed with a leading <code>:</code> and trailing
CR/LF). The two are incompatible - a device speaking one will not respond correctly to the other,
so this has to match the device exactly, the same as baud rate and parity.</li>
<li><b>Find Devices...</b> - opens Diagnostics &gt; Find Devices with the serial parameter sweep
selected.</li>
</ul>
<p>A brand-new device starts at 127.0.0.1:502, or COM1 at 19200 8N1 RTU on the serial side.</p>

<h3>Unit ID and Recent Connections</h3>
<ul>
<li><b>Unit ID</b> - the Modbus slave/unit identifier (1 is common; some TCP gateways ignore it,
but RTU devices and gateways with several units behind them always need the right one). It
belongs to the device: changing it here changes the device's Unit ID. Values above 255 are clamped
to 255 with a warning.</li>
<li><b>Recent Connections</b> - picking an entry fills the form with a connection you've used
before (the last 10); it doesn't connect by itself. A connection is added to the list when you
save settings or connect.</li>
</ul>

<h3>Connecting and disconnecting</h3>
<p>Click <b>Connect</b> / <b>Disconnect</b> on a device's Overview card, or <b>Connect All</b> /
<b>Disconnect All</b> on the top bar. Each device's pill and card show its status:
<b>Disconnected</b>, <b>Connection failed</b>, <b>Reconnecting...</b>, <b>Connected</b> - and once
Tags monitoring is polling it, <b>Online</b>, <b>Device exception</b>, <b>Partly failing</b>,
<b>No response</b>, <b>Paused</b>, <b>Waiting for first poll</b> or <b>No tags</b>. If a card's
Connect fails, a "Connection Failed" message names the device and target, the error, and a short
checklist; Connect All lists every device that failed in one message instead. See
<b>Troubleshooting</b> for the details.</p>

<h3>Finding your own IP (IP Configuration)</h3>
<p><b>Tools &gt; IP Configuration</b> opens a small window listing every network adapter on this
machine - the same information <code>ipconfig</code> gives you at a command prompt, without
leaving the app. Each row shows the adapter name, its IPv4 address, subnet mask, and whether the
adapter is Up or Down.</p>
<p>This is mainly useful for two things: figuring out which of your adapters is on the same
network/subnet as the target device before you connect, and getting the right address to hand out
when <i>you're</i> the target - e.g. telling a colleague's PLC or SCADA system which of your IPs to
connect to when testing against ModbusLens's own Server tab. The Network Interface dropdown in
Connection Settings (above) covers the common case of "fill in my own IP"; IP Configuration is for
when you need to see every adapter and its subnet mask at once, such as confirming two adapters
aren't sharing a conflicting subnet.</p>

<h3>Auto-reconnect</h3>
<p>Once connected, ModbusLens watches every link in the background. If one drops - a cable pulled,
a device rebooting, a network blip - the devices on it show <b>Reconnecting...</b> and it keeps
retrying automatically, waiting a little longer between each attempt (2s, 4s, 8s... capped at
30s) so it doesn't hammer a device that's still coming back up. Other links keep working
meanwhile. If Tags monitoring stopped because every tag failed for several polls in a row (read
as: the connection itself was the problem, not one bad tag), it resumes automatically the moment
the connection recovers - you don't have to click Start Monitoring again. This only applies to an
unexpected drop; disconnecting yourself never triggers a reconnect attempt.</p>

<h3>Polling pace (per connection)</h3>
<p>Two settings in Connection Settings control how often this connection is polled once Tags
monitoring is running:</p>
<ul>
<li><b>Poll interval (ms)</b> - how long after a finished poll cycle this connection is polled
again (0-60000). The default <b>Auto</b> uses the Tags tab's interval spin box. If several
devices share one link, the slowest device's interval wins - one shared line polls at one pace.</li>
<li><b>Min. gap between requests (ms)</b> - the minimum quiet time between two requests on this
link (0-1000). <b>Auto</b> means 0 ms for TCP and 5 ms for serial. Raise it for slow meters that
need breathing room between requests.</li>
</ul>
<p>Devices on <i>separate</i> links are polled independently - a slow device never delays a fast
one. While monitoring runs, the <b>Cycle</b> readout next to the Tags tab's interval shows the
pace you're actually achieving, and a device that stops answering goes into offline back-off
(see <b>Overview</b>). The arithmetic behind all of this - and when a poll rate is physically
impossible - is in <b>Timing: How Fast Can I Poll?</b></p>

<h3>0-based vs 1-based addressing</h3>
<p>Modbus devices are documented two different ways: some vendors say "register 40001" meaning
protocol offset 0 (1-based/traditional), others say "register 0" meaning the same offset
(0-based/raw). The <b>0-Based Addressing</b> checkbox on the Address Table and Tags tabs controls
which convention the address field uses:</p>
<ul>
<li><b>Unchecked (default)</b>: 1-based. Entering address 1 reads protocol offset 0, matching the
classic 40001-style convention.</li>
<li><b>Checked</b>: 0-based. Entering address 0 reads protocol offset 0 directly.</li>
</ul>
<p>If a value looks off by one compared to what you expect, this is almost always the cause -
toggle the checkbox and compare. See <b>Troubleshooting</b> for more on diagnosing this.</p>
"""),

    ("Address Table", """
<h2>Address Table</h2>
<p>A quick read/write grid for a contiguous range of one Modbus data type, similar to classic
tools like ModScan. This is usually the fastest way to sanity-check a connection or probe an
unfamiliar register map before setting up named Tags.</p>
<p align="center"><img src="assets/main_window.png" alt="The Address Table tab: range configuration (function, start address, count and display format), the live monitoring switch with its interval, and the status log above the live grid of addresses with decimal and hex values." width="800"></p>
<p align="center"><i>Figure 33 - The Address Table tab: range configuration (function, start address, count and display format), the live monitoring switch with its interval, and the status log above the live grid of addresses with decimal and hex values.</i></p>

<h3>Device</h3>
<p>With two or more devices, a <b>Device</b> dropdown ("Name (Unit N)") sits above the range
settings - the table reads and writes that device only, independently of what the other tabs are
pointed at. Changing it stops Live Monitoring and logs which device the table now talks to. The
controls are only enabled while that device is connected.</p>

<h3>Creating a table</h3>
<ol>
<li>Pick a <b>Function</b> (Read Coils, Read Discrete Inputs, Read Holding/Input Registers, Write
Single/Multiple Coil(s), Write Single/Multiple Register(s)).</li>
<li>Set <b>Start Address</b> and <b>Count</b> (Count is fixed at 1 for the Write Single
functions). A read can cover at most 125 registers or 2000 coils/inputs, and the range can't go
past address 65535.</li>
<li>Click <b>Create Table</b>. Changing the Function afterwards rebuilds the table.</li>
</ol>
<p>Each row shows the Modbus reference address (0xxxx coils, 1xxxx discrete inputs, 3xxxx input
registers, 4xxxx holding registers), the current value, and the same value in hex. For a Write
function, double-click the Value cell to edit and send it immediately (coil rows show a checkbox
instead).</p>
<ul>
<li><b>0-Based Addressing</b> - the same convention switch as on the Tags tab (1-65536 when
unchecked, 0-65535 when checked). See <b>Connecting to a Device</b>.</li>
<li><b>Display</b> - how register values are shown: U16, S16, HEX, or the 32-bit U32/S32/F32,
which pair adjacent rows and show the value on the first row of each pair. It doesn't apply to
coils/discrete inputs and re-renders immediately.</li>
</ul>

<h3>Write bounds</h3>
<p>For Write Single/Multiple Register functions, two extra columns appear: <b>Min</b> and
<b>Max</b>. Setting both on a row rejects any write to that register outside the range - a typo
like an extra zero gets refused instead of sent to the field device. Bounds belong to the
device picked in the Device dropdown - another device on the same gateway keeps its own - and are
enforced for every write to that register on that device, whether it comes from this table, the
Tags tab or a Script. They're saved with the device, so they're still there after reconnecting or
restarting, and the Min/Max cells show them when you build the table again. Bounds cover
registers. Leave both blank for no limit. A
rejected write shows up as a failed write with a message like <i>"Write rejected: value 10000 at
address 99 is outside the configured write bound [0, 100]"</i>.</p>

<h3>Live Monitoring</h3>
<p>For Read functions, check <b>Enable Live Monitoring</b> and set an interval (100-10000 ms,
default 1000) to keep polling the whole range automatically. It runs alongside Tags monitoring
and Trend - each request waits its turn on the connection - so you can watch one device's range
here while Tags keeps polling every device, and both show up in the Raw Data tab. It keeps
running while you look at other tabs.</p>

<h3>Status Log</h3>
<p>The panel on the right shows what the table is doing - reads, writes, and any errors,
each with a timestamp and color-coded so the right lines stand out: writes in blue, connection
events in green, errors in red, everything else in the default color. This is the first place
to look when a write doesn't seem to take effect. The same coloring applies to System Logs and
the Script console. <b>Ctrl+scroll wheel</b> over the log zooms its text size in and out.</p>

<h3>Common mistakes</h3>
<ul>
<li><b>Picking the wrong function for the register type.</b> Writing coil values (0/1) to
holding-register rows, or a single write where the device only accepts a multiple-write (or the
reverse), is the most common cause of an "Illegal function" exception. Match the row's function
to what the device's map actually documents.</li>
<li><b>Writing past the device's real map.</b> The table only knows the addresses you typed; a
write block that extends beyond the registers the device implements returns an "Illegal data
address" exception, or worse, is silently accepted into unused space on some devices. Keep
blocks inside the ranges from the datasheet or profile.</li>
<li><b>Forgetting which addressing mode is selected.</b> The 0-/1-based checkbox shifts every
row by one. If writes land one address off, this setting is the first thing to check - see
<b>Troubleshooting</b> ("Values look exactly one address off") and <b>Addressing In Depth</b>
for how the two conventions relate.</li>
</ul>
<h3>Related topics</h3>
<p><b>Addressing In Depth</b> explains the address layers behind the numbers you type here;
<b>Tags Monitoring</b> is the continuous-polling counterpart for watching values over time;
<b>Writing Safely</b> covers how ModbusLens confirms and logs every write before you rely on
one.</p>
"""),

    ("Overview", """
<h2>Overview</h2>
<p>The first tab, and the place devices are set up. A <b>device</b> is one Modbus unit: a name,
its own connection (Modbus TCP - IP, port, framing including RTU over TCP - or a serial port with
its baud rate and framing) and its Unit ID. Devices with identical connection settings - several
meters behind one gateway, or on one RS-485 port - automatically share one link, and are polled
one at a time over it; a serial port can only carry one set of line settings.</p>
<p align="center"><img src="assets/overview.png" alt="The Overview tab with two devices, METER 1 and METER 2, online: the monitoring controls with the polling interval, and one card per device showing its live values and the Disconnect, Open Tags, Pin Values and Pause buttons." width="800"></p>
<p align="center"><i>Figure 34 - The Overview tab with two devices, METER 1 and METER 2, online: the monitoring controls with the polling interval, and one card per device showing its live values and the Disconnect, Open Tags, Pin Values and Pause buttons.</i></p>

<h3>Adding and removing devices</h3>
<ul>
<li><b>Add Device</b> - the device dialog: Name, Connection (<b>Connection Settings...</b> opens
the usual connection dialog) and Unit ID. See <b>Connecting to a Device</b>.</li>
<li><b>Add from Profile...</b> - creates a device with a saved profile's tags in one step: pick a
<b>Profile</b> (only profiles that have tags are listed, as "Name (N tags)"), a <b>Device
name</b> (suggested from the profile), the <b>Connection</b> (starts as the first device's) and
the <b>Unit ID</b> (next free one on that connection). The card then shows the profile's name.</li>
<li><b>Find Unit IDs...</b> - a Unit ID sweep over an already connected link (with several links it
asks "Sweep Unit IDs on which connection?"). Set the <b>Unit IDs</b> range (1-247, default 1-10)
and the <b>Timeout per unit</b> (100-3000 ms, default 500), then <b>Start Sweep</b>: each unit is
asked for holding register 0, and anything that answers - data or a Modbus exception - is listed.
Units already used on that link show greyed out as "(already: NAME)". Tick the ones you want and
click <b>Add Selected as Devices</b>; they're named "Unit N" (rename them later). Stop monitoring
first so the sweep has the line to itself, and keep the range small on a busy shared bus.</li>
<li><b>Remove Selected</b> - each card has a small checkbox by its name; check the ones you want gone
and click <b>Remove Selected</b> for one Keep Tags / Delete Their Tags Too confirmation covering
all of them (same choice the single-device remove offers, just for a batch). Checking every
device just runs Remove All Devices instead.</li>
<li><b>Remove All Devices</b> - after a confirmation that shows how many devices and tags will go,
disconnects and deletes every device and all their tags, alarms, scaling and pinned values,
leaving zero devices - add one back from the Overview tab when you're ready. Export CSV or Save
Session first if you might need them.</li>
</ul>

<h3>Device cards</h3>
<p>Each device gets a card. The cards sit in a strip that scrolls sideways: when more cards
exist than fit, <b>&#8592;</b> / <b>&#8594;</b> arrow buttons appear at the strip's edges
(hold one down to keep scrolling). With everything visible, the arrows disappear:</p>
<ul>
<li>Its name and status: <b>Disconnected</b>, <b>Connection failed</b>, <b>Reconnecting...</b>,
<b>Connected</b>, and while Tags monitoring is running <b>Waiting for first poll</b>,
<b>Online</b>, <b>Device exception</b> (it answered with a Modbus exception), <b>Partly
failing</b>, <b>No response</b>, <b>Not responding, retrying</b> (offline back-off - see
below), <b>Paused</b> or <b>No tags</b>.</li>
<li>Its connection, profile (if it was added from one), Unit ID and tag count.</li>
<li>Up to six <b>pinned values</b> - its first four tags until you choose others with <b>Pin
Values...</b>. A pinned tag shows its Engineering Value if it has scaling, else its Read Value.</li>
<li>A detail line: "N% OK of M reads · last good read Xs ago · NN ms" plus the last error, or
"Not connected -- click Connect." / "Couldn't connect: ...".</li>
<li>Buttons: <b>Connect</b>/<b>Disconnect</b> (this device only), <b>Open Tags</b> (jumps to its
tab in Tags), <b>Pin Values...</b>, and <b>Pause</b>/<b>Resume</b> - leaves the device out of
Tags monitoring's polling (Trend pens on it are still read).</li>
<li>The &#8942; menu: <b>Edit Device...</b> (disconnect it first) and <b>Remove Device...</b> -
which asks whether to <b>Keep Tags</b> (moved to another device) or <b>Delete Its Tags Too</b>.
Removing the last device is allowed and leaves zero devices (same as <b>Remove All Devices</b>)
- add one back from this tab when you're ready.</li>
</ul>
<p>The <b>Monitoring Controls</b> box at the top (Start/Stop Monitoring, Interval 100-10000 ms) is
the same control as on the Tags tab - the two stay in sync - and shows "N device(s), M
connected". While monitoring runs, a <b>Cycle</b> readout next to the interval shows how long
one poll cycle actually took on the wire and the pace the fastest link really achieves
(period = its interval + the cycle time it experiences), warning you when the interval you
asked for is shorter than the wire time allows. See <b>Timing: How Fast Can I Poll?</b>.</p>

<h3>Working with several devices</h3>
<p>The bar at the top of the window shows every device with its status - click one to jump to
its card here (it's highlighted for a moment). There's no single "active" device:
<b>Address Table</b>, <b>Script</b>, <b>Scanner</b> and the <b>Diagnostic Functions</b> dialog
each have their own <b>Device</b> dropdown (shown once there are two or more devices), so each can
work with a different device at the same time; Tags and Trend pens carry their own device, and
the Raw Data tab has a Device column and filter. <b>Device Settings</b> edits a device's
connection (pick which; it has to be disconnected). <b>Connect All</b> / <b>Disconnect All</b>
act on every device. A link that drops is reconnected automatically with back-off. A device
that stops answering is marked <b>Not responding, retrying every N s</b> on its card after a
few failed cycles: retries then space themselves out (starting at 10 s, growing to 60 s) so a
dead device costs the healthy ones almost nothing, and it rejoins automatically the moment it
answers anything. See <b>Timing: How Fast Can I Poll?</b>.</p>
<p>The device list is saved automatically (by the first ModbusLens window - see <b>Multiple
Windows</b>) and in Sessions; an older session's single connection becomes a device called
"Device 1".</p>
<p>The status bar at the bottom carries the global <b>TX</b>/<b>RX</b> activity lights - two
small pills that blink like hardware LEDs the moment any device sends or receives a frame.
Hovering one shows its running totals (frames and bytes, sent or received). Next to them sits
the "N of M device(s) connected" count.</p>
"""),

    ("Tags Monitoring", """
<h2>Tags Monitoring</h2>
<p>The Tags tab lets you name individual points scattered across different addresses and types,
and watch or write them all at once - unlike the Address Table, which is one contiguous range.
This is the tab you'll spend the most time in once you've mapped out a device: build the list
once, then monitor it continuously.</p>
<p align="center"><img src="assets/tag_address.png" alt="The Tags tab with tags in two groups, Control and Status. Each row holds the tag name, group, mode, type, address, count and format, and shows the live read value, the raw hex value and the timestamp; the monitoring controls and the interval sit above the table." width="800"></p>
<p align="center"><i>Figure 35 - The Tags tab with tags in two groups, Control and Status. Each row holds the tag name, group, mode, type, address, count and format, and shows the live read value, the raw hex value and the timestamp; the monitoring controls and the interval sit above the table.</i></p>

<h3>Adding tags</h3>
<p><b>Add Tag</b> appends a new row (or inserts just below the selected row, so you're never stuck
adding things only at the end). Once a list is built, drag a row's number in the left-hand gutter
up or down to reorder it - a blue line shows exactly where it will land as you drag, and the row's
live values, comment, and alarm configuration (if any) all move with it. Reordering is only
available while monitoring is stopped, the same as adding or removing a tag. Each row has:</p>
<ul>
<li><b>Tag Name</b>, <b>Mode</b> (Read, Write, or Calc - see Calculated tags below), <b>Type</b> (Coil/Discrete Input/Holding
Register/Input Register), <b>Address</b>, <b>Count</b>, <b>Format</b>.</li>
<li><b>Read Value</b> - the decoded live value.</li>
<li><b>Raw (Hex)</b> - the same value in hex, straight from the register(s), independent of format.</li>
<li><b>Write Value</b> - type a value here and click <b>Write Selected</b> to send it (Write-mode
tags only), or just press <b>Enter</b> in the cell to write that one row immediately without
selecting it or clicking anything - mirrors the type-and-Enter workflow classic tools like Modbus
Poll use. Goes through the exact same confirmation and safety interlock as Write Selected.</li>
<li><b>Comment</b> and <b>Timestamp</b>.</li>
<li><b>Group</b> - which Tag Group the row belongs to (pick <b>+ Add Group...</b> to create one).
Groups are shown as collapsible header rows ("Name (N tags)"): click a header to collapse or
expand that group (the &#9654;/&#9660; arrow shows which). Collapsing is purely visual - a
hidden group's tags are still monitored, alarmed, trended and written.</li>
<li><b>Engineering Value</b> and <b>Scale</b> - see Engineering-unit scaling below.</li>
<li><b>Enabled</b> - unticked rows are skipped by monitoring (a manual write still works). Their text is grey and struck through, including inline bit rows; the Enabled checkbox stays normal and clickable so the row returns to normal immediately when re-enabled.</li>
<li><b>Device</b> (with two or more devices) - which device the tag belongs to; the dropdown ends
with <b>+ Add Device...</b>.</li>
</ul>
<p>Right-click the column header to show or hide columns; drag a header to reorder them.
Right-click a row for <b>Configure Alarm...</b>, <b>Bit View...</b>, <b>Show Bits Inline</b> and <b>Copy Row(s)</b>. Alarm settings are not saved anywhere: Sessions, CSV exports, Profiles and the saved workspace do not carry them, so they are gone when ModbusLens closes or the tag is removed - note them down if you need them again. <b>Delete</b> removes the selected rows and <b>Ctrl+C</b> copies them.
<b>Remove Selected Tag</b> and <b>Remove All Tags</b> are next to Add Tag - with a device tab open,
Remove All Tags removes only that device's tags. Scrolling the table with the mouse wheel never
changes a dropdown or number under the pointer - it just scrolls; click a cell to edit it.</p>
<p>A duplicate start address on the same device (same type) is moved to the next free address
automatically, with a note in the log. A raw register and its declared bit fields may
intentionally share that address and are not moved. Start Monitoring refuses to run with
duplicate addresses on one device and warns about overlapping ranges; the same address on two
different devices is fine.</p>

<h3>Devices in Tags</h3>
<p>Every tag belongs to a device (see <b>Overview</b>). With more than one device, the Tags table
shows a <b>Device</b> column next to Tag Name and a row of device tabs above it: <b>All</b>, one tab
per device, and <b>+</b> to add another. A device tab ("Name (unit)") only shows that device's tags, and a tag you
add while it's open belongs to that device; right-click a device tab for <b>Edit Device...</b> /
<b>Remove Device...</b>. <b>Add Device</b> next to Add Tag opens the same device dialog as the
Overview.
The same address can be used on every device - two identical meters simply share one register map.
Tags CSV exports carry <b>Device</b> and <b>Unit ID</b> columns, so an import recreates missing
devices. <b>Import CSV</b> while a device's tab is open imports into that device only - it replaces
that device's tags and leaves the others alone, so one meter-model CSV can be imported once per
meter (a tag name already on that device is skipped). On the <b>All</b> tab it replaces the whole
table, creating any device named in the file that doesn't exist yet (on the first device's
connection); an older CSV without a Device column loads onto the first device. <b>Write All</b>
and <b>Write Selected</b> also follow the open tab: with a device tab open, Write All writes only
that device's Write-mode tags. Profiles stay device-independent: they describe a device type, not
where it's connected.</p>

<h3>Naming a tag</h3>
<p>A tag name can only use letters, numbers, and underscores - no spaces or other symbols, and it
can't start with a digit. Script language keywords (WRITE, READ, HR, COIL, and so on) and common
reserved words are also blocked. Entering an invalid name shows a warning and clears the field
rather than letting it stick, since a tag's name is also how it's referenced by name in a Script
(see the Scripting topic) and in Trend's Add Pen picker.</p>

<h3>Data formats</h3>
<p><b>Bool</b>, <b>U16/S16</b>, <b>U32/S32/F32</b>, <b>U64/S64/F64</b>, and <b>Hex</b>.
<code>_SWAP</code> reverses register order and <code>_BSWAP</code> swaps the two bytes inside
each register; combine them for little-endian values. Unsigned integer formats can also carry
<code>_BIT&lt;lowest-bit&gt;_&lt;width&gt;</code>, such as <code>U16_BIT12_4</code> for bits
12-15. Read Value shows the extracted field, while Raw (Hex) and Bit View retain the complete
underlying register value. Bit-field formats reject writes; write the raw register instead.
BOOL on a Coil/Discrete Input is a simple flag; BOOL on a Holding/Input Register instead shows
the full 16-bit pattern (e.g. <code>0000000000000101</code>) so you can read individual
status/alarm bits out of a status word. 32-bit formats (U32/S32/F32) need a <b>Count</b> that's
a multiple of 2; 64-bit formats (U64/S64/F64) need a multiple of 4 -- since they span 2 or 4
registers per value, respectively.</p>

<h3>Bit View</h3>
<p>Right-click a Holding/Input Register tag and choose <b>Bit View...</b> for a live, per-bit
breakdown of its raw value - each of the register's bits shown on its own line with an editable
name and current 0/1 state, useful for VFD-style control/status words that pack several
independent booleans (running, ready, fault, at-speed, auto/manual, ...) into one register.</p>
<p>A Bool-format tag can also expand its bits directly inline, as rows in the Tags table itself -
click the row number to toggle. For a Holding Register (writable), each bit row gets its own
<b>Write Value</b> cell: type <code>1</code>/<code>0</code> (or <code>true</code>/<code>false</code>)
and press <b>Enter</b> to read-modify-write just that one bit, leaving the rest of the register
untouched. Input Registers are read-only, so their bit rows have no Write Value cell. Naming a bit
in either the popup or the inline rows updates the other immediately - they're the same underlying
bit names.</p>

<h3>Engineering-unit scaling</h3>
<p>Check the <b>Scale</b> box on a row to open a small popup with two modes:</p>
<ul>
<li><b>Linear (Min/Max)</b> - <b>Raw Min/Max</b> and <b>Scaled Min/Max</b> define a linear
transform from whatever the device actually sends to a meaningful engineering unit (e.g. raw ADC
counts 0-4095 mapped to 0-100 PSI).</li>
<li><b>Multiply by Constant</b> - a single factor (e.g. raw 151 x 0.1 = 15.1), for the common case
of a device sending a value scaled by a fixed power of ten.</li>
</ul>
<p><b>Scale factor tag (optional)</b> names another tag on the same device whose integer value is
a power-of-ten exponent. ModbusLens applies <code>raw x 10^exponent</code> before the selected
multiply or linear transform, which implements mbmap's <code>scale_factor</code> together with
its fixed scale and offset. The exponent tag is included in profile Apply and polled even when
its own row is disabled. A missing, non-integer, or out-of-range exponent leaves Engineering
Value blank instead of showing a misleading number.</p>
<p>Either way, the result appears in the <b>Engineering Value</b> column alongside the normal Read
Value, live as the tag is polled - and in Trend, if a pen's tag has scaling enabled. Choose
<b>Real</b> or <b>Integer</b> for how the scaled result is displayed. Unchecking <b>Scale</b> (or
Cancelling the popup) turns scaling back off for that row.</p>

<h3>Calculated tags</h3>
<p>Set a row's <b>Mode</b> to <b>Calc</b> to make it a <b>calculated tag</b>: instead of reading a
register, its value is an expression over other tags' current values - for example
<code>P1 + P2 + P3</code> for a total, or <code>V1 * I1 * PF / 1000</code> for kW. An
<b>Expression</b> column appears next to Mode once a Calc tag exists; Type, Address, Count, Format,
Write Value and Scale don't apply to a Calc row and are greyed out.</p>
<ul>
<li>Expressions use the Script language's arithmetic: numbers, <code>+ - * /</code> and
parentheses, and tag names. A plain name means that tag on the calc tag's own device, so the same
<code>V1 * I1</code> works on every meter; <code>[DEVICE NAME].TAG</code> (e.g.
<code>[METER 2].P1</code>) uses another device's tag, for site totals.</li>
<li>Inputs use the value the Tags tab shows: the Engineering Value when scaling is on, otherwise
the decoded Read Value; coils count as 1/0. Calc tags can use other calc tags.</li>
<li>Calc tags are worked out after every Tags poll cycle from the values just read, so they add no
traffic on the bus. Start Monitoring needs at least one Read tag to work from.</li>
<li>If an input is missing or failed, a name isn't a tag, or two calc tags depend on each other,
the Read Value shows <code>ERROR</code> - hover it for the reason. An expression with a mistake
gets a red border when you finish typing it.</li>
<li>A calc tag works like any other tag: alarms (High/Low), Trend pens, Overview pinned values,
Log to CSV, and Script reads. CSV export/import, Sessions, Profiles and the saved workspace carry
the expression. A Script can read a calc tag but can't write to it.</li>
</ul>

<h3>Alarms</h3>
<p>Right-click a tag row and choose <b>Configure Alarm...</b>. Numeric tags get a High and/or
Low limit; coils, discrete inputs, and BOOL-format registers get an ON/OFF trigger instead. The
Read Value cell turns red while the tag is in alarm.</p>

<h3>Logging</h3>
<p><b>Log to CSV</b> appends a timestamped row for every monitored tag on every poll tick to a
file you choose, including each tag's device. <b>Export CSV</b>/<b>Import CSV</b> save or load the tag list itself (not the
live data) - handy for keeping a reusable tag set per device model.</p>

<h3>Resilience while monitoring</h3>
<p>A single tag that fails to read (bad address, wrong count for its format, device briefly
unresponsive) shows <code>ERROR</code> in its own Read Value cell but doesn't stop the rest of
the list from updating. Tags of a device that isn't connected, or is paused on the Overview,
are simply skipped. Monitoring only auto-stops if <i>every</i> polled tag fails for three polls in
a row, which is treated as a lost connection rather than a configuration mistake on one row; with
several devices, one device dropping doesn't stop monitoring - its tags show ERROR until its link
reconnects. Start Monitoring needs at least one connected device. The <b>Interval</b> (100-10000
ms, default 1000) is shared with the Overview, and each connection can override the pace in its
Connection Settings: <b>Poll interval (ms)</b> - "Auto" uses the Tags tab's interval, and with
several devices sharing one link the slowest device's interval wins - and
<b>Min. gap between requests (ms)</b> - "Auto" means 0 ms for TCP and 5 ms for serial - for slow
meters that need breathing room between requests. While monitoring runs, a <b>Cycle</b> readout
next to the interval shows the pace you are actually achieving on the wire, and a device that
stops answering is put into offline back-off (its card says "Not responding, retrying every
N s" - see <b>Overview</b>). Both are explained with real numbers in
<b>Timing: How Fast Can I Poll?</b></p>
<p><b>Fast LAN Mode</b> (a device's Connection Settings, TCP only - see Connecting to a Device) changes this
slightly: after the first failed read in a poll cycle, it does one quick reachability check
against the device instead of moving straight to the next tag. If the device is actually gone,
every remaining tag in that cycle is marked <code>ERROR</code> immediately rather than each one
individually timing out. If the check finds the device still reachable, polling continues
normally - that one failure was specific to a single tag, not the connection.</p>

<h3>Safety interlock</h3>
<p>Writing is paused for the moment a value is being sent, then Read polling resumes automatically -
this stops a write and a read from overlapping on the same connection. Every write is verified by
reading the value back: the log shows "Write verified: &lt;tag&gt; = &lt;value&gt;", or exactly why
nothing was sent (the device already matched, the target range was busy with another tool's
request, monitoring was paused for the write and it was cancelled). Scheduling is per connection,
so a write to one device never queues behind an unrelated device's polling - but requests to
devices sharing one link still take turns, as Modbus requires. See
<b>Timing: How Fast Can I Poll?</b> and <b>Writing Safely</b>.</p>
"""),

    ("Device Profiles", """
<h2>Device Profiles</h2>
<p>The <b>Profiles</b> tab saves a device's Address Table range and Tags list together as one
named, reusable template - build it out once for a device model (e.g. a specific VFD or PLC),
then apply it to any device of that model instead of rebuilding it by hand every time.
The tab has three buttons - <b>Local</b>, <b>mbmap Library</b> and <b>Community</b>. Local and
mbmap are available; <b>Community is under development</b> and its button is greyed out with an
explanatory hover tooltip.
Distinct from <b>File &gt; Save/Load Session</b>: a session also carries your devices' own
IP/port/serial settings and Unit IDs, a profile deliberately doesn't (its tags carry no Device or
Unit ID), since the same device model gets reused across many different installations. The
Overview's <b>Add from Profile...</b> creates a new device straight from a profile.</p>
<p align="center"><img src="assets/profile.png" alt="The Profiles tab with Local profiles and the mbmap Library; Community controls are greyed out while under development." width="800"></p>
<p align="center"><i>Figure 36 - The Profiles tab; Community and Share to Community are greyed out while under development.</i></p>

<h3>Local profiles</h3>
<p><b>Create New Profile</b> opens a page-navigated dialog: <b>Profile Info</b> (Name,
Manufacturer, Type, Author), a <b>Tags</b> page where you check which of your currently
configured Tags to capture into the profile (<b>Select All</b> / <b>Select None</b>; tags of every
device are listed), and a <b>Datasheet</b> page - for a hand-made profile it reads "No datasheet
is recorded for this profile", while profiles from the mbmap Library list the documents they
were built from (see below). The
Address Table's current range is captured automatically. <b>Edit</b> reopens the same dialog
pre-filled with the profile's own saved contents - not just whatever happens to be live right
now - so editing a profile for a device you're not currently connected to doesn't wipe it out.
<b>Delete</b> removes a profile file permanently after confirming.</p>
<p>Double-clicking a profile card (or selecting it and pressing Enter) opens <b>View Profile</b>:
a read-only look at its Tags, each marked with a colored dot against your current live Tags
list - green means that tag is already there, red means it isn't, yellow (on a Tag Group header)
means the group is a mix of both. Check the ones you want and click
<b>Apply</b> to import them into your live Tags list - onto the device whose tab is open in Tags,
else the first device; a tag name already on that device is skipped; Apply doesn't close the dialog, so you can adjust the selection and
apply again, and the Address Table range is applied at the same time. Local profiles are stored
under your own Documents folder (<code>Documents/ModbusLens/Profiles</code>), one file per
profile, so they're easy to find, back up, or move by hand.</p>

<h3>Overlap warnings</h3>
<p>Before <b>Apply</b>, <b>Download</b>, saving an imported <b>.mbmap</b> file, or Overview's
<b>Add from Profile...</b>, ModbusLens checks the tags being imported or saved for intersections
within the same device and register area. If any exist, <b>Register Overlaps</b> lists the device,
area, address ranges and formats in <b>Details</b>. <b>Cancel</b> stops that action; <b>Continue</b>
proceeds deliberately. The check honors 0-based and 1-based addressing, each tag's Count and
multi-register formats. A raw register together with its declared bit fields is intentional and is
not flagged. Distinct byte/word-order formats covering exactly the same raw range are also
intentional alternatives; duplicate formats and unrelated overlapping types are still flagged.
This check is informational and never rejects a map by itself.</p>

<h3>The mbmap Library</h3>
<p>The <b>mbmap Library</b> mode browses the open <b>.mbmap</b> register-map library - maps of
real devices (meters, drives, PLCs) built from manufacturers' documents. It opens on a grid of
<b>manufacturer tiles</b>, each showing a name and how many maps it has ("Siemens (10)");
click one to drill into that manufacturer's maps (a bar at the top shows "Name (N)" with a
<b>Back</b> button), or type into the <b>search box</b>, which looks through every manufacturer
at once across vendor, model and description (placeholder: "Search vendor or model, e.g.
Janitza UMG 96"). The grid reflows to fit the window as it resizes, and a search that matches
nothing says so.</p>
<p>Double-clicking a map opens the standard profile preview dialog: <b>Apply</b>
imports its tags into your live Tags list (and its Address Table range), <b>Download</b> saves
it into your own Local profiles, and the two are independent - either, both, or neither. What
makes a library map more than a tag list is its <b>Datasheet</b> page: the documents the map
was built from, each with its title, version and date, a note on how the map was checked
against the manufacturer's manual, a clickable link with <b>Open datasheet</b> and
<b>Copy link</b> buttons, and the SHA-256 of the exact file used - so you can verify every
register meaning against the same document the map's author read. Downloaded maps show a
small <b>mbmap</b> badge on their Local card.</p>
<p>Numeric map import decodes per-register byte order (<code>_BSWAP</code>), word order
(<code>_SWAP</code>), and declared unsigned bit fields (<code>_BIT...</code>). Raw (Hex) and Bit
View keep the complete register value. A map's <code>scale_factor</code> references its named
exponent tag through the normal Engineering Value scaling path, including any fixed scale and
offset. String <code>parts</code>, general sentinel decoding, and bit-field write-back are not
implemented; bit-field formats reject writes rather than risking a whole-register overwrite.</p>

<h3>Community profiles (under development)</h3>
<p><b>Community is under development and currently disabled.</b> The <b>Community</b> and
<b>Share to Community</b> buttons are greyed out and show this explanation on hover. Browsing,
downloading, and sharing make no network requests. Use the <b>mbmap Library</b> or existing local
profiles instead. Profiles downloaded by older versions remain in <b>Local</b> and keep their
<b>Community</b> badge.</p>
"""),

    ("Raw Data", """
<h2>Raw Data</h2>
<p>One row per Modbus transaction - the untouched data behind every read and write, independent
of how a Tag or Address Table row happens to decode it. Useful when a decoded value looks wrong
and you want to see exactly what came back before ModbusLens interpreted it as U16, F32, or
anything else, and for spotting a device that's responding but slow.
<b>Ctrl+scroll wheel</b> over the table zooms its text size in and out.</p>
<p align="center"><img src="assets/raw_data.png" alt="The Raw Data tab: a filterable log of every request and reply with time, operation, value, raw hex, TX and RX bytes, status and latency, and the Frame Viewer below it decoding the selected frame field by field." width="800"></p>
<p align="center"><i>Figure 37 - The Raw Data tab: a filterable log of every request and reply with time, operation, value, raw hex, TX and RX bytes, status and latency, and the Frame Viewer below it decoding the selected frame field by field.</i></p>

<h3>Columns</h3>
<ul>
<li><b>Time</b> and <b>Operation</b> - when it happened and what it was (which Tag, Address
Table function, or Script command triggered it). Tags polling and writes, the Address Table and
Scripts are logged here; Trend, Scanner, Diagnostic Functions and the Unit ID sweep are not.</li>
<li><b>Device</b> (shown second, with two or more devices) - which device the request went to.</li>
<li><b>Value</b> - the raw register/coil result in decimal, or the error message if it failed.</li>
<li><b>Raw (Hex)</b> - the same result in hex (registers as <code>0xNNNN</code>, coils as
<code>1</code>/<code>0</code>) - blank for a failed transaction, since there's nothing to show.</li>
<li><b>TX Bytes</b> / <b>RX Bytes</b> - the literal bytes ModbusLens sent and received on the
wire for that exact transaction, captured straight from the connection itself. This is one level
more raw than the Value/Raw (Hex) columns - those show the register values after pymodbus has
already parsed the response; TX/RX Bytes show the full frame as bytes, including the function
code, address, byte count, and (for serial) the CRC/LRC. RX is blank if the request timed out
with no response at all.</li>
<li><b>Status</b> - <span style="color:#2E7D32;">Success</span> or
<span style="color:#C62828;">Failed</span>, color-coded the same way as the other logs.</li>
<li><b>Exception</b> - the decoded Modbus exception description (e.g. "Illegal Data Address")
when the device itself replied but refused the request. Left blank for a plain communications
failure (timeout, no response at all), so you can tell "the device rejected this" apart from
"nothing answered" at a glance instead of both just showing Failed. Hover over an Exception
cell for a tooltip with the exception's plain-English meaning and a short list of likely
causes (e.g. for Illegal Data Address: wrong start address, a 0/1-based addressing mismatch,
the wrong register space) - a starting point for what to check next, not just a name to go
look up.</li>
<li><b>Latency (ms)</b> - how long that specific request took round-trip. A device that's
technically working but degrading usually shows up here first, before it starts failing outright.</li>
</ul>

<h3>Filter</h3>
<p>The text box filters by whatever's in the Operation, Value, or Exception columns - a tag name
(e.g. <code>pump</code>), an address, a specific value, or part of an exception message. The
dropdown next to it narrows to <b>All</b>, <b>Success</b> or <b>Failed</b> rows, and with two or
more devices a <b>Device</b> dropdown ("All devices" or one device) shows only that device's
transactions. All of them apply live as you
type/select, and to new rows as they arrive - useful for watching one specific tag during a busy
poll, or isolating every failure to see if they cluster around one address.</p>

<h3>Show Statistics</h3>
<p>Opens "Modbus Communication Statistics" for this window (all devices together): total
requests, successful vs. failed counts, exception responses, which function codes were used, a
breakdown of exception codes and failure causes, average/min/max response times over the last
500 responses, and a <b>Devices</b> list showing whether each device is connected - counted across everything logged so far, not just what's currently visible in the
table, since old rows fall off after 1000. <b>Reset Statistics</b> zeroes the counters (Clear
Data and Clear All Logs don't). Useful for confirming a "slow" feeling is real and quantifying
it.</p>

<h3>Clear Data</h3>
<p>Empties the table (and the Frame Viewer panel below it) without affecting the connection or any
other tab. Do this before reproducing an intermittent issue so the table only contains the run you
care about.</p>

<h3>Export CSV</h3>
<p>Saves whatever rows are currently visible - i.e. respecting the text, status and device
filters - to a CSV file (the Device column comes last in the file).</p>

<h3>Right-click / Ctrl+C</h3>
<p>Right-click a row (or a multi-selection of rows) for <b>Copy Row(s) as Text</b> - every column,
tab-separated, ready to paste into a spreadsheet - or <b>Copy Row(s) as Hex Bytes (TX/RX)</b>,
which copies just the literal wire bytes without the decoded columns in the way. <b>Ctrl+C</b> does
the same as "Copy Row(s) as Text" on whatever's currently selected.</p>

<h3>Frame Viewer</h3>
<p>Below the table, decodes whichever transaction row is currently selected into its TX and RX
Modbus frames side by side - not just the register values, but the actual frame structure: the
MBAP header (Transaction ID, Protocol ID, Length, Unit ID) for TCP, or Unit ID plus CRC/LRC for
RTU/ASCII, then the function code, data bytes, and any exception code, plus the raw hex for both
directions along the bottom. Each row is decoded with the framing of the device it went to - so
an RTU-over-TCP gateway's traffic is shown as RTU frames, next to another device's Modbus TCP
frames.</p>
<p>Select a row by clicking it or by navigating with the arrow keys, Home/End, or Page Up/Page
Down - the Frame Viewer updates immediately either way, and the table scrolls to keep the selected
row visible even while new transactions keep arriving underneath you.</p>
<p>The <b>Hide Frame Viewer</b> button (next to Export CSV) collapses the panel so the table gets
the tab's full height when you just want to scan through transactions - click it again
(<b>Show Frame Viewer</b>) to bring it back; the last decoded frame is still there, not cleared.</p>
<p>Every part of the decoded frame can be selected and copied: right-click (or <b>Ctrl+C</b> on a
selection) either the TX or RX field table for <b>Copy Row(s)</b> - tab-separated, ready to paste
into a spreadsheet. The raw hex line along the bottom can be click-dragged to select and copied
directly (Ctrl+C or right-click) like any selectable text, for pasting straight into a hex viewer
or a bug report.</p>

<h3>Related topics</h3>
<p><b>Data Decoder</b> reinterprets raw register values as different types and byte orders;
<b>Addressing In Depth</b> explains which registers a frame is actually reading; and
<b>Troubleshooting</b> covers what it means when the frames show exceptions or timeouts instead
of data.</p>
"""),

    ("Trend", """
<h2>Trend</h2>
<p>Graphs up to 20 pens per page (up to 10 pages) over time, either following the live clock or
reviewing history. Useful
for spotting slow drift, verifying a control loop is actually responding, or capturing a transient
you can't watch a numeric table fast enough to catch.</p>
<p align="center"><img src="assets/trend.png" alt="The Trend tab with three pens, V1, V2 and V3 of METER 1: the trend controls and view range above, the live graph, and a table of each pen's current, minimum, maximum and average value." width="800"></p>
<p align="center"><i>Figure 38 - The Trend tab with three pens, V1, V2 and V3 of METER 1: the trend controls and view range above, the live graph, and a table of each pen's current, minimum, maximum and average value.</i></p>

<h3>Pages</h3>
<p>The tabs above the graph are <b>pages</b>, each its own graph with its own 20 pens - e.g. one
page per meter. <b>+</b> adds a page (up to 10); double-click a page tab, or right-click it, to
rename it; right-click to delete it (the last page can't be deleted; a page with pens asks
first). Every page keeps polling while the trend runs, so switching
pages shows full live history; the time window, zoom, scroll and Graph Properties are shared.
Record / Replay records the page shown when recording starts.</p>

<h3>Running</h3>
<p><b>Start Trend</b> / <b>Stop Trend</b> poll every pen at the <b>Interval</b> (200-60000 ms,
default 1000). Each pen reads from its own tag's device; a pen whose device is offline is
skipped, and the trend only stops ("Trend Stopped") when no device at all is connected. Pens are
added while the trend is stopped. Each pen keeps its latest 20,000 points.</p>

<h3>Pens</h3>
<p><b>Add Pen</b> opens the <b>Trend Pens</b> grid for the shown page: 20 slots (SCADA-style)
with the columns <b>On</b>, <b>Tag</b>, <b>Label</b>, <b>Index</b>, <b>Scale</b> and <b>Color</b>.
Enable the ones you want, click the &#8942; button in the Tag column to pick a tag from the
<b>Select Tag</b> popup, and set a color. With two or more devices the popup has a <b>Device</b>
filter and lists each tag as "V1 (METER 2)"; the legend then shows the device too. A pen's type,
address, count, and format all come from whichever tag you pick, not from separate fields here.
Only tags on Holding or Input Registers with a numeric (or Hex) format, and calculated tags (which plot their computed value), show up in that list - Coils,
Discrete Inputs, and the Bool format are left out, since a trend line is meant for continuously
varying values rather than on/off state. If you need to watch a digital point over time, add it
as a Tag and check its Read Value column instead. If none exist yet, the popup's tag list is just
empty - click its <b>Add Tag...</b> button to jump straight to the Tags tab and create one (this
closes the Trend Pens grid, since adding a tag needs the Tags tab visible). </p>
<ul>
<li><b>Label</b> - an optional legend name instead of the tag's name.</li>
<li><b>Index</b> (0-124) - which decoded value to plot from a multi-register tag (0 = the first).</li>
<li><b>Scale</b> - <b>Auto</b> (default) plots the tag's engineering value if it has scaling
enabled (see Tags Monitoring), else the raw value - turning scaling on or off for the tag changes
what the pen shows immediately; <b>Raw</b> always plots the raw decoded value; <b>Scaled</b>
always uses the scaling and plots nothing if there is none. Scaling applies at Index 0 only.</li>
</ul>

<h3>Navigating</h3>
<p>The <b>View Range</b> row sits above the graph: Time Window, From/To + Go, Auto Scroll, Zoom
In/Out, and <b>Hide Stats</b>, which collapses the Min/Max/Average table below the graph so the
graph gets the whole height (the table is otherwise only as tall as its pens need).</p>
<p>The <b>Auto Scroll</b> checkbox shows and
controls whether the view is following the live edge. While checked, it keeps advancing to
"now" as new data arrives. Scrolling the history bar away from its live end, zooming, or jumping
to a From/To range all uncheck it automatically and leave the view exactly where you put it,
however long the trend keeps running - new data doesn't interrupt you. Checking it again jumps
straight back to the live edge and resumes following; dragging the scrollbar all the way back to
its live end does the same. Everything plotted is just what's been collected in the current
session - there's no separate historical database to switch into.</p>
<p>The scrollbar just below the graph pans through everything collected so far, including while
the trend is actively running - drag it right to catch up to the newest data, or left to look back.
<b>Time Window</b> picks how much time is visible at once (1 min to 24 hours). <b>Zoom In/Out</b> halves or doubles
that span around wherever you're currently looking (between 5 seconds and 7 days). <b>From</b>/<b>To</b> plus <b>Go</b> jumps
straight to a specific range.</p>
<p>Hovering the mouse over the graph drops a crosshair line and updates the legend below each
pen's name with its value at that point in time, so you can read an exact number off the trace
without switching to CSV logging. The Min/Max/Average table below the graph updates to match the
hovered point too; move the mouse away and everything goes back to showing the current live
values.</p>

<h3>Graph Properties</h3>
<p>Set the X and Y axis titles, background/axis/grid colors, whether gridlines are shown, and
whether the Y axis auto-ranges to the data or uses a fixed Min/Max. Gridlines default to black;
change them here if you'd rather have something more subtle for a printed report.</p>

<h3>Record / Replay</h3>
<p>The <b>Record / Replay</b> button opens a separate window that captures a run of the trend and plays it back later, without touching the live graph. <b>Start Recording</b> notes the pens that are active on the page shown and then stores the samples the trend produces, so the trend must be running (<b>Start Trend</b>) for anything to be captured; with no active pens it refuses with "No Pens".</p>
<p><b>Retention</b> sets how many whole poll ticks a live recording keeps: 1-1,000,000 ticks, default 10,000. It can be changed only in idle mode, not during recording or replay. When the limit is reached, the oldest whole ticks are discarded and the status shows the retained and dropped counts. The Y-axis extrema are updated incrementally from the retained samples. Chart points are removed in bounded batches, so a visible series can temporarily hold more than the limit; the recording itself always contains exactly the retained whole ticks.</p>
<p>The same button becomes <b>Stop Recording</b>, and <b>Export...</b> saves the capture as a <code>.mltrend</code> file (see <b>Appendix I</b>). The export contains only retained ticks, plus <code>retention_limit</code>, <code>dropped_ticks</code> and <code>dropped_samples</code> metadata; discarded samples are explicitly not included. These fields are optional when loading, so older recordings remain valid. Stop, load and export messages report when data was dropped.</p>
<p><b>Load Replay</b> opens a saved file in the same window, drawn at its original recording time so it can never be mistaken for live data; <b>Play</b>, the scrub bar and the <b>Speed</b> box (1x, 2x, 4x, 8x) move through it. A file with no pens or no samples is refused as "Empty Recording".</p>

<h3>Logging and printing</h3>
<p><b>Log to CSV</b> appends a timestamped row per pen on every poll tick (with several pages,
the pen name is prefixed with its page). <b>Print</b> saves the
current graph view as a PNG image or a PDF document - useful for attaching evidence of a fault
condition to a service report.</p>

<h3>Detach</h3>
<p><b>Detach</b> pops the whole Trend view out into its own resizable, maximizable window that
stays on top of the main window, so you can watch it while working in another tab (Tags,
Script, ...) instead of switching back and forth. The Trend tab itself shows a red X while
detached, as a reminder that the real view has moved. Click <b>Fixed</b> at
the bottom of the floating window (or just close it) to dock the view back into its tab.</p>

<h3>Related topics</h3>
<p><b>Tags Monitoring</b> is where tags are defined, polled, and written - the Trend view plots
exactly what that tab is reading. <b>Troubleshooting</b> covers flat lines and ERROR tags, and
<b>Files and Folders</b> explains where the CSV exports from this tab are saved.</p>
"""),

    ("Server Mode", """
<h2>Server Mode</h2>
<p>The Server tab makes ModbusLens act as a Modbus TCP <b>slave</b> device instead of a client -
useful for testing your own SCADA/PLC program against a fake device, without needing real
hardware on hand, or for validating a Script or Tag configuration before pointing it at
production equipment.</p>
<p align="center"><img src="assets/server.png" alt="The Server tab running in Simulate mode and listening on 127.0.0.1:5020 (Unit 1). The Data Space View lists the register addresses and values the server holds; Gateway mode instead forwards requests to a downstream serial device." width="800"></p>
<p align="center"><i>Figure 39 - The Server tab running in Simulate mode and listening on 127.0.0.1:5020 (Unit 1). The Data Space View lists the register addresses and values the server holds; Gateway mode instead forwards requests to a downstream serial device.</i></p>

<h3>Starting the server</h3>
<ol>
<li>Pick the <b>Mode</b>: <b>Simulate</b> (default) or <b>Gateway</b> (see below).</li>
<li>Set <b>Server Address</b> (default <code>127.0.0.1</code>, loopback only), <b>Port</b> (default <b>5020</b>, 1-65535), and <b>Unit ID</b> (default 1). The server
only answers requests for that one Unit ID.</li>
<li>Click <b>Start Server</b>. Mode and these settings are locked while it runs.</li>
</ol>
<p>Choosing a non-loopback address requires explicit confirmation. Modbus TCP has no
authentication, so expose the server only on a trusted network or through a properly secured VPN.</p>
<p>Once running, pick a <b>Data Space</b> (Coils, Discrete Inputs, Holding Registers, or Input
Registers), set a Start Address (0-999) and Count (1-200, default 20), and click <b>Load</b> to
view that range - each data space has 1000 addresses (0-999). Changing the Data Space reloads by
itself, and the table refreshes every half second (skipping a cell you're editing).</p>

<h3>Editing values</h3>
<p>Double-click a Value cell to set it directly, as if you were the field device generating
that reading. Any Modbus master that connects to this server sees the same value. Coils and
Holding Registers are also writable by a remote master; Discrete Inputs and Input Registers are
read-only from the network side (as in real Modbus), but you can still set them yourself from
the GUI to simulate a live sensor. A coil/discrete input cell takes <code>1</code>,
<code>true</code> or <code>on</code> (anything else is 0); a register cell takes a whole number,
kept to 16 bits.</p>

<h3>One server at a time</h3>
<p>Only one Server tab can be running at once, across every open window. ModbusLens builds the
simulator on <a href="https://github.com/pymodbus-dev/pymodbus">pymodbus</a>'s
<code>ModbusSimulatorContext</code>/<code>ModbusServerContext</code> for the datastore and its
<code>StartTcpServer</code> helper to run the listener. <code>StartTcpServer</code> spins up its
own asyncio event loop in the thread that calls it and is meant to run one instance per process -
it isn't designed to have two independent listeners active at the same time. ModbusLens runs it in
a background thread and tracks the single active instance itself; starting a second one while
another is running shows a <b>Server Already Running</b> message. Stop the first one to free it up.</p>

<h3>Connecting to your own server</h3>
<p>Add a device on the Overview pointing at <code>127.0.0.1</code> (or your machine's LAN IP)
on the server's port - remember the server defaults to <b>5020</b> while a new device defaults to
502, so change one of them - with the server's Unit ID, and connect it. You then have a complete
self-contained loop for testing Tags, Trend, or a Script with zero risk to real equipment, all in
one window. (A Script can also skip the network and talk to the server directly with Target
<b>Server (Local)</b>.)</p>

<h3>Gateway mode</h3>
<p>Switch <b>Mode</b> to <b>Gateway</b> to turn the Server tab from a simulator into a real
TCP-to-serial bridge: instead of answering from a local, manually-set datastore, every request
that arrives over TCP is relayed to a real downstream serial (RTU/ASCII) device, and the device's
actual response is returned - the same Unit ID is used on both sides, as a transparent
passthrough. This can make a serial-only device (an old PLC, energy meter, VFD, ...) reachable
by other Modbus TCP clients when you explicitly expose it on a trusted network.</p>
<p>Fill in the <b>Downstream Serial Device</b> group (COM Port, Baud, Parity, Stop Bits, Byte
Size, Framing - defaults 19200, None, 1, 8, RTU) the same way you would in a device's
Connection Settings, then <b>Start Server</b> as usual. Reads use function codes 1, 2, 3 and 4.
Writes (5, 6, 15 and 16) are blocked with Illegal Function unless <b>Allow downstream writes</b>
is explicitly checked. Requests are relayed only for the server's Unit ID - one gateway relays
to one downstream unit. The COM Port box also accepts a pyserial URL such as <code>socket://192.168.1.254:4196</code> for a device behind a transparent serial-to-Ethernet converter (raw RTU over TCP) - baud/parity are then set on the converter itself, not here. The <b>Gateway Activity</b> table replaces Data Space View while running,
logging every relayed request live: time, direction, function, address, and result - including a
real device exception (e.g. Illegal Data Address) passed straight through, or, if the downstream
device doesn't respond or the serial connection itself is down, the standard Modbus gateway
exception codes (<b>Gateway Path Unavailable</b> / <b>Gateway Target Device Failed to
Respond</b>). The table keeps the last 500 rows; <b>Clear Log</b> empties it.</p>
<p>Like every other feature in ModbusLens, Gateway mode only runs while the app itself stays
open - closing the window, or the PC sleeping or restarting, stops it. It's an interactive bridge
for testing, commissioning, or temporarily sharing access to a device, not an unattended 24/7
production gateway (which would need to run headless, auto-restart, and survive indefinitely
without a GUI open - a different kind of tool than ModbusLens is today).</p>

<h3>Related topics</h3>
<p><b>Quick Start: Your First Conversation</b> shows the client side of a first connection;
<b>Connecting to a Device</b> covers pointing ModbusLens's own tabs at this server as a client;
and <b>Troubleshooting</b> explains the "Server Already Running" message.</p>
"""),

    ("Scripting", """
<h2>Scripting</h2>
<p>The Script tab runs small test sequences against a device using a purpose-built
command language - not a general-purpose one, just enough to write values, wait, read them back,
and repeat. It's meant for repeatable acceptance tests, burn-in sequences, and quick automated
checks you'd otherwise click through by hand every time.</p>
<p align="center"><img src="assets/script-tab.png" alt="The Script tab: the editor with a pump-station demo script, the Compile, Run and Stop controls, the Variables and Assertion Results panels with a PASS or FAIL for each assertion, and the log pane." width="800"></p>
<p align="center"><i>Figure 40 - The Script tab: the editor with a pump-station demo script, the Compile, Run and Stop controls, the Variables and Assertion Results panels with a PASS or FAIL for each assertion, and the log pane.</i></p>

<h3>Commands</h3>
<table cellspacing="6">
<tr><td><code>WRITE COIL &lt;addr&gt; = ON|OFF</code></td><td>Write a coil.</td></tr>
<tr><td><code>WRITE HR &lt;addr&gt; = &lt;expr&gt;</code></td><td>Write a holding register.</td></tr>
<tr><td><code>WRITE &lt;tag name&gt; = &lt;expr&gt;</code></td><td>Write to whatever type/address that tag is configured for.</td></tr>
<tr><td><code>READ COIL|DI|HR|IR &lt;addr&gt;</code></td><td>Read a value and log it.</td></tr>
<tr><td><code>READ &lt;tag name&gt;</code></td><td>Same, by tag name instead of type/address.</td></tr>
<tr><td><code>DEVICE &lt;device name&gt;</code></td><td>Send the following commands to that device
(name as on the Overview, any case, spaces allowed, quotes optional). A script starts on the
device picked in the Script tab's <b>Device</b> dropdown. Client Connection target only. Add
Tag/Insert Tag add this line for you when the tag is on another device than the one in effect at
the cursor.</td></tr>
<tr><td><code>LET &lt;name&gt; = &lt;expr&gt;</code></td><td>Assign a variable.</td></tr>
<tr><td><code>LOG &lt;expr&gt;</code></td><td>Print text/numbers to the console.</td></tr>
<tr><td><code>WAIT &lt;expr, ms&gt;</code></td><td>Pause without freezing the UI.</td></tr>
<tr><td><code>REPEAT &lt;expr&gt; ... END</code></td><td>Loop a block of commands a fixed number of times.</td></tr>
<tr><td><code>REPEAT UNTIL &lt;expr&gt; &lt;op&gt; &lt;expr&gt; ... END</code></td>
<td>Loop until a condition becomes true, checked before each pass.</td></tr>
<tr><td><code>IF &lt;expr&gt; &lt;op&gt; &lt;expr&gt; THEN &lt;command&gt;</code></td>
<td>Run one command conditionally. op is <code>== != &gt; &lt; &gt;= &lt;=</code>.</td></tr>
<tr><td><code>ASSERT &lt;expr&gt; &lt;op&gt; &lt;expr&gt;</code></td>
<td>Check a condition and record PASS/FAIL in the Results panel. A FAIL is logged and
recorded but does <b>not</b> stop the script - it's a check, not a stop condition. A
genuine error while evaluating it (e.g. a failed read) still stops the script, same as
any other command.</td></tr>
</table>
<p align="center"><i>Table 18 - Script command reference.</i></p>

<h3>Syntax basics</h3>
<ul>
<li>Lines starting with <code>#</code> or <code>//</code> are comments; blank lines are ignored.</li>
<li>Commands are case-insensitive. Numbers can be decimal (<code>12</code>, <code>1.5</code>,
<code>-3</code>) or hex (<code>0x1F</code>); addresses too.</li>
<li>Addresses in a script are always raw 0-based protocol offsets (<code>HR 0</code> is the first
holding register, 40001 in 1-based terms), whatever the Tags tab's 0-Based setting.</li>
<li>A coil value in <code>WRITE</code> is <code>ON</code>/<code>OFF</code>, <code>1</code>/<code>0</code>
or <code>TRUE</code>/<code>FALSE</code>. Inside expressions and comparisons use <code>1</code>/<code>0</code>
(<code>ON</code> there would be read as a name).</li>
<li>A register WRITE sends a whole 16-bit number: decimals are truncated and negatives wrap
(<code>-1</code> is written as 65535).</li>
<li><code>IF ... THEN</code> runs one command, which can't be REPEAT, END or another IF.</li>
</ul>

<h3>Expressions</h3>
<p>An expression can mix numbers, <code>"strings"</code>, variables, parentheses, and
<code>+ - * /</code> (<code>/</code> gives a decimal result). Writing a bare <code>HR 0</code> inside an expression reads that register
inline (shorthand for <code>READ HR 0</code>); a bare tag name works the same way (e.g.
<code>LET x = Boiler_Temp + 1</code> does a fresh read of the Boiler_Temp tag). A tag reads the way
the Tags tab shows it: its Count registers decoded with its Format (F32, a <code>_SWAP</code> word
order, ...), and its Engineering Value if scaling is on - so <code>LET v = V1</code> on an F32 meter
tag gives the voltage, not a raw word. <code>READ &lt;tag&gt;</code> logs that value, and
<code>WRITE &lt;tag&gt; = &lt;expr&gt;</code> on a multi-register tag encodes the value with the tag's
Format and writes all its registers at once. The tag's Address is converted with the Tags tab's
0-/1-based setting, so it hits the same register the Tags tab does. Tag names
are case-sensitive; with several devices, the current device's tag of that name is used (else the
first one found on any device); <code>[DEVICE NAME].TAG</code> picks a tag on a specific device. A tag
is always read from and written to its own device, wherever the script currently points. A
calculated tag gives its latest computed value (Tags monitoring must be running). A tag name is only tried if
the name isn't already a variable you've assigned with <code>LET</code> - a LET variable always
takes priority over a tag of the same name. <code>+</code> also concatenates text
with numbers, so <code>LOG "value is " + x</code> works as expected. Types: COIL, DI (Discrete
Input), HR (Holding Register), IR (Input Register).</p>

<h3>Compile and Run</h3>
<p><b>Compile</b> checks the script's syntax without touching the device - use it to catch typos
before running anything. <b>Run</b> executes the script step by step; because it can write to a
live device, Run on a Client Connection target shows a warning first (with a "Don't remind me
again" option, which is remembered even if you then Cancel) reminding you to be careful on
in-service equipment. <b>Stop</b> halts a running script at any point. <b>Open...</b> and
<b>Save...</b> load and save scripts (<code>.mls</code> or <code>.txt</code>), and <b>Clear
Console</b> empties the console (which keeps the last 5000 lines and is also copied to System Logs
with a <code>[Script]</code> prefix). Every script READ/WRITE also appears in the Raw Data tab as
"Script READ/WRITE &lt;type&gt; &lt;addr&gt;" with its device, and joins the same busy-range
safety interlock as Tags - a clash logs "... SKIPPED -- safety interlock: range busy".</p>

<h3>Target and Device</h3>
<p>The <b>Target</b> dropdown picks whether the script talks to a real device
(<b>Client Connection</b>) or to ModbusLens's own Server tab (<b>Server (Local)</b>), so you can
dry-run a sequence safely with no real device attached - start a server in Simulate mode, switch
the script to Server (Local), and run it exactly as it would run against the real thing. A Server
(Local) script can write all four types (it's simulating the device itself), uses the server's
0-999 addresses, and doesn't work while the Server tab is in Gateway mode.</p>
<p>With two or more devices, a <b>Device</b> dropdown next to Target picks which device a Client
Connection script starts on - it's hidden entirely while Target is Server (Local), since there's
no device to pick in that mode; a <code>DEVICE</code> line switches device mid-script, so one
script can work with several meters. The device must be connected to Run.</p>

<h3>Variables panel</h3>
<p>The panel on the right lists every variable your script assigns with <code>LET</code>, updating
live as the script runs - no need to sprinkle <code>LOG</code> lines everywhere just to see what a
variable currently holds. It populates as soon as you <b>Compile</b> (values blank until the script
actually runs), keeps updating on every step while running, and holds the last values after the
script finishes or is stopped, so you can still read them afterward.</p>

<h3>Assertion Results panel</h3>
<p>Below the Variables panel, this table logs every <code>ASSERT</code> outcome as the script
runs: the assertion text, a color-coded <b>PASS</b>/<b>FAIL</b>/<b>ERROR</b> status, and the actual
values compared. Unlike a failed read or write, a failed assertion doesn't stop the script - so a
single run can report every check's outcome, not just the first failure - which makes
<code>ASSERT</code> the right tool for a repeatable acceptance test where you want a full pass/fail
summary at the end. It's cleared each time you Compile or Run.</p>

<h3>Other tools in the editor</h3>
<ul>
<li><b>Add Tag</b> - opens a popup listing every tag on the Tags tab (any type, not just analog),
and picking one drops its name straight into the script at the cursor. If the tag you need doesn't
exist yet, the popup's own <b>Add Tag...</b> button jumps to the Tags tab with a new, blank row
ready to name and configure.</li>
<li><b>Insert Tag</b> - the right-click menu shortcut for the same thing: drops a tag's name
straight into the script at the cursor, so you don't have to remember or retype it - the script
then resolves it against whatever that tag is currently configured as (see WRITE/READ above), so
editing the tag later doesn't require touching the script.</li>
<li><b>CPU usage indicator</b> - shows live system CPU load ("CPU: --" if it can't be measured),
useful for spotting a runaway loop that's spinning the interpreter faster than intended.</li>
<li>With several devices, the tag popup has a <b>Device</b> filter and shows each tag's device.</li>
</ul>

<h3>Sample Scripts</h3>
<p>A few complete, working examples to adapt - copy one into the editor, adjust the addresses for
your device, and Compile before Run.</p>

<h4>1. Basic write/read/log sequence</h4>
<pre>LET x = HR 0 + 10
WRITE HR 1 = x
WAIT 500
LOG "HR1 is now " + x
IF HR 1 &gt;= 100 THEN LOG "over threshold"</pre>
<p>Reads holding register 0, adds 10, writes the result to register 1, waits half a second for
the device to settle, then logs and checks it against a threshold.</p>

<h4>2. Toggle a coil N times (blink test)</h4>
<pre>REPEAT 5
    WRITE COIL 0 = ON
    WAIT 250
    WRITE COIL 0 = OFF
    WAIT 250
END
LOG "Blink test complete"</pre>
<p>Good for a quick relay/output wiring check - watch the physical output or an LED toggle five
times, half a second per cycle.</p>

<h4>3. Poll a register until it reaches a target value</h4>
<pre>LET attempts = 0
REPEAT 60
    LET attempts = attempts + 1
    IF HR 2 &gt;= 500 THEN LOG "Target reached after " + attempts + " checks"
    WAIT 1000
END
LOG "Done polling"</pre>
<p>Checks holding register 2 once a second for up to a minute - useful for waiting on a startup
sequence, a warm-up temperature, or any value that changes slowly on its own. Plain
<code>REPEAT</code> doesn't have a break/exit, so this always runs the full 60 checks even after
the target is reached; it's a bounded polling window with a built-in timeout. See the next example
for a version that stops the instant the condition is met.</p>

<h4>4. Wait until a value is reached, no fixed check count</h4>
<pre>REPEAT UNTIL HR 2 &gt;= 500
    WAIT 1000
END
LOG "Target reached"</pre>
<p>Same idea as the previous example, but stops the moment holding register 2 hits 500 instead of
always running a fixed number of checks - and if it's already &gt;= 500 before the loop starts, the
body never runs at all (the condition is checked before each pass). If the condition never becomes
true, this stops on its own with a clear error after a very large number of iterations rather than
hanging forever - see Limits below.</p>

<h4>5. Ramp a setpoint up gradually</h4>
<pre>LET setpoint = HR 10
REPEAT 10
    LET setpoint = setpoint + 5
    WRITE HR 10 = setpoint
    LOG "Setpoint now " + setpoint
    WAIT 2000
END</pre>
<p>Steps a holding register up by 5 every 2 seconds instead of jumping straight to a final value -
useful for equipment that shouldn't see a large setpoint change all at once.</p>

<h4>6. Read several points and log them together</h4>
<pre>LET temp = HR 0
LET pressure = HR 1
LET running = COIL 0
LOG "Temp=" + temp + " Pressure=" + pressure + " Running=" + running</pre>
<p>A one-shot snapshot across mixed types (registers and a coil) in a single readable log line -
handy at the start or end of a longer script to record a baseline.</p>

<h4>7. Conditional checks with IF</h4>
<pre>LET temp = HR 0
IF temp &gt; 90 THEN LOG "WARNING: temperature high (" + temp + ")"
IF temp &lt; 10 THEN LOG "WARNING: temperature low (" + temp + ")"
IF temp == 0 THEN LOG "Sensor may be disconnected"
IF COIL 0 != 1 THEN WRITE COIL 1 = ON</pre>
<p>Each <code>IF</code> only runs <i>one</i> command when its condition is true, and there's no
ELSE - that's why this reads as a sequence of independent checks rather than a single branching
block. The last line shows an IF driving a WRITE instead of a LOG: turn on coil 1 (e.g. an alarm
lamp) whenever coil 0 (e.g. "running") isn't set. Valid comparisons are
<code>== != &gt; &lt; &gt;= &lt;=</code>, and either side can be a register/coil read, a
variable, or a literal number.</p>

<h4>8. The same thing, by tag name instead of type/address</h4>
<pre>IF Boiler_Temp &gt; 90 THEN LOG "WARNING: temperature high (" + Boiler_Temp + ")"
WRITE Pump_Enable = ON</pre>
<p>Assumes a <code>Boiler_Temp</code> (Holding/Input Register) and <code>Pump_Enable</code>
(Coil) tag already exist on the Tags tab - use <b>Insert Tag</b> to drop the name in without
retyping it. Reads and writes the tag with its own Format and scaling, and stays correct if
that tag's address ever changes, since the script only cares about the name.</p>

<h4>9. Two meters in one script</h4>
<pre>DEVICE METER 1
LET a = HR 1699
DEVICE METER 2
LET b = HR 1699
LOG "Raw V1 word: meter 1=" + a + " meter 2=" + b</pre>
<p>Reads the same register from two devices on one gateway by switching with <code>DEVICE</code>.</p>

<h4>10. Acceptance test with ASSERT</h4>
<pre>WRITE HR 0 = 100
WAIT 200
ASSERT HR 0 == 100
ASSERT COIL 0 == 1
LOG "Acceptance test complete - see Results panel"</pre>
<p>Writes a value, then checks it and a coil's state landed as expected. Both checks are recorded
in the Results panel with PASS/FAIL - a FAIL doesn't abort the script, so every assertion below it
still runs and reports, giving you a complete pass/fail summary in one run.</p>

<h3>Limits</h3>
<p>To keep a typo from hanging the app or running forever: a script can have at most 5000
instructions, a REPEAT count at most 1,000,000 (<code>REPEAT UNTIL</code> shares that iteration
cap - if the condition never becomes true, it stops with an error instead of looping forever), a
WAIT at most 86,400,000 ms (24 hours), and expressions at most 100 levels of nesting; WAIT and
REPEAT values can't be negative. A loop with no WAIT runs up to 200 instructions at a time, then
hands control back to the interface for at least 20ms before continuing - so it never freezes the
app, but a WAIT-less write loop still sends bursts of writes; put a WAIT in any loop that talks to
a real device. See <b>Troubleshooting</b> for what the
common error messages mean.</p>
"""),

    ("Scanner", """
<h2>Scanner</h2>
<p>Auto-discovers which addresses respond on a device - useful when you don't have a register map
yet. Works the same way over TCP or serial. With two or more devices, the <b>Device</b> dropdown
picks which device to scan; the line next to it shows "Target: &lt;target&gt; (Unit N)", or that
the device isn't connected yet.</p>
<p align="center"><img src="assets/scanner-grid.png" alt="The Scanner tab after a sweep of holding registers 1700 to 2000: a colour-coded grid with one cell per address. Green responded, red did not respond and yellow timed out, so the result is inconclusive." width="800"></p>
<p align="center"><i>Figure 41 - The Scanner tab after a sweep of holding registers 1700 to 2000: a colour-coded grid with one cell per address. Green responded, red did not respond and yellow timed out, so the result is inconclusive.</i></p>

<p>Pick a <b>Function</b> (Coils/Discrete Inputs/Holding/Input Registers; default Holding
Registers), a <b>Start</b>/<b>End</b> address (raw 0-based offsets, 0-65535; default 0-999) and a
<b>Probe timeout</b> (50-5000 ms, default 300), then <b>Start Scan</b>; <b>Stop</b> ends it early
and <b>Clear Results</b> empties the grid and its page tabs. Rather than checking one address at a
time, it probes the largest block the function allows first (125 registers or 2000 coils/inputs,
with a short pause between probes) - a clean read means every address in that block responds. If a
block doesn't fully respond, it's split in half and each half is probed again, narrowing down
until it knows exactly which individual addresses do and don't respond. This is far fewer requests
than a naive one-by-one sweep whenever most of a range is contiguous, which is the common case for
a real device's register map.</p>
<p>Results show as a color-coded grid, one cell per address, labeled with its actual address:
<b>light green</b> once that address is confirmed to respond, <b>light red</b> once it's confirmed
not to, <b>amber</b> if it timed out with no response at all even after narrowing all the way down
to that one address (inconclusive - not a confirmed answer either way, just try scanning it again)
- cells stay neutral until the scan actually reaches them. A legend above the grid spells out what
each color means, and its swatches update to match whenever Colorblind-friendly colors is toggled.
A range too large for one screen splits into page tabs along the bottom, Excel-sheet style, each
labeled with its own address range (e.g. "1700-1909", "1910-2000"); switching tabs keeps showing
whatever's already been resolved, so flipping back to an earlier page doesn't lose anything.
<b>Text size (px)</b> scales the grid's cells and text together for readability, and
<b>Colorblind-friendly colors</b> swaps the green/red palette for a blue/orange one that's
distinguishable under color vision deficiency - the amber "timeout" color becomes plain gray in
that mode instead, so it stays distinct from the palette's own orange.</p>
<p>A device that returns <b>Illegal Function</b> for the whole range stops the scan immediately,
since every address would fail the same way - try a different Function instead. A genuine timeout
with no response at all is treated like any other inconclusive block, though: it's narrowed down
the same way a device-exception reply is, and only marked amber at the single address level once
narrowing can't get a clean answer - the rest of the range keeps scanning rather than the whole
scan stopping, since one bad reply (common on a flaky link, especially one shared with another
Modbus master) doesn't mean the device itself is gone. Only a real dropped connection stops the
scan early; addresses it never reached stay neutral in the grid. Scan start/stop, the final summary
(responding addresses as merged ranges, plus how many came back inconclusive) and any error all go
to <b>Diagnostics &gt; System Logs</b>, not a box inside the Scanner tab itself.</p>
<p>Reuses the device's existing connection rather than opening a second one. So nothing else
polls while a scan is in progress, starting one stops Tags monitoring (for every device) and
Address Table Live Monitoring - restart them yourself afterwards - and pauses Trend polling and
the auto-reconnect watchdog, which resume when the scan ends. A scan is refused while a Script is
running ("stop it before starting a scan").</p>
<p>A shorter <b>Probe timeout</b> makes a scan faster but can misreport a slow-but-valid address
as not-responding, especially over a serial connection where every probe is one real bus
round-trip. If a scan seems to be missing an address you know exists, try a longer timeout.</p>
<p>Don't know the serial connection parameters (baud rate, parity, stop bits) for a device in
the first place? See <b>Serial Discovery</b>.</p>

<h3>Create Tags From Scan</h3>
<p>Once a scan finds responding addresses, <b>Create Tags...</b> opens a dialog listing the
merged ranges found - check the ones you want and click <b>Create Tags</b> to generate one new
row per individual address in the Tags tab, saving you from adding them one at a time by hand.
Each generated tag is named with the classic 5-digit Modicon convention (type digit plus a
4-digit 1-based address, e.g. <code>HR_40001</code> for a Holding Register, <code>COIL_00001</code>
for a Coil) so it stays addressable and unambiguous even without a real register map. An address
that already has a tag of that type on that device is skipped rather than creating a duplicate.
The tags are created on the device that was scanned, with the Function that was scanned, and use
the Tags tab's 0-/1-based setting for their Address; the Tags tab opens afterwards.</p>
<h3>Exporting Results</h3>
<p><b>Export CSV...</b> (next to Create Tags...) saves what the last scan resolved to a CSV file you
can open in Excel: one row per address, with the Device, Unit ID, Function, Protocol Address (the
raw 0-based offset), Tag Address (the same address in the Tags tab's 0-/1-based setting) and a
Status of Responds, No response, or Timeout (inconclusive). It is enabled once a scan has finished
or been stopped - an address a stopped scan never reached is left out - and greyed out again by
<b>Clear Results</b> or a new scan. Find Devices and Serial Discovery have the same button for their
list of found devices.</p>

<h3>Related topics</h3>
<p><b>Addressing In Depth</b> explains the difference between the Protocol Address column here
and the Tag Address column; <b>Connecting to a Device</b> covers the connection settings the
scan uses; and <b>Tags Monitoring</b> is where tags created from the scan can be watched
continuously.</p>
"""),

    ("Serial Discovery", """
<h2>Serial Discovery</h2>
<p><b>Diagnostics &gt; Serial Discovery</b> sweeps common baud rate/parity/stop-bit/Unit ID
combinations against a COM port to find which one a serial device actually speaks, for when its
settings aren't documented. The same sweep is also available in <b>Diagnostics &gt; Find
Devices</b> (Transport: Serial (Parameter Sweep)), which the <b>Find Devices...</b> button in a
device's Connection Settings (Serial) opens.</p>
<p align="center"><img src="assets/serial_discovery.png" alt="The Find Devices dialog in Serial (Parameter Sweep) mode. It tried the serial settings against the chosen COM port and lists the four combinations the device answered; Apply to Connection Settings copies the selected row." width="800"></p>
<p align="center"><i>Figure 42 - The Find Devices dialog in Serial (Parameter Sweep) mode. It tried the serial settings against the chosen COM port and lists the four combinations the device answered; Apply to Connection Settings copies the selected row.</i></p>
<p>Pick the <b>COM Port</b> and <b>Framing</b> (RTU/ASCII), a <b>Start</b>/<b>End Unit ID</b>
range (0-255) to also try, and a <b>Per-trial timeout</b> (50-2000 ms, default 200), then
<b>Start Scan</b>. It tries every combination of 8 common baud rates,
3 parity settings, 2 stop-bit settings, and each Unit ID in the range - byte size is fixed at
8, the near-universal default - opening a short-lived connection for each combination and
sending one Holding Register read. Any reply, including a Modbus exception response, counts as
a match, since that still proves the framing decoded correctly; a garbled response from a
mismatched baud rate won't parse as a valid Modbus frame at all.</p>
<p><b>A match isn't always unique.</b> Stop bits (and occasionally parity) are framing bits, not
data - many UART/USB-serial adapters only check for <i>at least</i> one high bit-time before the
next start bit, so a receiver set for 1 stop bit is easily satisfied by a sender actually using 2,
and vice versa. It's normal to see the same baud/parity/Unit ID reported as a match at both stop-bit
settings. When that happens, prefer whatever the device's own documentation or configuration
screen actually says over guessing from the scan alone - the scan proves "a read got a response,"
not "these are the device's exact settings."</p>
<p>Matches are listed under "Matches found (select one, then Apply)". Select one and click
<b>Apply to Device...</b> (or double-click it) to open Connection Settings pre-filled with
it - for the device you pick, if there are several - then <b>Save Settings</b>. The dialog doesn't
block the main window; closing it stops the scan. <b>Export CSV...</b> saves every match found
so far (Port, Baud Rate, Parity, Stop Bits, Framing, Unit ID) to a file.</p>
<p>This doesn't reuse the app's shared connection - it opens its own for each combination,
since testing a physical serial setting means actually reopening the port with it. That also
means the port needs to be free: if a connected device in this window uses the port, the scan
refuses to start ("... is in use by a connected device -- disconnect it first"); also close any
other program (Modbus Poll, a terminal, another ModbusLens window) that
might have it open. If the port can't be opened at all, the scan stops immediately with that
message rather than repeating the same failure for every remaining combination.</p>
<p>Keep the Unit ID range narrow (it defaults to just 1) unless you actually need it wider -
each additional Unit ID multiplies the total combination count by 48.</p>

"""),

    ("Diagnostic Functions", """
<h2>Diagnostic Functions</h2>
<p><b>Diagnostics &gt; Modbus Diagnostic Functions</b> reaches the Modbus function codes beyond
basic reads/writes - niche next to everyday polling, but a real gap for compliance and interop
testing. With two or more devices, pick the <b>Device</b> at the top first. Then pick a function
from the dropdown, fill in the couple of parameters it needs (most need none at all), and
<b>Run</b>. The result - or "Failed: ..." with the device's error - shows in the box below and
is also written to System Logs. Hex fields accept spaces, commas and <code>0x</code>.</p>
<p align="center"><img src="assets/diagnostic-functions.png" alt="The Diagnostic Functions dialog after running Loopback / Query Data (FC 08-00) with the message 1234 against Sim PLC: the Result box shows the bytes echoed back, 12 34." width="800"></p>
<p align="center"><i>Figure 43 - The Diagnostic Functions dialog after running Loopback / Query Data (FC 08-00) with the message 1234 against Sim PLC: the Result box shows the bytes echoed back, 12 34.</i></p>
<ul>
<li><b>Read Exception Status (FC07)</b> - an 8-bit vendor-specific status byte, a lightweight
"is anything wrong" poll some devices support without a full register read.</li>
<li><b>Diagnostics: Loopback / Query Data (FC08-00)</b> - sends bytes you type in <b>Message
(hex)</b> (default <code>1234</code>) and expects the device to echo them back unchanged - a pure comms sanity
check that never touches a real register.</li>
<li><b>Diagnostics: Restart Communications (FC08-01)</b> - asks the device to reinitialize its comm
port; <b>Clear event log/counters too</b> (ticked by default) also clears its event log.</li>
<li><b>Diagnostics: Read Diagnostic Register (FC08-02)</b> - device-specific status bits (e.g.
listen-only mode); the meaning beyond the raw bits is vendor-defined.</li>
<li><b>Diagnostics: Clear Counters (FC08-0A)</b> - clears the device's own diagnostic counters and
register.</li>
<li><b>Get Comm Event Counter (FC11)</b> / <b>Get Comm Event Log (FC12)</b> - a free-running
counter the device bumps on every completed transaction, plus (for the Log) a short history of
recent bus events and a ready/busy status flag.</li>
<li><b>Report Server ID (FC17)</b> - a vendor-defined identifier string plus a run/stop
indicator, historically called "Report Slave ID."</li>
<li><b>Read File Record (FC20)</b> / <b>Write File Record (FC21)</b> - reads or writes records in
the device's file storage, a second address space separate from registers/coils, mostly seen on
energy meters and similar data loggers. Specify the <b>File Number</b> (default 4), <b>Record
Number</b>, and (for a read) the <b>Register Count</b> (1-120), or (for a write) the <b>Data
(hex)</b> (default <code>0001 0002</code>).</li>
<li><b>Mask Write Register (FC22)</b> - sets a register to
<code>(current_value AND and_mask) OR (or_mask AND NOT and_mask)</code> atomically on the device,
so changing a few bits doesn't race against another master's write to the same register between a
plain read and write. Enter the <b>Address</b>, <b>AND Mask (hex)</b> (default FFFF) and <b>OR Mask
(hex)</b> (default 0000).</li>
<li><b>Read FIFO Queue (FC24)</b> - reads a FIFO queue's current contents (without removing them)
from a pointer register, for devices that buffer captured values faster than a master polls
them.</li>
<li><b>Read Device Information (FC43)</b> - vendor name/product code/version and similar text
objects, a standardized alternative to a vendor-specific register for "what device am I talking
to." <b>Read Code</b> selects Basic, Regular, Extended, or a single specific object via
<b>Object Id</b>.</li>
</ul>
<p>Every function here goes through the chosen device's connection like everything else in
ModbusLens - the device has to be connected ("... isn't connected -- connect it first"), and a
run briefly uses its link like any other read/write.</p>

<h3>Related topics</h3>
<p><b>Raw Data</b> shows the actual request/response frames these functions produce, and
<b>Troubleshooting</b> covers what to check when a run reports an error instead of a count.</p>
"""),

    ("Data Decoder", """
<h2>Data Decoder</h2>
<p><b>Diagnostics &gt; Decode Registers</b> opens a standalone "paste hex, see every
interpretation" tool - no connection required, and no live Tag involved. Useful when you have a
raw value from somewhere (the Raw Data tab, a device's datasheet, a captured frame) and don't
know how to interpret it, without creating a Tags-tab row and guessing a Format against a live
device.</p>
<p align="center"><img src="assets/data-decoder.png" alt="The Data Decoder with the bytes 41 48 00 00 entered in ABCD order. It shows the same bytes as every data type side by side, including F32 = 12.5; the dialog is modeless, so it can stay open next to the Raw Data tab." width="800"></p>
<p align="center"><i>Figure 44 - The Data Decoder with the bytes 41 48 00 00 entered in ABCD order. It shows the same bytes as every data type side by side, including F32 = 12.5; the dialog is modeless, so it can stay open next to the Raw Data tab.</i></p>
<p>Type or paste the raw hex bytes - spaces, commas, and <code>0x</code> prefixes are all fine
(<code>41 48 00 00</code>, <code>0x41,0x48,0x00,0x00</code>, and <code>41480000</code> all work
the same). The results table updates live as you type: <b>U16</b>, <b>S16</b>, <b>HEX</b>, and
<b>Binary</b> per register, plus <b>U32</b>/<b>S32</b>/<b>F32</b> when the number of registers
is a multiple of 2 and <b>U64</b>/<b>S64</b>/<b>F64</b> when it's a multiple of 4, <b>ASCII</b> (only
shown when every byte is printable text) and <b>BCD</b> (only shown when every nibble is a valid
0-9 decimal digit), and each register's individual bits as a 16-character binary string. An odd
trailing byte (half a register) is ignored; an odd number of hex digits or a non-hex character is
reported right away.</p>
<p>The <b>Byte/word order</b> dropdown covers all four standard orderings - <b>ABCD</b> (plain
big-endian Modbus, the default), <b>BADC</b> (the two bytes within each register swapped),
<b>CDAB</b> (register order reversed - the same idea as the Tags table's <code>_SWAP</code>
formats), and <b>DCBA</b> (both). Switching it re-decodes the same bytes immediately, no
re-typing needed - useful for eyeballing which ordering actually makes a device's value make
sense (e.g. a plausible-looking float vs. an implausible one). ASCII and BCD are always read in
the order you typed them, independent of this dropdown, since reordering bytes doesn't make
sense for text or packed-decimal data the way it does for a number.</p>
<p>It doesn't block the main window (like Find Devices and Serial Discovery) - it's meant to sit
alongside the Raw Data tab or an external datasheet while you work.</p>

<h3>Related topics</h3>
<p><b>Addressing In Depth</b> explains word order and why the same bytes read as different
numbers; <b>Data Types and Byte Order</b> covers the theory behind each type; and <b>Raw
Data</b> lets you watch the actual bytes arrive while you experiment here.</p>
"""),

    ("Multiple Windows", """
<h2>Multiple Windows</h2>
<p>One window already handles any number of devices (see <b>Overview</b>), so you rarely need a
second one. <b>File &gt; New Window</b> still opens a fully independent ModbusLens
window - its own device list, Overview, Address Table, Profiles, Tags, Raw Data, Trend, Server,
Script, and Scanner tab - for keeping two unrelated jobs apart.</p>
<p>Differences from the first window:</p>
<ul>
<li>A new window starts with a single "Device 1" (127.0.0.1:502, Unit 1). The first window
keeps its device list between runs; use Save Session to keep another window's devices.</li>
<li>Only one Server tab can be actively running at a time, across all open windows (see the
Server Mode topic for why).</li>
</ul>

<h3>Related topics</h3>
<p>See <b>Tips &amp; Safety</b> for why running writes from two windows into the same device at
once is worth avoiding, and <b>Files and Folders</b> for what each window shares on disk
(profiles, CSV exports, and the saved workspace are common; device lists are per-window).</p>
"""),

    ("Troubleshooting", """
<h2>Troubleshooting</h2>
<p>Symptom-first reference for the problems you're most likely to run into. If something here
doesn't cover your case, the Status Log (Address Table) or the console (Script tab) usually has a
more specific message worth reading closely.</p>

<h3>Can't connect over TCP</h3>
<p>When a device's Connect fails, a "Connection Failed" message shows "Couldn't connect NAME --
target, Unit N", the error, and a short checklist ("Check the IP address and port, network
reachability (VPN/Tailscale routes too), and that the device/gateway accepts another
connection."); Connect All lists every device that failed under "These devices couldn't
connect:". The reasoning behind each check:</p>
<ul>
<li><b>Is the Modbus server actually running?</b> A gateway or PLC that's powered on but hasn't
started its Modbus service will refuse the connection outright.</li>
<li><b>IP address and port correct?</b> Double check for typos, and that you're not pointing at a
different device's management IP instead of its Modbus interface.</li>
<li><b>Network connectivity?</b> Try pinging the target first - if that fails, the problem is
routing/cabling, not Modbus.</li>
<li><b>Unit ID matches?</b> Some gateways route by Unit ID to different downstream serial
devices; a wrong ID can connect fine but every read/write then fails or returns the wrong
device's data.</li>
<li><b>Firewall?</b> Windows Firewall or a network firewall blocking outbound port 502 (or
whatever port you configured) will look identical to the device being offline.</li>
<li><b>Gateway connection limit?</b> Small serial-to-Ethernet gateways often accept only a few TCP
clients. Devices with identical settings share one connection, but two devices that differ in
Fast LAN Mode, framing or interface open two.</li>
</ul>

<h3>Can't connect over RTU (Serial)</h3>
<ul>
<li><b>Does the COM port exist and is it free?</b> Only one application can hold a serial port
open at a time - close Modbus Poll, a terminal program, or another ModbusLens window that might
already have it open.</li>
<li><b>Baud rate, parity, stop bits match the device?</b> A mismatch here doesn't always fail
cleanly - it can connect and then return garbage or timeouts instead of an obvious error.</li>
<li><b>Cable and power?</b> Check the USB-to-RS485/RS232 adapter is recognized by Windows (Device
Manager) and the device itself is powered.</li>
<li><b>Unit ID matches the device's configuration?</b> Same reasoning as TCP above.</li>
<li><b>"COMx is already used by "NAME" with different settings"</b> - in one window, every device
on a COM port must share its baud rate, parity, stop bits and framing (they're on the same wire).
Match the settings, or use a different port.</li>
</ul>

<h3>Values look exactly one address off</h3>
<p>This is almost always the 0-based vs 1-based addressing setting. Toggle the <b>0-Based
Addressing</b> checkbox on the Address Table or Tags tab and compare - see the Connecting topic
for the full explanation.</p>

<h3>A 32-bit or 64-bit value (U32/S32/F32, U64/S64/F64) looks like nonsense</h3>
<p>Try the <code>_SWAP</code> variant of the same format. Different vendors order the registers of
a multi-register value differently, and there's no reliable way to detect which one a device
uses - it's trial and error. The Tags table's <b>Raw (Hex)</b> column shows the untouched register
bits regardless of format, which is the fastest way to confirm your mapping once you find the
right combination.</p>

<h3>A write silently didn't happen</h3>
<ul>
<li>Check the Status Log (Address Table), the tag's row, or the Raw Data tab - a rejected write
shows a specific reason rather than just failing quietly, and Raw Data will show it as a Failed
row with the error in the Value column.</li>
<li>If you've configured a write bound (Min/Max) on that register, a rejected write logs
<i>"Write rejected: value ... is outside the configured write bound [...]"</i>. This applies no
matter whether the write came from the Address Table, a Tag, or a Script.</li>
<li>Discrete Inputs and Input Registers are read-only in the Modbus spec itself - no amount of
configuration in ModbusLens will make them writable, because the device won't accept it either.</li>
</ul>

<h3>A tag shows ERROR in Tags Monitoring</h3>
<ul>
<li>Check the tag's <b>Count</b> matches its <b>Format</b> - 32-bit formats (U32/S32/F32, and
their <code>_SWAP</code> variants) need a count that's a multiple of 2; 64-bit formats
(U64/S64/F64, and their <code>_SWAP</code> variants) need a multiple of 4.</li>
<li>Check the address is actually valid on the device - some devices have gaps in their register
map that return an exception rather than a value.</li>
<li>One failing tag no longer stops the rest of the list from updating, so if only one row shows
ERROR while the others keep ticking, the problem is specific to that tag's configuration, not the
connection.</li>
<li>If <i>every</i> tag shows ERROR at once, monitoring will auto-stop after three consecutive
failed polls - that's treated as a lost connection rather than a tag problem (with several
devices, one device dropping doesn't stop monitoring; only its tags show ERROR). ModbusLens will
retry the connection itself automatically (see the next entry); you shouldn't need to do
anything unless it can't recover.</li>
</ul>

<h3>Status shows "Reconnecting..." and it's taking a while</h3>
<p>This is expected - once connected, ModbusLens watches each link and auto-retries with
increasing delays (2s, 4s, 8s... capped at 30s, checked every few seconds) if it drops, rather
than requiring a manual reconnect. If Tags monitoring was running and stopped because every tag failed at once, it
resumes automatically the moment the connection recovers. If it's still stuck reconnecting after
a while, the underlying cause is the same as an initial connection failure - work through the
TCP or Serial checklist above (device power, cabling, IP/port, Unit ID). Clicking the device's
<b>Disconnect</b> (Overview card) or <b>Disconnect All</b> stops the retry loop, if you want to
give up on it.</p>

<h3>"Duplicate Addresses" or "Overlapping Ranges" when starting monitoring</h3>
<p>Two tags of the same Modbus type on the same device are pointing at the same address
("Duplicate Addresses" - monitoring won't start until you change them) or at overlapping ranges
("Overlapping Ranges" - a warning you can continue past). This is usually a copy-paste mistake
when building a large tag list - check the Address column against your register map. The same
address on two different devices is fine. ("Duplicate Address: No free address available" means a
new tag couldn't be moved to a free address of that type.)</p>

<h3>"Server Already Running"</h3>
<p>Only one Server tab can be active at a time, across every open ModbusLens window, because the
underlying Modbus library only supports one active server per process. Stop the other one first.</p>

<h3>A script won't Compile</h3>
<p>Compile errors describe exactly what's wrong and where, for example:</p>
<ul>
<li><code>REPEAT without matching END</code> / <code>END without matching REPEAT</code> - a
REPEAT block wasn't closed, or an extra END has nothing to close.</li>
<li><code>unrecognized command: ...</code> - a typo in a command keyword.</li>
<li><code>IF...THEN cannot contain REPEAT, END, or a nested IF</code> - IF runs a single
command.</li>
<li><code>unknown type 'X' (use COIL, DI, HR, or IR)</code>, <code>invalid ON/OFF value: ...</code>,
<code>REPEAT requires a count or 'UNTIL &lt;condition&gt;'</code>, <code>DEVICE requires a device
name, e.g. DEVICE METER 2</code>, <code>script exceeds the 5000-instruction limit</code>.</li>
<li><code>invalid address: ...</code> / <code>address ... out of range (0-65535)</code> - the
address after a type (COIL/DI/HR/IR) isn't a valid number in range.</li>
</ul>

<h3>A script won't Run (compiles fine, fails immediately)</h3>
<ul>
<li><b>Not Connected: "Connect NAME before running a Client Connection script."</b> - the device in
the Script tab's Device dropdown isn't connected. Connect it first, or switch Target to Server
(Local) to test against the Server tab instead. If a device disconnects mid-run (or a
<code>DEVICE</code> line names one that isn't connected) the script stops with <code>NAME is not
connected</code>.</li>
<li><b>Server Not Running: "Start the Server tab before running a Server (Local) script."</b> - the
opposite case (<code>Server is not running - start it on the Server tab first</code> if it stops
mid-run).</li>
<li><code>unknown device '...'</code> / <code>DEVICE only applies to a Client Connection
script</code> - a DEVICE line names a device that doesn't exist, or the script targets the
Server.</li>
<li><code>unknown tag '...'</code> / <code>undefined variable or tag '...'</code> - a name that's
neither a LET variable nor a tag (tag names are case-sensitive; <code>ON</code>/<code>OFF</code>
aren't values inside an expression - use 1/0).</li>
<li><code>division by zero</code>, <code>expected a number here, got text</code>, <code>WAIT
duration exceeds the 86400000ms limit</code>, <code>REPEAT count exceeds the 1000000 limit</code>.</li>
<li><code>... is read-only on a real device</code> - a WRITE targeted a
Discrete Input or Input Register, which are read-only by the Modbus spec.</li>
<li><code>read failed for Holding Register 12</code> (or <code>read failed for tag '...'</code>) -
the read inside an expression failed against the live device (or the range was busy); check the
address is valid, the same way you would for a Tags tab ERROR.</li>
<li><code>REPEAT UNTIL exceeded the 1000000-iteration limit without the condition becoming true</code>
- the condition never became true; double-check the address/comparison, or that the device is
actually changing the value you're waiting on.</li>
</ul>

<h3>Network Discovery isn't finding a device, or feels slow</h3>
<p><b>Diagnostics &gt; Network Discovery &amp; Diagnostics</b> scans the local network and checks
which devices respond to Modbus - useful when you know a PLC is on the subnet but don't know its
current IP. It combines a few techniques:</p>
<ul>
<li><b>Fast TCP scan</b> (the default) - probes the subnet's addresses in parallel for an open
Modbus port and checks each hit really answers Modbus; a /24 takes about a second. No extra
software needed.</li>
<li><b>ARP Mode</b> (optional) - adds MAC address/vendor lookup and packet capture. This is the
part that needs <b>Npcap</b>; without it, ARP Mode falls back to a slower ping-and-ARP-table
sweep that misses devices on networks that block ICMP.</li>
<li><b>Device filtering</b> - "Show only Modbus devices" hides everything else from the list, and
<b>Scan Unit IDs (1-247)</b> asks each Modbus host which Unit IDs respond.</li>
</ul>
<p>The first device found fills in the dialog's own IP/Port fields for its diagnostics. To set a
found device up as a ModbusLens device, use <b>Diagnostics &gt; Find Devices</b>, whose
<b>Apply to Device...</b> fills in a device's connection for you.</p>
<p>For ARP Mode, install Npcap with <i>WinPcap compatible mode</i> enabled during setup, then
restart ModbusLens - see the README's Notes section for the download link and exact install
options.</p>
<p>The scan range is sized to the selected interface's actual subnet mask, not always a flat /24
- on a /25 or smaller it only probes that real range, and on anything wider than /24 (e.g. a
VPN-routed /16) it's capped to the /24 containing that interface's own IP, since probing tens of
thousands of addresses one TCP connect at a time isn't practical. If a device you know exists on
a wider VPN subnet doesn't turn up, it may simply be outside that /24 - enter its IP directly
instead of relying on discovery. The progress bar shows the specific IP currently being probed,
not just a percentage, so you can see exactly where a scan is up to.</p>

<h3>"Check for Updates" fails or times out</h3>
<p>The Updates tab in Help &gt; About queries GitHub directly and needs outbound internet access.
If it can't reach GitHub (offline, a proxy, or a firewall blocking it), it reports the failure
rather than hanging, and gives you a direct link to the Releases page to check manually.</p>

<h3>Related topics</h3>
<p><b>FAQ</b> answers the shorter versions of many of these questions; <b>Common Problems: a
Decision Table</b> works through symptoms at the protocol level (exceptions, timeouts, wrong
values); <b>Tips &amp; Safety</b> collects the habits that prevent most of this list; and
<b>Settings Reference</b> lists every option mentioned above with its range and default.</p>
"""),

    ("Tips & Safety", """
<h2>Tips &amp; Safety</h2>
<ul>
<li>ModbusLens can both read <i>and write</i> live Modbus values. An incorrect write to a
production device can cause unexpected motion, changed setpoints, or bypassed safety logic.
Know the device's register map and have authorization before writing to anything real.</li>
<li>Use <b>Server Mode</b> as a local practice target: start a server, add a device at
127.0.0.1 on the server's port (5020 by default) in the same window - or point a Script at
Target <b>Server (Local)</b> - and try things out, including a full Script or Tag list, before
pointing at real equipment.</li>
<li>For anything that writes automatically and repeatedly (a Script, or a Tag in Write mode with
monitoring active), consider setting a write bound (Min/Max) on the target register first - see
the Address Table topic. It costs nothing when everything is working, and catches a typo the
moment it would otherwise reach the device.</li>
<li>With several devices, check which device a tool is pointed at before writing: Address Table,
Script and Scanner each have their own Device dropdown, and Write All on the Tags tab writes the
open device tab's tags (or every device's, on the All tab).</li>
<li>If something isn't behaving as expected - wrong values, failed writes, a script that won't
run - check <b>Troubleshooting</b> before assuming it's a device problem; most of the common
causes are configuration mismatches on this end (addressing mode, word order, Unit ID) rather
than a fault on the device.</li>
</ul>

<h3>Related topics</h3>
<p><b>Writing Safely</b> explains the confirmations and logs ModbusLens uses for every write;
<b>Troubleshooting</b> has the step-by-step versions of the checks mentioned above; and the
<b>FAQ</b> answers the quick "is it safe to..." style questions.</p>
"""),

    ("Keyboard Shortcuts", """
<h2>Keyboard Shortcuts</h2>
<p>ModbusLens deliberately keeps its keyboard surface small - most work is pointer-driven - but
the keys it does bind are the ones repeated work needs. Everything below is the complete list;
nothing else is bound, so no shortcut can surprise you.</p>

<h3>Tags table</h3>
<table cellspacing="6">
<tr><td><b>Key</b></td><td><b>Does</b></td></tr>
<tr><td><b>Enter</b> (in a Write Value cell)</td><td>Writes that row immediately - the type-and-Enter workflow; same confirmation and safety interlock as Write Selected.</td></tr>
<tr><td><b>Enter</b> (in an edit box)</td><td>Confirms the edit (tag name, expression, ...). An invalid name shows a warning and reverts rather than sticking.</td></tr>
<tr><td><b>Delete</b></td><td>Removes the selected tag rows (only while monitoring is stopped).</td></tr>
<tr><td><b>Ctrl+C</b></td><td>Copies the selected rows (tab-separated, pasteable into a spreadsheet).</td></tr>
</table>
<p align="center"><i>Table 19 - Tags table keys.</i></p>

<h3>Tables and logs everywhere</h3>
<table cellspacing="6">
<tr><td><b>Key</b></td><td><b>Does</b></td></tr>
<tr><td><b>Ctrl+C</b></td><td>Copies the current selection in the Raw Data tab and the diagnostics tables (Find Devices results, frame viewer, ...).</td></tr>
<tr><td><b>Ctrl + scroll wheel</b></td><td>Zooms the text size of log and table views - the System Logs dialog, Raw Data and similar views - larger or smaller. The setting is per view; ordinary scrolling is never hijacked.</td></tr>
<tr><td><b>Scroll wheel</b></td><td>Only ever scrolls. ModbusLens specifically prevents the wheel from changing a dropdown or number the pointer happens to hover over.</td></tr>
</table>
<p align="center"><i>Table 20 - General shortcuts.</i></p>

<h3>Documentation dialog</h3>
<table cellspacing="6">
<tr><td><b>Key</b></td><td><b>Does</b></td></tr>
<tr><td><b>Enter</b></td><td>Finds the next match of the search text (in the current topic, or every topic with <b>Full search</b> ticked).</td></tr>
<tr><td><b>Shift+Enter</b></td><td>Finds the previous match.</td></tr>
</table>
<p align="center"><i>Table 21 - Search shortcuts.</i></p>

<h3>Script tab</h3>
<table cellspacing="6">
<tr><td><b>Key</b></td><td><b>Does</b></td></tr>
<tr><td><b>Enter</b> (console)</td><td>Sends the console line - the same as the send button.</td></tr>
<tr><td><b>Ctrl+C / Ctrl+A</b></td><td>Standard clipboard and select-all inside the console and editor.</td></tr>
</table>
<p align="center"><i>Table 22 - Script console keys.</i></p>

<h3>Values in tables</h3>
<p>Not keys, but the keyboard-adjacent habit worth knowing: in the Address Table and the Server
tab's value view, <b>double-click</b> a value cell to edit it; pressing <b>Enter</b> sends it
(a write on the Address Table, a datastore update on the Server tab).</p>

<p>See <b>Tags Monitoring</b> for the workflows behind the Tags keys, <b>Raw Data</b> for what
copying captures, and <b>Tips &amp; Safety</b> for why writes always ask before they send.</p>
"""),

    ("Files and Folders", """
<h2>Files and Folders</h2>
<p>Everything ModbusLens keeps on disk lives in one of two places - a per-user <b>app-data
folder</b> for state the app manages itself, and a <b>Profiles folder</b> under your Documents
for files you may want to find, back up or copy by hand. Everything else (sessions, CSV files)
is written only where you choose in a save dialog. ModbusLens never writes anywhere else, needs
no admin rights, and can be reset by deleting the folders below.</p>

<h3>The app-data folder</h3>
<table cellspacing="6">
<tr><td><b>OS</b></td><td><b>Location</b></td></tr>
<tr><td>Windows</td><td><code>%APPDATA%/ModbusLens</code> (usually <code>C:/Users/&lt;you&gt;/AppData/Roaming/ModbusLens</code>; your file manager shows the same folders with backslashes)</td></tr>
<tr><td>macOS</td><td><code>~/Library/Application Support/ModbusLens</code></td></tr>
<tr><td>Linux</td><td><code>~/.local/share/ModbusLens</code> (XDG data home; <code>$XDG_DATA_HOME</code> is honored)</td></tr>
</table>
<p align="center"><i>Table 23 - Where ModbusLens stores its files.</i></p>
<p>Inside it:</p>
<table cellspacing="6">
<tr><td><b>File</b></td><td><b>What it is</b></td></tr>
<tr><td><code>devices.json</code></td><td>The device list - names, connections, Unit IDs and Overview settings. Saved every minute and on close by the first window (see <b>Multiple Windows</b>).</td></tr>
<tr><td><code>workspace.mlsession</code></td><td>The auto-saved workspace: the same content as <b>Save Session</b> (devices, Tags, Address Table range, Trend pages). Written atomically - a crash never leaves a half-written file behind - and restored at startup when <b>Restore Last Workspace on Startup</b> is ticked.</td></tr>
<tr><td><code>connection_history.txt</code></td><td>The last ten connections, feeding the Recent Connections list in Connection Settings.</td></tr>
<tr><td><code>community_submissions.json</code></td><td>Legacy bookkeeping from older versions that submitted profiles to the Community. Current versions do not create or read it because Community is under development and disabled.</td></tr>
</table>
<p align="center"><i>Table 24 - Files in the data folder.</i></p>

<h3>Two other settings stores</h3>
<ul>
<li><b>QSettings</b> (the platform's normal settings mechanism - the registry on Windows,
<code>~/.config/ModbusLens/ModbusLens.conf</code> on Linux, the defaults database on macOS)
holds the small toggles: the safety warning's "don't show again" and the
<b>Restore Last Workspace on Startup</b> switch.</li>
<li>The <b>theme</b> choice is stored with these settings too and applied at startup
(see <b>Menus &amp; Toolbars</b> for how a theme change is applied).</li>
</ul>

<h3>The Profiles folder</h3>
<p>Local profiles are one JSON file per profile under
<code>Documents/ModbusLens/Profiles</code> (the user's real Documents folder, including
OS-level redirection if you've relocated Documents). Because they're plain files in a normal
folder you can copy them to another PC, keep them in version control, or prune old ones by
hand. Profiles you <b>Download</b> from the mbmap Library land here too, badged by origin.
Profiles downloaded from Community by older versions remain here as well; new Community downloads
are disabled. Editing a downloaded profile turns it into an ordinary local file.</p>

<h3>Files you choose</h3>
<ul>
<li><b>Sessions</b> (<code>.mlsession</code>) - where you pick in the Save/Load dialogs.</li>
<li><b>CSV</b> - tag lists (<b>Export/Import CSV</b>) and live poll logs (<b>Log to CSV</b>,
appended continuously while monitoring runs) - wherever you point the save dialog.</li>
<li><b>mbmap maps</b> - opened from where you keep them; the library's maps are fetched from
the project's public repository over HTTPS and are not stored locally until you download one
as a profile.</li>
</ul>

<p>Related: <b>Menus &amp; Toolbars</b> (what goes into a session), <b>Device Profiles</b>
(profiles and the library), and <b>Quick Start</b> if you'd rather build all of this from
scratch.</p>
"""),

    ("What ModbusLens Never Does", """
<h2>What ModbusLens Never Does</h2>
<p>A troubleshooting tool earns trust by being predictable. This chapter states, as precisely as
the code allows, the things ModbusLens will not do - each one checked against the program
itself, not just intended. If a future version ever breaks one of these promises, it's a bug.</p>

<h3>On the wire</h3>
<ul>
<li><b>It never writes to a device on its own.</b> A Modbus write only leaves the machine when
you perform one of the explicit write actions: the Address Table's write cells, a Tags row
(<b>Write Selected</b> or Enter in a Write Value cell), or a <b>WRITE</b> command in a Script.
While monitoring runs, Write-mode tags are <i>read</i> like any other tag - so you can see
what the device currently holds before deciding to write - and polling never writes a value
back, not even the value already in the row.</li>
<li><b>It never hides a write.</b> Every write appears in the log and in Raw Data's frames, and
the Tags write path verifies by reading back ("Write verified"), or logs exactly why nothing
was sent.</li>
<li><b>It never sends a request you can't see.</b> Every request and response - reads, writes,
exceptions, the whole conversation - is recorded in the Raw Data tab with its bytes, and the
status bar's TX/RX lights blink for every frame.</li>
<li><b>It never speaks anything but standard Modbus.</b> No vendor backdoors, no proprietary
function codes, no firmware uploads, no configuration flashes. (You can reach the standard
diagnostic function codes via the Diagnostics menu - they're in the spec.)</li>
<li><b>It never opens a connection by itself.</b> A connection exists only because you clicked
Connect, added a device you then connected, or started the Server tab. Loading a session or
restoring the workspace deliberately never connects anything - you click Connect All when
ready. Auto-reconnect only re-establishes a link <i>you</i> already created, after it drops.</li>
</ul>

<h3>On your machine</h3>
<ul>
<li><b>It never talks to the network in the background.</b> The only outbound HTTPS traffic is
what you trigger: browsing the mbmap Library or using the update check in About &gt; Updates,
which runs only when you click its button. Community browsing, downloads, and sharing are disabled
and make no network requests. There is no telemetry, no account, no crash reporting, and no
phone-home at startup.</li>
<li><b>It never installs, downloads or replaces anything by itself.</b> Updating means
downloading and running a new release yourself; the update check only reports a newer version
number.</li>
<li><b>It never needs admin rights and never writes outside its own places.</b> Its files are
the app-data folder, the Profiles folder under Documents, and the sessions/CSVs you pick in
save dialogs - see <b>Files and Folders</b>.</li>
</ul>

<h3>On what it shows you</h3>
<ul>
<li><b>It never rewrites a value before showing it.</b> The Read Value column is the decoded
bytes; the Raw (Hex) column is the bytes themselves. Scaling appears only in the Engineering
Value column, and only when you configure it for that tag.</li>
<li><b>It never reports a write as successful without evidence</b> - the wire frames and the
read-back are the evidence, and failures are logged as failures.</li>
</ul>

<h3>What it deliberately does <i>not</i> protect you from</h3>
<p>ModbusLens has no lockout, no write-enable dip switch, no "safe mode". Nothing stands
between your keyboard and a coil except the confirmation dialogs and the per-write interlock -
that's by design, because commissioning sometimes means writing quickly and deliberately. The
safety comes from procedure, not from the software: read before writing, know what's connected,
and keep Raw Data open. See <b>Writing Safely</b> for the checklist.</p>
"""),

    ("Settings Reference", """
<h2>Settings Reference</h2>
<p>Every value ModbusLens lets you set, with its range and default. Ranges are what the input
fields enforce; defaults are what a fresh install shows. See the linked chapters for the
workflows behind them.</p>

<h3>Connection Settings - Modbus TCP</h3>
<table cellspacing="6">
<tr><td><b>Setting</b></td><td><b>Range</b></td><td><b>Default</b></td><td><b>Meaning</b></td></tr>
<tr><td>IP / host</td><td>-</td><td>127.0.0.1</td><td>Device address. See <b>Connecting to a Device</b>.</td></tr>
<tr><td>Port</td><td>-</td><td>502</td><td>Modbus TCP's standard port.</td></tr>
<tr><td>Framing</td><td>Modbus TCP / RTU over TCP</td><td>Modbus TCP</td><td>RTU over TCP for transparent serial-to-Ethernet gateways.</td></tr>
<tr><td>Fast LAN Mode</td><td>on/off</td><td>off</td><td>200 ms timeout, no retries - for low-latency local links.</td></tr>
<tr><td>Network Interface</td><td>Auto / a local IP</td><td>Auto</td><td>Auto lets the OS route; a specific IP binds the outgoing interface.</td></tr>
</table>
<p align="center"><i>Table 25 - TCP connection settings.</i></p>

<h3>Connection Settings - Modbus Serial</h3>
<table cellspacing="6">
<tr><td><b>Setting</b></td><td><b>Range</b></td><td><b>Default</b></td><td><b>Meaning</b></td></tr>
<tr><td>Serial port</td><td>system ports + free text</td><td>COM1</td><td>Detected ports are listed; type one too.</td></tr>
<tr><td>Baud rate</td><td>1200 - 115200</td><td>19200</td><td>Must match every device on the line.</td></tr>
<tr><td>Parity</td><td>None / Even / Odd</td><td>None</td><td>The spec's convention is Even; ModbusLens starts at None. Use what your device is set to.</td></tr>
<tr><td>Stop bits</td><td>1 / 2</td><td>1</td><td>The spec asks for 2 when parity is None; ModbusLens starts at 1. Use what your device is set to.</td></tr>
<tr><td>Data bits</td><td>7 / 8</td><td>8</td><td>RTU requires 8; 7 survives from the ASCII era.</td></tr>
<tr><td>Serial framing</td><td>RTU / ASCII</td><td>RTU</td><td>RTU is CRC-checked binary framing per the serial spec; ASCII sends hex text with an LRC check.</td></tr>
</table>
<p align="center"><i>Table 26 - Serial connection settings.</i></p>

<h3>Connection Settings - polling pace</h3>
<table cellspacing="6">
<tr><td><b>Setting</b></td><td><b>Range</b></td><td><b>Default</b></td><td><b>Meaning</b></td></tr>
<tr><td>Poll interval (ms)</td><td>0 - 60000 (plus Auto)</td><td>Auto</td><td>Rest between poll cycles on this connection. Auto = follow the Tags tab's interval; on a shared link the slowest device wins.</td></tr>
<tr><td>Min. gap between requests (ms)</td><td>0 - 1000 (plus Auto)</td><td>Auto</td><td>Quiet time between two requests on the link. Auto = 0 ms TCP, 5 ms serial.</td></tr>
</table>
<p align="center"><i>Table 27 - Per-connection polling.</i></p>

<h3>Tags monitoring</h3>
<table cellspacing="6">
<tr><td><b>Setting</b></td><td><b>Range</b></td><td><b>Default</b></td><td><b>Meaning</b></td></tr>
<tr><td>Interval (ms)</td><td>100 - 10000</td><td>1000</td><td>Poll pace for connections left on Auto. Shared with the Overview's Monitoring Controls.</td></tr>
<tr><td>0-Based Addressing</td><td>on/off</td><td>off (1-based)</td><td>Address interpretation for this tab; remembered separately from the Address Table's. See <b>Addressing In Depth</b>.</td></tr>
</table>
<p align="center"><i>Table 28 - Background poll pace.</i></p>

<h3>Address Table</h3>
<table cellspacing="6">
<tr><td><b>Setting</b></td><td><b>Range</b></td><td><b>Default</b></td><td><b>Meaning</b></td></tr>
<tr><td>0-Based Addressing</td><td>on/off</td><td>off (1-based)</td><td>1-65536 when off, 0-65535 when on.</td></tr>
<tr><td>Display format</td><td>U16/S16/HEX/U32/S32/F32</td><td>U16</td><td>How register values render; 32-bit formats pair adjacent rows.</td></tr>
<tr><td>Count</td><td>1 - 2000</td><td>-</td><td>Enforced per function: 125 for register reads, 2000 for bit reads; block writes 1968 coils / 123 registers (the spec's limits).</td></tr>
</table>
<p align="center"><i>Table 29 - Global display settings.</i></p>

<h3>Server tab</h3>
<table cellspacing="6">
<tr><td><b>Setting</b></td><td><b>Range</b></td><td><b>Default</b></td><td><b>Meaning</b></td></tr>
<tr><td>Server Address</td><td>IPv4/IPv6 address or hostname</td><td>127.0.0.1</td><td>Loopback by default; non-loopback binding requires explicit confirmation because Modbus TCP has no authentication.</td></tr>
<tr><td>Port</td><td>-</td><td>5020</td><td>TCP port the simulated device listens on.</td></tr>
<tr><td>Unit ID</td><td>-</td><td>1</td><td>The Unit ID the server answers to.</td></tr>
<tr><td>Gateway mode</td><td>on/off</td><td>off</td><td>Relay requests to a real downstream serial device instead of simulating; adds COM port/baud/parity/stop-bit/data-bit fields and an RTU/ASCII framer choice. See <b>Server Mode</b>.</td></tr>
<tr><td>Allow downstream writes</td><td>on/off</td><td>off</td><td>Gateway only; allow FC05/06/15/16 writes to the real downstream device. Leave off for read-only relaying.</td></tr>
<tr><td>View Start Address / Count</td><td>-</td><td>0 / 20</td><td>Which slice of the datastore the value table shows; cells are editable while the server runs.</td></tr>
</table>
<p align="center"><i>Table 30 - Built-in server settings.</i></p>

<h3>App-wide</h3>
<table cellspacing="6">
<tr><td><b>Setting</b></td><td><b>Range</b></td><td><b>Default</b></td><td><b>Meaning</b></td></tr>
<tr><td>Theme (View menu)</td><td>Light / Dark / Follow System</td><td>Follow System</td><td>Applied at startup; a live switch is queued until devices are disconnected.</td></tr>
<tr><td>Restore Last Workspace (File menu)</td><td>on/off</td><td>on</td><td>Whether startup restores the auto-saved workspace.</td></tr>
<tr><td>Safety warning</td><td>shown / "don't show again"</td><td>shown</td><td>Re-enable via Tools &gt; Show Safety Warning Again.</td></tr>
</table>
<p align="center"><i>Table 31 - Appearance settings.</i></p>

<p>Where these live on disk: <b>Files and Folders</b>. Where the poll numbers come from:
<b>Timing: How Fast Can I Poll?</b></p>
"""),

    ("How-To Guides: Connections", """
<h2>How-To Guides: Connections</h2>
<p>Short recipes for creating, changing and finding connections. The dialog behind most of these
is <b>Device Settings</b> (see its map in <b>Connecting to a Device</b>).</p>
<h3>Add a Modbus TCP device</h3>
<ol><li>Overview tab: <b>Add Device</b> (or Device Settings on an existing one).</li>
<li>Connection type: <b>Modbus TCP</b>. Enter the device's IP address and port (default 502).</li>
<li>Set the Unit ID the device answers to - 1 is common, 255 on some TCP devices. OK.</li>
<li><b>Connect</b>. Green card = connected; if not, see <b>Troubleshooting</b>.</li></ol>
<h3>Add a Modbus serial device</h3>
<ol><li>Device Settings: connection type <b>Modbus Serial</b>.</li>
<li>Pick the COM port, and set baud/parity/stop bits/byte size to match the device - every one of them must match. ModbusLens starts a new device at 19200 8N1, and many devices ship at 9600 8N1 or with Even parity, so use what the device manual says.</li>
<li>Framing: RTU unless the device manual says ASCII.</li>
<li>Unit ID, then OK and <b>Connect</b>. If it never answers, run <b>Serial Discovery</b>
(Diagnostics menu) to sweep settings automatically.</li></ol>
<h3>Connect or disconnect several devices at once</h3>
<p>Select the devices in the top bar, then <b>Connect Selected</b> / <b>Disconnect Selected</b>.
<b>Connect All</b> covers every device. Devices that fail are listed in one dialog at the end -
each failure is also visible as a grey card with its own reason.</p>
<h3>Change a device's settings later</h3>
<p>Select the device in the top bar, click <b>Device Settings</b>. If it is connected, ModbusLens
asks you to disconnect first (a dialog says so; disconnect, change, reconnect). Session files and
profiles let you skip retyping for known devices.</p>
<h3>Bind a connection to a specific network interface</h3>
<p>Device Settings: <b>Network Interface</b> - pick the NIC. Useful on a machine with VPN +
Ethernet + Wi-Fi where the wrong interface would otherwise be chosen by the OS. Leave at "any"
unless you know you need binding.</p>
<h3>Use Fast LAN Mode</h3>
<p>For devices on your own fast LAN, enable Fast LAN Mode (connection settings): short timeout, no
retries, and an instant reachability check instead of retrying every tag when a device drops. Not
suitable for slow or remote links.</p>
<h3>Find devices on the network</h3>
<p>Diagnostics menu: <b>Find Devices</b> for a quick subnet sweep, or <b>Network Discovery &amp;
Diagnostics</b> for the full tool - parallel scan sized to your subnet mask, Modbus verification
per hit, optional ARP mode with Npcap. Every hit can be added as a device directly.</p>
<h3>Save and restore a whole session</h3>
<ol><li>Set up devices, tags and Address Table ranges the way you want them.</li>
<li>File menu: <b>Save Session</b> - connection settings, Tags, Address Table range and write
bounds go into one file.</li>
<li><b>Load Session</b> applies the whole arrangement on another machine (or after a reinstall).
A file that is not a session file is rejected with "This doesn't look like a ModbusLens session
file."</li></ol>
<h3>Related topics</h3>
<p>Connecting to a Device | Overview | Troubleshooting | Appendix G: Message Catalog</p>
"""),
    ("How-To Guides: Reading and Writing", """
<h2>How-To Guides: Reading and Writing</h2>
<p>Recipes for the Address Table. All of them are safe to try against the built-in simulator
(<b>Tutorial 1</b>).</p>
<h3>Read a range of registers</h3>
<ol><li>Address Table tab, pick the device, function <b>Read Holding Registers (3)</b>.</li>
<li>Start address and count - one read can span at most 125 registers (2000 bits).</li>
<li><b>Create Table</b>. Rows refresh live; the Raw (Hex) column shows the wire bytes.</li></ol>
<h3>Write a single register or coil</h3>
<p>Function <b>Write Single Register (6)</b> or <b>Write Single Coil (5)</b>, create the table,
double-click the value cell, type, press Enter. Set a write bound first - see the next guide.</p>
<h3>Write many registers at once</h3>
<p>Function <b>Write Multiple Registers (16)</b>, enter the values, write. Maximum 123 registers
per write; some devices only accept FC 16 in blocks matching their map - split writes along the
datasheet's block edges.</p>
<h3>Set write bounds before writing</h3>
<p>In the Address Table's write area, set the allowed minimum and maximum. Values outside the
bound are rejected before reaching the wire. Do this before the first write to any real device.</p>
<h3>Read bits (coils and discrete inputs)</h3>
<p>Function <b>Read Coils (1)</b> or <b>Read Discrete Inputs (2)</b>, create the table. Eight
coils share one byte; the display unpacks them to one 0/1 per row. Writing bits uses FC 05 (one)
or FC 15 (many).</p>
<h3>Work in the 0-based convention</h3>
<p>If your datasheet counts from 0, enable <b>0-Based Addressing</b> in the settings (Settings
Reference explains the switch). Then the number you type is the number on the wire. See
<b>Addressing In Depth</b> for the full mapping.</p>
<h3>Get values out</h3>
<p><b>Ctrl+C</b> copies the current selection as tab-separated text - paste into any spreadsheet.
Tags have their own CSV export (see <b>Tags and Scaling</b> guides).</p>
<h3>Watch several devices on one screen</h3>
<p>Each Address Table row belongs to the device chosen in its device dropdown; add a second
device in Overview, and it appears in the dropdown. <b>File &gt; New Window</b> gives a fully
independent second window for side-by-side work.</p>
<h3>Related topics</h3>
<p>Address Table | Writing Safely | Addressing In Depth | The Four Data Tables</p>
"""),
    ("How-To Guides: Tags and Scaling", """
<h2>How-To Guides: Tags and Scaling</h2>
<p>Recipes for named values in <b>Tags Monitoring</b> - the rows you will actually watch day to
day.</p>
<h3>Add a tag</h3>
<ol><li>Tags tab: <b>Add Tag</b>.</li>
<li>Name, device, type (Coil / Discrete Input / Holding Register / Input Register), address,
count, mode (Read or Write).</li>
<li><b>Start Monitoring</b> to see live values.</li></ol>
<h3>Scale a value to engineering units</h3>
<p>Tick the tag's <b>Scale</b> box and open its scaling dialog. <b>Multiply by Constant</b> takes one factor (raw 2305 with factor 0.1 shows 230.5). <b>Linear (Min/Max)</b> maps Raw Min/Raw Max onto Scaled Min/Scaled Max, which also covers an offset - Raw Min and Raw Max must differ. See <b>Scaling and Engineering Units</b> for the datasheet patterns.</p>
<h3>View one register's bits</h3>
<p>Select a Holding/Input Register tag row and open <b>Bit View</b>: the 16 bits with their
weights, individually readable. Bit View is only available for register tags, not for coil tags -
and input-register bits are read-only.</p>
<h3>Use calculated tags</h3>
<p>A calculated tag computes from other tags on the same device (needs at least one Read tag).
Typical uses: deltas, sums, unit conversions ModbusLens's factor/offset cannot express.</p>
<h3>Set an alarm on a tag</h3>
<p>Give the tag a threshold; the row flags when the value crosses it. Alarms are visual - they do
not write anything or stop anything.</p>
<h3>Move tags between machines with CSV</h3>
<p><b>Export CSV</b> writes every tag setting as a column: Tag Name, Group, Mode, Type, Address, Count, Format, Comment, Enabled, the scaling columns (including Scale Factor), Bit Names, Expression, Device and Unit ID. <b>Import CSV</b> needs at least Tag Name, Mode, Type, Address, Count, Format and Comment - a file missing one of those is rejected as "Invalid CSV"; extra columns are fine. Per-device import exists too (Tags tab, device tabs).</p>
<h3>Pin a value on the Overview</h3>
<p>Overview tab: <b>Pin Values...</b> on a device card pins chosen tag values onto the card, so
the two or three numbers you care about are visible without opening Tags at all.</p>
<h3>Fix "Duplicate Addresses" or "Overlapping Ranges"</h3>
<p>Monitoring refuses to start when two tags would read the same address twice per cycle
(duplicate starts), and warns when ranges overlap. Overlaps can continue - values may just be
confusing - duplicates must be fixed. Both dialogs list the offending rows.</p>
<h3>Related topics</h3>
<p>Tags Monitoring | Scaling and Engineering Units | Overview | Appendix G: Message Catalog</p>
"""),
    ("How-To Guides: Trending and Recording", """
<h2>How-To Guides: Trending and Recording</h2>
<p>Recipes for the <b>Trend</b> tab's live graphs.</p>
<h3>Plot a live value</h3>
<ol><li>Trend tab: <b>Add Pen</b>, pick the tag, OK.</li>
<li><b>Start Trend</b>. The pen draws one point per poll of its tag.</li></ol>
<h3>Plot many values at once</h3>
<p>Add up to 20 pens per page; <b>Pages</b> keeps several 20-pen layouts and the "+" tab adds a
new page. Each pen keeps its own color (Graph Properties &gt; Colors).</p>
<h3>Detach the graph into its own window</h3>
<p>Detach pulls the trend out into a resizable, always-on-top window - put it on a second monitor
while you work in the main window.</p>
<h3>Change how the graph looks</h3>
<p><b>Graph Properties</b>: background, axis and grid colors, axis titles, Y range (fixed Min/Max
or auto). Colors are per-page.</p>
<h3>Record a run and replay it</h3>
<ol><li>In idle mode, set <b>Retention</b>, start the trend, then start <b>Recording</b>.
Samples accumulate with timestamps; once full, the oldest whole ticks are dropped and the status
reports the limit.</li>
<li>Stop, save the recording, and replay it later at any speed. The export contains retained ticks
only and records how many ticks and samples were dropped. A file without pens or samples is
rejected as an "Empty Recording"; recording without pens is refused with "No Pens".</li></ol>
<h3>Export or print a graph as evidence</h3>
<p>Export the current graph view as a PNG image or a PDF document - sized for attaching to a
fault report. The PNG/PDF shows exactly what the screen showed, axes and pens included.</p>
<h3>Related topics</h3>
<p>Trend | Tags Monitoring | Timing: How Fast Can I Poll?</p>
"""),
    ("How-To Guides: Profiles and Register Maps", """
<h2>How-To Guides: Profiles and Register Maps</h2>
<p>Recipes for reusing setup work. A profile is a saved template of a device's Address Table
ranges plus Tags; a .mbmap file is a register map from the open mbmap library.</p>
<h3>Create a local profile</h3>
<ol><li>Set up the Address Table ranges and Tags for one device.</li>
<li>Profiles tab: <b>Create New Profile</b>, choose which ranges and tags to include, name it
(a name is required - the dialog reminds you with "Enter a profile name first").</li></ol>
<h3>Apply a profile to a connection</h3>
<p>Profiles tab: select the profile, <b>Apply</b> (or Add Device from Profile from the Overview).
The profile's ranges and tags are recreated on the current connection in one step. Applying
requires that connection's tags not conflict - the same duplicate/overlap checks as Tags apply.</p>
<h3>Rename or delete a profile</h3>
<p>Profiles tab: select it, <b>Edit</b> to rename or change its contents, <b>Delete</b> to remove
it. Local profiles are files in <code>Documents/ModbusLens/Profiles</code> (see <b>Files and Folders</b>) - delete does not ask twice.</p>
<h3>Import a .mbmap register map</h3>
<p>Profiles tab: <b>Import .mbmap</b> and pick a <code>.mbmap.json</code> file. Its registers
become a profile you can apply as tags. The <b>mbmap Library</b> source lists the open online
library so you can browse and download without leaving the app.</p>
<h3>Community downloads and sharing (under development)</h3>
<p><b>Community is under development and currently disabled.</b> The Community and Share to
Community buttons are greyed out and make no network requests. Use <b>mbmap Library</b> to browse
and download register maps, or keep profiles in <b>Local</b>. Profiles downloaded by older
versions remain available locally.</p>
<h3>Related topics</h3>
<p>Device Profiles | Tags Monitoring | Files and Folders</p>
"""),
    ("How-To Guides: Diagnostics", """
<h2>How-To Guides: Diagnostics</h2>
<p>Recipes for finding out what is actually happening on the wire. Most Diagnostics-menu tools only read or listen, but <b>Diagnostic Functions</b> can change a device: Write File Record (FC 21) and Mask Write Register (FC 22) write data, and Diagnostics Restart Communications and Clear Counters (FC 08) change the device's state. Treat those like writes and read <b>Writing Safely</b> first.</p>
<h3>See the raw bytes of every request</h3>
<p>Raw Data tab: every transaction appears as a TX (to the device) or RX (from the device) line
with real wire bytes, decoded exceptions and latency. Leave it open in a second window while you
debug - File &gt; New Window.</p>
<h3>Filter the raw log</h3>
<p>The Filter box matches text over unit/function/data - type <code>03</code> to see only
holding-register reads, or a unit id to follow one device. <b>Clear Data</b> empties the log;
<b>Show Statistics</b> summarizes counts, errors and latency.</p>
<h3>Decode a frame field by field</h3>
<p>Raw Data: select a frame and open the <b>Frame Viewer</b> - it splits the frame into unit id,
function, data and (RTU) CRC with each field explained.</p>
<h3>Decode pasted hex without a device</h3>
<p>Diagnostics &gt; <b>Decode Registers</b>: paste bytes like <code>41 48 00 00</code>, pick a
byte/word order, and read every interpretation (U16..F64, HEX, binary, ASCII, BCD, bits). The
dialog is deliberately modeless - keep it open beside Raw Data.</p>
<h3>Find which Unit IDs answer</h3>
<p>Overview tab: <b>Find Unit IDs</b> sweeps Unit IDs over the existing connection. It needs a
connected device, and Tags monitoring must be stopped first so the sweep has the line to itself
(the dialog says so).</p>
<h3>Find a serial device's real settings</h3>
<p>Diagnostics &gt; <b>Serial Discovery</b>: pick the COM port, framing, a Unit ID range and a
per-trial timeout, <b>Start Scan</b>. Matches appear color-coded; select one and <b>Apply to
Device...</b> copies the found settings onto a device. <b>Export CSV...</b> keeps the sweep.</p>
<h3>Run Modbus diagnostic functions</h3>
<p>Diagnostics &gt; <b>Modbus Diagnostic Functions</b>: FC 07/08/11/12/17/20/21/22/24/43 -
exception status, loopback diagnostics, event counters, report server ID, file record read/write,
mask write, FIFO queue and device identification. Devices that do not implement one answer
exception 01 - which is itself information.</p>
<h3>Check the app's own logs</h3>
<p>Diagnostics &gt; <b>System Logs</b> shows application-level logs; <b>Clear All Logs</b> empties
them. When reporting a problem, copy the lines around the failure time.</p>
<h3>Related topics</h3>
<p>Raw Data | Data Decoder | Serial Discovery | Diagnostic Functions</p>
"""),
    ("How-To Guides: Scripting", """
<h2>How-To Guides: Scripting</h2>
<p>Recipes for the <b>Script</b> tab - line-based sequences for repeatable tests. Compile checks
syntax before anything is sent.</p>
<h3>Run your first script</h3>
<ol><li>Script tab, type <code>READ HR 1</code> (reads holding register 1 and logs its value).</li>
<li><b>Compile</b>, then <b>Run</b>. The console shows each step and its result.</li></ol>
<h3>Log a value repeatedly</h3>
<p><code>REPEAT 10</code> starts a block; put <code>LET v = HR 100</code> and <code>LOG v</code> inside it and close it with <code>END</code>. LOG prints the value to the console with
a timestamp.</p>
<h3>Write and verify with IF</h3>
<p><code>WRITE HR 1 = 3700</code>, <code>WAIT 200</code>, <code>LET v = HR 1</code>, <code>IF v == 3700 THEN LOG "OK"</code>. The IF compares the variable you just read - see the Scripting chapter for the exact expression rules and quoting.</p>
<h3>Repeat a whole sequence</h3>
<p>REPEAT takes a count and wraps any block: writes, waits, reads, IFs. Keep sequences under a
few thousand cycles for the console's sake.</p>
<h3>Use variables</h3>
<p>The Variables panel holds values captured by reads; expressions in WRITE/IF/LOG can reference
them. See <b>Scripting</b> - Expressions.</p>
<h3>Target another device</h3>
<p>The <code>DEVICE</code> command (and the Target/Device selectors) switch which connection the
script talks to - one script can poll two devices. A Server (Local) target requires the Server
tab to be running, or the run stops with "Start the Server tab before running a Server (Local)
script."</p>
<h3>Save and reuse scripts</h3>
<p><b>Open...</b> / <b>Save...</b> load and store <code>.mls</code> script files. Keep a library
of your commissioning tests - they document what you did better than memory does.</p>
<h3>Add a found value as a tag</h3>
<p><b>Add Tag</b> turns the address a script is watching into a permanent tag - useful when a
script locates an interesting register and you want it monitored from then on.</p>
<h3>Related topics</h3>
<p>Scripting | Tags Monitoring | Server Mode</p>
"""),
    ("How-To Guides: Server and Simulation", """
<h2>How-To Guides: Server and Simulation</h2>
<p>Recipes for the <b>Server</b> tab - ModbusLens as the answering device.</p>
<h3>Start a Modbus TCP slave</h3>
<ol><li>Server tab, mode Modbus TCP, port <code>5020</code> (or 502 if you must).</li>
<li><b>Start Server</b>. Point any master at this machine's IP.</li></ol>
<h3>Give the device data</h3>
<p>Data Space View: pick Holding Registers (or another space), start and count, <b>Load</b> -
then type values straight into the cells. Every typed value is immediately live for any master.
Unit ID: the server answers only requests for the configured Unit ID (default 1); a request for any other Unit ID gets no reply.</p>
<h3>Watch what a master sends</h3>
<p>Gateway Activity logs every relayed request in gateway mode; the Raw Data tab shows the same
traffic from the client side. Both together answer "what exactly does this master send?" - the
cleanest way to reverse-engineer a chatty SCADA.</p>
<h3>Front a real serial device (gateway mode)</h3>
<ol><li>Server tab: <b>Downstream Serial Device (Gateway)</b> - pick the COM port, baud, parity,
stop bits, framing. The baud must be a number and a port must be chosen; the dialog refuses
otherwise.</li>
<li>Requests the server cannot answer from its own data space are relayed to that device, replies
come back. One serial transaction at a time.</li></ol>
<h3>Run two windows side by side</h3>
<p>File &gt; <b>New Window</b>: a fully independent second window - server in one, client in the
other. Only one Server tab can run at a time across all windows (the dialog says so if you
try).</p>
<h3>Stop cleanly</h3>
<p><b>Stop Server</b> closes the listener; connected masters see their requests fail from then
on. A script targeting Server (Local) stops with it - stop scripts before stopping the
server.</p>
<h3>Related topics</h3>
<p>Server Mode | Scripting | Raw Data | Multiple Windows</p>
"""),
                                    ("FAQ", """
<h2>FAQ</h2>
<p>Short answers to the questions that come up most. Each answer links to the chapter with the
full story.</p>

<h3>Connections</h3>
<p><b>Q: Why can't I connect to 127.0.0.1:502?</b><br>
Nothing is listening there. Port 502 is where real Modbus TCP devices listen - to test without
hardware, start the <b>Server</b> tab (it defaults to port 5020) and connect to that, like
<b>Quick Start</b> does.</p>

<p><b>Q: ModbusLens connects fine, but my SCADA can't (or the other way round).</b><br>
Small devices often accept only one client at a time. Whoever connected second gets nothing
until the first disconnects. See <b>Modbus TCP Specifics</b>.</p>

<p><b>Q: Can two ModbusLens windows talk to the same device?</b><br>
Yes - each window makes its own connection. The same one-client-at-a-time limit applies on
small devices.</p>

<p><b>Q: Can I reach a serial-only device over the network?</b><br>
Yes, through a serial-to-Ethernet gateway: connect Modbus TCP to the gateway, set the gateway's
framing (often <b>RTU over TCP</b>) and use the device's serial address as Unit ID. See
<b>Connecting to a Device</b> and <b>Modbus TCP Specifics</b>.</p>

<p><b>Q: Why is the COM port "already in use"?</b><br>
One application at a time owns a serial port - close the other tool (or another ModbusLens
window that's connected on it). Every device on one line must also share one set of line
settings. See <b>RS-485 Wiring and Serial Settings</b>.</p>

<p><b>Q: What does Fast LAN Mode actually change?</b><br>
Timeout drops to 200 ms with no retries: failures surface fast instead of hanging a poll cycle.
For local networks where devices answer in milliseconds. Off by default. See
<b>Connecting to a Device</b>.</p>

<h3>Addresses and values</h3>
<p><b>Q: The datasheet says 40001 - what do I type?</b><br>
Drop the block digit: it's register number 1, and ModbusLens's default 1-based mode wants
<b>1</b>. If the values look shifted by one place, see <b>Addressing In Depth</b> - the whole
chapter exists because of this question.</p>

<p><b>Q: I read the right address but the value is garbage.</b><br>
Wrong byte order or wrong type, nine times out of ten. Open the <b>Data Decoder</b>, find the
interpretation that makes physical sense, then use that format on the tag. See
<b>Data Types and Byte Order</b>.</p>

<p><b>Q: The value is 100 times too large.</b><br>
It's a raw value needing a scale factor (2365 raw = 23.65 at 0.01). Use the tag's
<b>Scale</b> or read <b>Scaling and Engineering Units</b>.</p>

<p><b>Q: Why is my write to an Input Register refused?</b><br>
Input Registers and Discrete Inputs are read-only by definition - writable values live in
Holding Registers and Coils. The device refuses with exception 01 or 02. See
<b>The Four Data Tables</b>.</p>

<p><b>Q: What does exception 02 mean?</b><br>
"Illegal data address" - you asked for an address the device doesn't have. Usually an
off-by-one, a count running past the end of the map, or simply an address the device doesn't
implement. See <b>Function Codes and Exception Responses</b>.</p>

<p><b>Q: Two tools show different values for the same register.</b><br>
They're probably reading different offsets (addressing conventions differ between tools), or
one is showing a cached value. Compare the actual wire bytes - ModbusLens's <b>Raw Data</b>
shows exactly which offset was requested.</p>

<p><b>Q: How do I find which register holds a value I can see on the device's display?</b><br>
Change the value, then sweep with the <b>Scanner</b> and look for the register that moved with
it. See <b>Scanner</b>.</p>

<p><b>Q: Why can't I enter 65536 in 0-based mode (or vice versa)?</b><br>
The same 65536-entry table has two numberings: 0-65535 (0-based) or 1-65536 (1-based). The
mode you're in decides the range. See <b>Addressing In Depth</b>, Table 14.</p>

<h3>Monitoring and performance</h3>
<p><b>Q: How fast can I poll?</b><br>
Depends on the wire and the device - a 9600-baud serial line manages roughly 10-20 poll cycles
per second against one device; TCP is faster but the device's processor becomes the limit.
There's real arithmetic in <b>Timing: How Fast Can I Poll?</b>, and the <b>Cycle</b> readout
shows what you're actually achieving.</p>

<p><b>Q: I set a 100 ms interval but the values update slower.</b><br>
The real period is the interval plus the time one poll cycle takes on the wire. Watch the
Cycle readout; if the interval is shorter than the cycle allows, it warns you.</p>

<p><b>Q: Why did monitoring stop by itself?</b><br>
It auto-stops only when every polled tag fails for three polls in a row - read as "the
connection is gone". If it stopped because of a drop, auto-reconnect resumes it when the link
returns. See <b>Tags Monitoring</b>.</p>

<p><b>Q: A device died. Will it recover by itself?</b><br>
Yes. After a few failed cycles it's marked "Not responding, retrying every N s" (back-off
widening from 10 s to 60 s), and it rejoins automatically the moment it answers anything.
Meanwhile the other devices poll at full speed. See <b>Overview</b>.</p>

<p><b>Q: Two tags on one device can't have the same start address?</b><br>
Correct - duplicates on one device are refused or auto-moved (with a log note), because one
overlapping read per address keeps the wire clean. The same address on two different devices
is fine. See <b>Tags Monitoring</b>.</p>

<p><b>Q: What's the difference between Pause and Disconnect?</b><br>
Pause leaves the connection up but leaves the device out of monitoring (Trend pens still
read); Disconnect closes the link entirely. See <b>Overview</b>.</p>

<h3>Writes and safety</h3>
<p><b>Q: Is it safe to write?</b><br>
That depends on what's connected, not on the tool. Read the checklist in
<b>Writing Safely</b> first - read before writing, know the device, write single values
until you're sure.</p>

<p><b>Q: My write said "verified" but the value changed back.</b><br>
The device's own logic recomputed and overrode it - the write reached the register, the
program didn't agree with it. Check the setpoint's source in the device's documentation, and
see <b>Troubleshooting</b>.</p>

<p><b>Q: Can polling damage a device?</b><br>
Reading, no. Writing the same register every second to a device that saves to flash on every
write can wear it out - that's why ModbusLens never writes during monitoring, only when you
act. See <b>Writing Safely</b>.</p>

<p><b>Q: Why does writing pause monitoring for a moment?</b><br>
The safety interlock: a write and a read must not overlap on the same connection. It's a
fraction of a second per write. See <b>Tags Monitoring</b>.</p>

<p><b>Q: The write was skipped with "already matches".</b><br>
The device already held the value you asked for, so ModbusLens didn't wear the wire (or the
device's flash) for nothing. See <b>Tags Monitoring</b>.</p>

<h3>Server, scripts and files</h3>
<p><b>Q: What can the Server tab simulate?</b><br>
A full Modbus TCP slave: coils and registers you can edit live in its table, exceptions on
demand, and a gateway mode that relays to a real serial device. See <b>Server Mode</b>.</p>

<p><b>Q: Why does the Server default to port 5020?</b><br>
So it can run without admin rights and doesn't collide with a real Modbus device (or another
ModbusLens server) on 502.</p>

<p><b>Q: Where is my work saved?</b><br>
Devices, Tags and Trend pages auto-save to the app-data folder; profiles live under
Documents/ModbusLens/Profiles; sessions and CSVs go wherever you choose. Full list in
<b>Files and Folders</b>.</p>

<p><b>Q: How do I move my setup to another PC?</b><br>
Save a Session (<code>.mlsession</code>) and load it there, or copy the profiles folder plus
the app-data files listed in <b>Files and Folders</b>.</p>

<p><b>Q: Does ModbusLens use the internet?</b><br>
Only when you ask: the mbmap Library and the update check in About. Community browsing,
downloading, and sharing are disabled and make no network requests. Devices, polling, and
scripting work fully offline. See
<b>What ModbusLens Never Does</b>.</p>

<p><b>Q: How do I reset ModbusLens to a clean slate?</b><br>
Quit, delete the app-data folder (and untick Restore Last Workspace), and it starts fresh -
devices, Tags and workspace are all in those files. See <b>Files and Folders</b>.</p>

<p><b>Q: Can a script damage anything?</b><br>
A script can do everything you can do by hand, including writes - it's a for-loop over the
same actions. The same <b>Writing Safely</b> rules apply, plus one: check what device the
script targets before pressing Run.</p>
"""),
    ("Appendix A: Glossary", """
<h2>Appendix A: Glossary</h2>
<p>Terms used across this manual. Where a fuller explanation exists, it is linked.</p>
<table>
<tr><th>Term</th><th>Meaning</th></tr>
<tr><td>Client / Master</td><td>The side that sends requests: ModbusLens when you read or write. Same thing, TCP says client, serial tradition says master.</td></tr>
<tr><td>Server / Slave</td><td>The side that answers: a PLC, a meter, or ModbusLens's Server tab.</td></tr>
<tr><td>Unit ID / slave address</td><td>Number in every request naming the target device. 1-247 usual, 0 = broadcast (RTU only), 248-255 special.</td></tr>
<tr><td>Register</td><td>One 16-bit value in a device. Not "a register" in the CPU sense - a data point on the wire.</td></tr>
<tr><td>Coil</td><td>A single on/off bit you can read and write. Discrete inputs are the read-only twin.</td></tr>
<tr><td>Holding register</td><td>A 16-bit register you can read and write. Input registers are the read-only twin.</td></tr>
<tr><td>Function code (FC)</td><td>The byte that says what to do: 03 = read holding registers, 06 = write one, and so on (Appendix B).</td></tr>
<tr><td>Exception</td><td>The device's structured "no": function code + 0x80 plus a reason code (Appendix C).</td></tr>
<tr><td>PDU</td><td>Protocol data unit: function code + data, without any transport envelope.</td></tr>
<tr><td>MBAP header</td><td>The 7-byte Modbus TCP envelope: transaction id, protocol id, length, unit id.</td></tr>
<tr><td>CRC</td><td>Cyclic redundancy check - the two checksum bytes at the end of every RTU frame.</td></tr>
<tr><td>RTU</td><td>Binary Modbus over serial (RS-485/RS-232), framed by silence, protected by CRC.</td></tr>
<tr><td>ASCII</td><td>The museum-piece cousin of RTU: every byte sent as two readable characters.</td></tr>
<tr><td>RTU over TCP</td><td>A raw RTU frame inside a plain TCP connection, as many serial-to-Ethernet gateways do it.</td></tr>
<tr><td>Gateway</td><td>A box that converts Modbus TCP to Modbus RTU (or the reverse); the Unit ID routes behind it.</td></tr>
<tr><td>Poll / poll interval</td><td>One read cycle, and the rest between cycles. Set per connection in ModbusLens.</td></tr>
<tr><td>Tag</td><td>A named data point in ModbusLens: device + table + address + format + scale.</td></tr>
<tr><td>Scale factor / offset</td><td>The general rule is displayed = raw x factor + offset. ModbusLens offers Multiply by Constant (the factor) and Linear (Min/Max) (factor and offset together), plus an optional Scale factor tag that applies raw x 10^exponent first for mbmap dynamic exponents. How datasheet "resolution 0.1" becomes 230.5 V.</td></tr>
<tr><td>Byte order</td><td>How a 32/64-bit value fills its registers: ABCD, CDAB, BADC or DCBA.</td></tr>
<tr><td>0-based / 1-based</td><td>Two ways to number the same register. ModbusLens defaults to 1-based with a 0-Based switch.</td></tr>
<tr><td>Broadcast</td><td>Unit ID 0 on RTU: every slave listens, nobody answers. No TCP equivalent.</td></tr>
<tr><td>Daisy chain</td><td>The correct RS-485 topology: device after device along one pair, 120 ohm ends.</td></tr>
<tr><td>Write bound</td><td>A min/max pair ModbusLens enforces before sending a typed write value.</td></tr>
<tr><td>.mbmap</td><td>Open register-map file format; importable as a profile in the Profiles tab.</td></tr>
<tr><td>Npcap</td><td>Windows packet-capture driver needed only for ARP mode's MAC/vendor lookup.</td></tr>
</table>
<p align="center"><i>Table 32 - Glossary.</i></p>
<h3>Related topics</h3>
<p>What is Modbus? | Appendix B: Function Code Reference | Appendix D: Address Reference</p>
"""),
    ("Appendix B: Function Code Reference", """
<h2>Appendix B: Function Code Reference</h2>
<p>The function codes Modbus defines, with the request and reply sizes a correct frame must have.
Sizes are for the PDU (function + data), without unit id or transport envelope.</p>
<table>
<tr><th>FC</th><th>Name</th><th>Request carries</th><th>Reply carries</th><th>Max per request</th></tr>
<tr><td>01</td><td>Read Coils</td><td>start (2), count (2)</td><td>byte count, packed bits</td><td>2000 bits</td></tr>
<tr><td>02</td><td>Read Discrete Inputs</td><td>start (2), count (2)</td><td>byte count, packed bits</td><td>2000 bits</td></tr>
<tr><td>03</td><td>Read Holding Registers</td><td>start (2), count (2)</td><td>byte count, register values</td><td>125 registers</td></tr>
<tr><td>04</td><td>Read Input Registers</td><td>start (2), count (2)</td><td>byte count, register values</td><td>125 registers</td></tr>
<tr><td>05</td><td>Write Single Coil</td><td>address (2), value 0x0000/0xFF00 (2)</td><td>echo of the request</td><td>1 coil</td></tr>
<tr><td>06</td><td>Write Single Register</td><td>address (2), value (2)</td><td>echo of the request</td><td>1 register</td></tr>
<tr><td>07</td><td>Read Exception Status</td><td>-</td><td>status byte</td><td>-</td></tr>
<tr><td>08</td><td>Diagnostics (loopback etc.)</td><td>subfunction (2), data</td><td>echo of subfunction + data</td><td>-</td></tr>
<tr><td>11</td><td>Get Comm Event Counter</td><td>-</td><td>status (2), event count (2)</td><td>-</td></tr>
<tr><td>12</td><td>Get Comm Event Log</td><td>-</td><td>status, count, age, events</td><td>64 events</td></tr>
<tr><td>15</td><td>Write Multiple Coils</td><td>start (2), count (2), byte count, bits</td><td>start (2), count (2)</td><td>1968 coils</td></tr>
<tr><td>16</td><td>Write Multiple Registers</td><td>start (2), count (2), byte count, values</td><td>start (2), count (2)</td><td>123 registers</td></tr>
<tr><td>17</td><td>Report Server ID</td><td>-</td><td>byte count, id, run indicator</td><td>-</td></tr>
<tr><td>20</td><td>Read File Record</td><td>byte count + record requests</td><td>byte count + record data</td><td>-</td></tr>
<tr><td>21</td><td>Write File Record</td><td>byte count + record data</td><td>echo of the request</td><td>-</td></tr>
<tr><td>22</td><td>Mask Write Register</td><td>address (2), and-mask (2), or-mask (2)</td><td>echo of the request</td><td>1 register</td></tr>
<tr><td>23</td><td>Read/Write Multiple Registers</td><td>read start/cnt, write start/cnt, byte count, values</td><td>byte count, register values</td><td>121 written / 125 read</td></tr>
<tr><td>24</td><td>Read FIFO Queue</td><td>FIFO pointer address (2)</td><td>byte count, FIFO count, values</td><td>31 values</td></tr>
<tr><td>43</td><td>Read Device Identification</td><td>MEI type, device id code</td><td>conformity, objects</td><td>-</td></tr>
</table>
<p align="center"><i>Table 33 - Function codes with request/reply sizes.</i></p>
<p>FCs 07, 08, 11, 12, 17, 20, 21, 22, 24 and 43 are what <b>Modbus Diagnostic Functions</b> exposes. A device
that does not implement a code answers exception 01 (see Appendix C).</p>
<h3>Related topics</h3>
<p>Function Codes and Exception Responses | Diagnostic Functions | Appendix C: Exception Codes</p>
"""),
    ("Appendix C: Exception Codes", """
<h2>Appendix C: Exception Codes</h2>
<p>When a device answers with function code + 0x80, the next byte says why. ModbusLens decodes
these in Raw Data, the Address Table status log and Tags - the raw code is in the frame.</p>
<table>
<tr><th>Code</th><th>Spec name</th><th>Plain language</th><th>What to check</th></tr>
<tr><td>01</td><td>Illegal function</td><td>Device does not implement this function code</td><td>Wrong table? Device limited? See the datasheet's FC list</td></tr>
<tr><td>02</td><td>Illegal data address</td><td>Register does not exist in the device</td><td>Address off-by-one or beyond the map - rescan with the Scanner</td></tr>
<tr><td>03</td><td>Illegal data value</td><td>Value out of range for this register</td><td>Count too big? Value above the device's own limit?</td></tr>
<tr><td>04</td><td>Server device failure</td><td>Device failed internally while executing</td><td>Retry once; then treat as a device fault, not a link fault</td></tr>
<tr><td>05</td><td>Acknowledge</td><td>Request accepted, will take time</td><td>Long-running operation (e.g. flash write); poll later</td></tr>
<tr><td>06</td><td>Server device busy</td><td>Device is busy, try again</td><td>Slow the poll interval; something else is hammering it</td></tr>
<tr><td>08</td><td>Memory parity error</td><td>Device-side parity/check problem</td><td>Rare; check extended parity settings and device state</td></tr>
<tr><td>0A</td><td>Gateway path unavailable</td><td>Gateway cannot reach the downstream</td><td>Gateway config: serial side, unit id routing</td></tr>
<tr><td>0B</td><td>Gateway target failed</td><td>Downstream did not answer the gateway</td><td>Serial side of the gateway: wiring, settings, unit id</td></tr>
</table>
<p align="center"><i>Table 34 - Modbus exception codes and what to do.</i></p>
<p>Codes 07, 09 and 0C-0xFF are not defined as standard exceptions. 0A and 0B only come from
gateways - ModbusLens's own Server tab can produce them in gateway mode when the downstream
serial device is unreachable.</p>
<h3>Related topics</h3>
<p>Function Codes and Exception Responses | Common Problems: a Decision Table | Modbus TCP Specifics</p>
"""),
    ("Appendix D: Address Reference", """
<h2>Appendix D: Address Reference</h2>
<p>The complete mapping between what a datasheet prints and what you type in ModbusLens. The
worked version with all four tables is <b>Addressing In Depth</b>; this is the pocket card.</p>
<table>
<tr><th>Datasheet says</th><th>Means</th><th>Type in ModbusLens (default 1-based)</th></tr>
<tr><td>40101 (or 4101, or 4x101)</td><td>Holding register, 1-based #101</td><td>101</td></tr>
<tr><td>30101</td><td>Input register, 1-based #101</td><td>101</td></tr>
<tr><td>00101 / 000101</td><td>Coil, 1-based #101</td><td>101</td></tr>
<tr><td>10101 / 100101</td><td>Discrete input, 1-based #101</td><td>101</td></tr>
<tr><td>HR 100 / "register 100"</td><td>Ambiguous! often wire offset 100</td><td>101 (try 100 if off by one)</td></tr>
<tr><td>"offset 100", "address 100" in a protocol doc</td><td>Wire offset</td><td>101, or 100 with 0-Based enabled</td></tr>
</table>
<p align="center"><i>Table 35 - Datasheet labels to ModbusLens addresses.</i></p>
<p>The rule behind the table: the leading digit names the table (0 = coil, 1 = discrete input, 3 = input register, 4 = holding register), and the rest is a 1-based number - the wire
offset is that number minus one. Ranges per style: 0xxxx coils 1-9999, 1xxxx discrete inputs
1-9999, 3xxxx input registers 1-9999, 4xxxx holding registers 1-9999, extended 6-digit styles
run to 65536.</p>
<h3>Related topics</h3>
<p>Addressing Basics | Addressing In Depth | Appendix B: Function Code Reference</p>
"""),
    ("Appendix E: Data Formats", """
<h2>Appendix E: Data Formats</h2>
<p>Every format ModbusLens can display a tag or decode, with sizes and example encodings of
12.5 (a float that shows byte-order effects clearly).</p>
<table>
<tr><th>Format</th><th>Size</th><th>Range / shape</th><th>12.5 as</th></tr>
<tr><td>U16</td><td>1 register</td><td>0 - 65535</td><td>- (integer only)</td></tr>
<tr><td>S16</td><td>1 register</td><td>-32768 - 32767</td><td>-</td></tr>
<tr><td>HEX</td><td>1 register</td><td>0000 - FFFF</td><td>-</td></tr>
<tr><td>Binary</td><td>1 register</td><td>16 bits</td><td>-</td></tr>
<tr><td>U32</td><td>2 registers</td><td>0 - 4294967295</td><td>-</td></tr>
<tr><td>S32</td><td>2 registers</td><td>-2147483648 - 2147483647</td><td>-</td></tr>
<tr><td>F32 (float)</td><td>2 registers</td><td>IEEE 754 single</td><td>41 48 00 00</td></tr>
<tr><td>U64</td><td>4 registers</td><td>0 - 2^64-1</td><td>-</td></tr>
<tr><td>S64</td><td>4 registers</td><td>-2^63 - 2^63-1</td><td>-</td></tr>
<tr><td>F64 (double)</td><td>4 registers</td><td>IEEE 754 double</td><td>40 29 00 00 00 00 00 00</td></tr>
<tr><td>ASCII</td><td>2 chars / register</td><td>text packed two characters per register</td><td>-</td></tr>
<tr><td>BCD</td><td>4 bits / digit</td><td>decimal digits packed in nibbles</td><td>-</td></tr>
<tr><td>Bits</td><td>1 register</td><td>16 named flags (Bit View)</td><td>-</td></tr>
</table>
<p align="center"><i>Table 36 - Data formats ModbusLens displays and decodes.</i></p>
<p>Every multi-register format exists in four byte/word orders - ABCD (big-endian), CDAB
(word-swapped), BADC (byte-swapped) and DCBA (little-endian). The Data Decoder shows all four at
once; see <b>Data Types and Byte Order</b> for why the order matters and how to find the right
one. 12.5 in the other three orders: CDAB <code>00 00 41 48</code>, BADC <code>48 41 00 00</code>, DCBA <code>00 00 48 41</code>.</p>
<h3>Related topics</h3>
<p>Data Types and Byte Order | Data Decoder | Tags Monitoring</p>
"""),
    ("Appendix F: Serial Port and RS-485 Reference", """
<h2>Appendix F: Serial Port and RS-485 Reference</h2>
<p>Every serial parameter ModbusLens exposes, what it means, and how to pick a value. Set these
in <b>Connection Settings</b> per device (and on the Server tab for the downstream serial side of
a gateway).</p>
<table>
<tr><th>Parameter</th><th>Choices in ModbusLens</th><th>Meaning</th></tr>
<tr><td>Port</td><td>system list (COM1, /dev/ttyUSB0, ...)</td><td>the physical or USB-serial port the adapter occupies</td></tr>
<tr><td>Baud rate</td><td>1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200</td><td>bits per second on the wire; every device on the bus must match</td></tr>
<tr><td>Parity</td><td>None, Even, Odd</td><td>error-detection bit per character; RTU most often uses Even, but None with 2 stop bits is also common</td></tr>
<tr><td>Data bits</td><td>7, 8</td><td>bits per character; Modbus RTU requires 8</td></tr>
<tr><td>Stop bits</td><td>1, 2</td><td>end-of-character marking time; 2 when parity is None is a common device default</td></tr>
<tr><td>Unit ID</td><td>0 - 255</td><td>address of the slave (or gateway) on this serial line</td></tr>
</table>
<p align="center"><i>Table 37 - Serial parameters and the values ModbusLens offers.</i></p>
<h3>RS-485 wiring rules</h3>
<p>Most "serial" Modbus today is RS-485 two-wire. The bus works when you follow three rules:</p>
<p><b>1. Daisy-chain, do not star.</b> Run the cable from device to device, in and out of each
terminal. Long stubs (branches off the main run) cause reflections; star and tree layouts are
the usual cause of "works at 9600, fails at 115200".</p>
<p><b>2. Terminate the two ends only.</b> A 120 ohm resistor across A and B at each <i>end</i> of
the cable - the master's adapter and the last slave. Terminating every device (or none) is the
second most common wiring fault. Many devices have a DIP switch or jumper labelled
"termination".</p>
<p><b>3. Respect the drive limits.</b> RS-485 is specified for up to 32 unit loads on one segment
and roughly 1200 metres at low baud rates. Modern transceivers often allow more devices; the
device datasheet wins over the specification.</p>
<p>A/B polarity is forgiving: if A and B are swapped on <i>every</i> device consistently, the bus
still works. If some devices answer and others do not, check that each one's A goes to the same
conductor.</p>
<h3>Frame timing</h3>
<p>RTU devices consider a frame ended after a silent gap of 3.5 character times. At 9600 baud,
8-N-2, one character is about 1.15 ms, so the gap is about 4 ms - safe even with sloppy
transmit timing. Above 19200 baud the specification fixes the gap at 1.75 ms regardless of
speed, which is why fast links tolerate no per-byte delay. ModbusLens frames each request as a
single write so the gap requirement is met by the driver, but gateways and radio links can
still split frames - see <b>Timing: How Fast Can I Poll?</b>.</p>
<h3>Related topics</h3>
<p>RS-485 Wiring and Serial Settings | Connecting to a Device | Timing: How Fast Can I Poll? | Appendix J: Limits</p>
"""),
    ("Appendix G: Message Catalog", """
<h2>Appendix G: Message Catalog</h2>
<p>Every dialog message ModbusLens can show, what causes it, and what to do. This catalog was
compiled from the application source; the exact wording may shift slightly between versions, the
<b>window titles</b> (bold, first column) are stable and searchable.</p>
<table>
<tr><th>Dialog title</th><th>Kind</th><th>Shown when</th><th>What to do</th></tr>
<tr><td>Connect All / Connect Selected</td><td>Warning</td><td>one or more devices of a batch failed to connect; the failures are listed</td><td>read the per-device reason; check IP/port or port settings</td></tr>
<tr><td>Connection Failed</td><td>Warning</td><td>a single connect attempt failed</td><td>check the target address, port and cabling; the reason follows the device name</td></tr>
<tr><td>Connection Settings</td><td>Info</td><td>opening Connection Settings with no device added, or while every device is connected</td><td>add a device, or disconnect the one you want to change</td></tr>
<tr><td>Device Settings / Edit Device</td><td>Info</td><td>changing device settings while it is connected</td><td>disconnect the device first</td></tr>
<tr><td>Duplicate Address</td><td>Critical</td><td>auto-assign could not find a free address for a new tag</td><td>free an address or type one manually</td></tr>
<tr><td>Duplicate Addresses</td><td>Critical</td><td>starting monitoring with two tags on the same start address (blocked)</td><td>change the duplicated addresses listed</td></tr>
<tr><td>Overlapping Ranges</td><td>Warning</td><td>tags cover overlapping address ranges (allowed, but slower)</td><td>monitoring continues; merge or shift ranges for best performance</td></tr>
<tr><td>Invalid Tag Name</td><td>Warning</td><td>a tag name is empty or uses a reserved form</td><td>pick another name</td></tr>
<tr><td>Invalid Group Name</td><td>Warning</td><td>a group name is reserved</td><td>pick another name</td></tr>
<tr><td>Invalid Factor</td><td>Warning</td><td>a tag's multiply factor is zero</td><td>use any non-zero factor; 1 is neutral</td></tr>
<tr><td>Invalid Range</td><td>Warning</td><td>a tag's Raw Min and Raw Max are equal, or Trend From/To are reversed</td><td>make Raw Max larger than Raw Min; swap From/To</td></tr>
<tr><td>Unit ID</td><td>Warning</td><td>a Unit ID above 255 was entered</td><td>value is clamped to 255; enter 0 - 255</td></tr>
<tr><td>No Tag</td><td>Warning</td><td>an action (Bit View, write, pin) hit a row with no configured tag</td><td>configure the tag first</td></tr>
<tr><td>Not a Register</td><td>Warning</td><td>Bit View opened on a Coil or Discrete Input tag</td><td>Bit View needs a Holding or Input Register tag</td></tr>
<tr><td>Read-Only</td><td>Warning</td><td>attempting to write a bit inside an Input Register</td><td>Input Registers cannot be written; use a Holding Register</td></tr>
<tr><td>No Tags</td><td>Warning</td><td>starting monitoring, exporting or writing with no (valid) tags</td><td>add tags first; the message says which action</td></tr>
<tr><td>No Valid Tags</td><td>Warning</td><td>writing but no write-mode tag has a value</td><td>set tag mode to Write and enter a value</td></tr>
<tr><td>No Tag Selected</td><td>Warning</td><td>write action with no row selected</td><td>select at least one tag row</td></tr>
<tr><td>Not Connected</td><td>Warning</td><td>starting monitoring or Trend with no connection</td><td>connect a device (Overview tab, or Connect All)</td></tr>
<tr><td>Monitoring Stopped</td><td>Warning</td><td>monitoring stopped after repeated Modbus failures on every device</td><td>ModbusLens keeps retrying in the background; fix the link and reconnect</td></tr>
<tr><td>Export Failed / Error</td><td>Critical</td><td>CSV export could not write the file</td><td>check the path, permissions and free space</td></tr>
<tr><td>Export Complete</td><td>Info</td><td>tags or raw data exported successfully</td><td>-</td></tr>
<tr><td>Invalid CSV</td><td>Warning</td><td>imported CSV lacks required columns (Tag Name, Mode, Type, Address, Count, Format, Comment)</td><td>export a file first and keep its column layout</td></tr>
<tr><td>Import Complete</td><td>Info</td><td>CSV import finished; tells how many tags went into which device and what was replaced</td><td>-</td></tr>
<tr><td>Save Session / Load Session</td><td>Info</td><td>session saved or loaded successfully</td><td>-</td></tr>
<tr><td>Save Session Failed / Load Session Failed</td><td>Critical</td><td>the session file could not be written or read</td><td>check path and permissions; the OS error text is included</td></tr>
<tr><td>Invalid Session File</td><td>Warning</td><td>the loaded file is not a ModbusLens session</td><td>load a *.mlsession file</td></tr>
<tr><td>Logging Failed</td><td>Warning</td><td>the log file could not be opened for writing</td><td>close the file elsewhere (Excel keeps it locked) or choose another path</td></tr>
<tr><td>IP Configuration</td><td>Warning</td><td>network discovery asked for the adapter list but psutil is unavailable</td><td>install psutil or pick an adapter manually</td></tr>
<tr><td>Pin Values</td><td>Info</td><td>pinning values on a device that has no tags yet</td><td>add tags first</td></tr>
<tr><td>Add Device from Profile</td><td>Info</td><td>no saved profile has tags yet</td><td>create or download a profile in the Profiles tab</td></tr>
<tr><td>Find Unit IDs</td><td>Info</td><td>sweep requested while disconnected, or while Tags monitoring is running</td><td>connect first; stop Tags monitoring so the sweep has the line</td></tr>
<tr><td>Gateway Setup Failed</td><td>Warning</td><td>serial gateway start failed: no downstream COM port chosen, baud not numeric, or the port would not open</td><td>fix the downstream serial settings</td></tr>
<tr><td>Server Already Running</td><td>Warning</td><td>starting a second Server tab</td><td>stop the running server first</td></tr>
<tr><td>Server Setup Failed</td><td>Warning</td><td>the device datastore could not be built</td><td>check the devices the server should expose</td></tr>
<tr><td>Server Failed</td><td>Critical</td><td>the server could not bind its host:port</td><td>another program may own the port (5020 by default); choose another</td></tr>
<tr><td>Server Not Running</td><td>Warning</td><td>running a Server (Local) script while the Server tab is stopped</td><td>start the Server tab first</td></tr>
<tr><td>Compile Error</td><td>Warning</td><td>the script parser rejected the script</td><td>the error names the line and problem; see Scripting</td></tr>
<tr><td>Script Error</td><td>Warning</td><td>a runtime error during script execution</td><td>the error text names the instruction; fix and re-run</td></tr>
<tr><td>Compile</td><td>Info</td><td>script compiled successfully (instruction count shown)</td><td>-</td></tr>
<tr><td>Empty Script</td><td>Warning</td><td>running an empty script</td><td>add instructions</td></tr>
<tr><td>Open Failed / Save Failed</td><td>Warning</td><td>a *.mls script file could not be read or written</td><td>check the path and permissions</td></tr>
<tr><td>No Pens</td><td>Warning</td><td>starting a trend recording with no active pens</td><td>add at least one pen in Trend</td></tr>
<tr><td>Load Failed / Export Failed</td><td>Critical</td><td>a *.mltrend recording could not be read or written</td><td>check the file and permissions</td></tr>
<tr><td>Empty Recording</td><td>Warning</td><td>loaded recording has no pens or no samples</td><td>record again; keep the trend running while recording</td></tr>
<tr><td>Export Complete</td><td>Info</td><td>recording saved; reports retained and dropped ticks when the retention limit was reached</td><td>dropped samples are not included; increase Retention before a future recording if they are needed</td></tr>
<tr><td>Trend Pages</td><td>Info</td><td>creating a page beyond 10</td><td>a trend holds up to 10 pages; delete one first</td></tr>
<tr><td>Delete Page</td><td>Question</td><td>deleting a trend page</td><td>confirm; its pens go with it</td></tr>
<tr><td>Trend Stopped</td><td>Warning</td><td>every device disconnected during a trend</td><td>reconnect and restart the trend</td></tr>
<tr><td>No Pens Configured</td><td>Warning</td><td>starting the trend with no pens</td><td>add pens first</td></tr>
<tr><td>Print Failed</td><td>Warning</td><td>saving the trend graph image failed</td><td>choose a writable path</td></tr>
<tr><td>No Data</td><td>Warning</td><td>exporting raw data with no rows</td><td>capture data first</td></tr>
<tr><td>Restart Required</td><td>Question / Info</td><td>switching theme while devices are connected</td><td>ModbusLens restarts to apply the theme; disconnect first to avoid the restart</td></tr>
<tr><td>Name Required</td><td>Warning</td><td>submitting or saving a profile with no name</td><td>enter a profile name</td></tr>
<tr><td>Import .mbmap</td><td>Warning</td><td>a *.mbmap.json register map could not be imported</td><td>check the file against the mbmap format</td></tr>
<tr><td>Register Overlaps</td><td>Warning</td><td>a profile or mbmap import contains intersecting tag ranges on one device and in one register area</td><td>review Details; Cancel stops the action, Continue proceeds deliberately; declared bit fields and distinct byte/word-order interpretations of the same raw range are not flagged</td></tr>
<tr><td>Save Profile Failed / Delete Profile Failed</td><td>Critical</td><td>a profile file could not be written or deleted</td><td>check permissions in the profiles folder</td></tr>
<tr><td>Submitted (legacy)</td><td>Info</td><td>an older version submitted a profile to the Community library</td><td>Community is now under development and disabled; current versions do not submit profiles</td></tr>
<tr><td>Remove All Tags</td><td>Question</td><td>removing tags in bulk</td><td>confirm; the message states the scope (one device or all)</td></tr>
</table>
<p align="center"><i>Table 38 - Dialog messages shown by ModbusLens, their causes and remedies.</i></p>
<p>Besides dialogs, ModbusLens reports progress and errors in the <b>System Logs</b> (Diagnostics
menu) and in per-tab status lines. The log lines carry the same wording, so a search in the log
often finds the full context of a dialog you dismissed.</p>
<h3>Related topics</h3>
<p>Troubleshooting | Common Problems: a Decision Table | Diagnostics | System Logs</p>
"""),
    ("Appendix H: Keyboard Shortcuts", """
<h2>Appendix H: Keyboard Shortcuts</h2>
<p>ModbusLens is mostly mouse-driven by design (a deliberate choice so field work does not
depend on muscle memory), and defines only a few deliberate shortcuts. Everything else uses
platform-standard behaviour: Tab moves focus, Space activates a focused button, arrow keys work
inside tables and combos.</p>
<table>
<tr><th>Shortcut</th><th>Where</th><th>Action</th></tr>
<tr><td>Delete</td><td>Tags table</td><td>remove the selected tag row(s)</td></tr>
<tr><td>Ctrl+C</td><td>Tags table</td><td>copy the selected rows to the clipboard</td></tr>
<tr><td>Ctrl+C</td><td>Raw Data / Frame Viewer tables</td><td>copy the selected cells</td></tr>
<tr><td>Esc</td><td>modeless dialogs</td><td>close the dialog (Data Decoder, Find Devices, discovery windows - standard Qt behaviour)</td></tr>
</table>
<p align="center"><i>Table 39 - Keyboard shortcuts defined by ModbusLens.</i></p>
<p>Tip: every action that matters is also on a menu or toolbar with a tooltip; hover to see it.
If a table looks frozen during monitoring, remember that continuous polling owns the UI
updates - press the toolbar's pause control rather than hunting for a shortcut.</p>
<h3>Related topics</h3>
<p>Menus and Toolbars | Tags Monitoring | Raw Data</p>
"""),
    ("Appendix I: File Formats", """
<h2>Appendix I: File Formats</h2>
<p>Every file ModbusLens reads or writes, where it keeps its own files, and what the user-facing
files contain.</p>
<table>
<tr><th>File</th><th>Extension</th><th>Created by</th><th>Contents</th></tr>
<tr><td>Session</td><td><code>.mlsession</code></td><td>File &gt; Save Session / Load Session</td><td>JSON: devices with connection settings, tags with all per-tag fields, UI state</td></tr>
<tr><td>Register map (import)</td><td><code>.mbmap.json</code> or <code>.json</code></td><td>external tools; imported in Profiles</td><td>mbmap JSON register map: device name, tag list with addresses and formats</td></tr>
<tr><td>Script</td><td><code>.mls</code> (or <code>.txt</code>)</td><td>Script tab open/save</td><td>plain-text script, one instruction per line</td></tr>
<tr><td>Trend recording</td><td><code>.mltrend</code></td><td>Trend recording save/load</td><td>pens and retained sampled value series with timestamps; optional retention limit and dropped tick/sample counts (older files without metadata remain valid)</td></tr>
<tr><td>Tags CSV export</td><td><code>.csv</code></td><td>Tags tab export</td><td>columns: Tag Name, Group, Mode, Type, Address, Count, Format, Comment, Enabled, Scale Enabled, Scale Mode, Raw Min, Raw Max, Scaled Min, Scaled Max, Factor, Scale Factor, Value Type, Bit Names, Expression, Device, Unit ID (import requires at least Tag Name, Mode, Type, Address, Count, Format, Comment)</td></tr>
<tr><td>Tags CSV log</td><td><code>.csv</code></td><td>Tags tab "Log to CSV"</td><td>timestamp plus one column per polled tag; appended while monitoring runs</td></tr>
<tr><td>Trend CSV log</td><td><code>.csv</code></td><td>Trend tab "Log to CSV"</td><td>timestamp plus one column per pen</td></tr>
<tr><td>Raw data CSV</td><td><code>.csv</code></td><td>diagnostics raw-data export</td><td>captured raw rows (frames, direction, result)</td></tr>
<tr><td>Trend graph image</td><td><code>.png</code></td><td>Trend tab print/save</td><td>raster image of the graph</td></tr>
</table>
<p align="center"><i>Table 40 - Files ModbusLens reads and writes.</i></p>
<h3>Where ModbusLens keeps its own data</h3>
<p>Settings and logs live under the platform user-data directory: the
<code>ModbusLens</code> folder inside %APPDATA% on Windows, <code>~/.local/share/ModbusLens</code>
on Linux and <code>~/Library/Application Support/ModbusLens</code> on macOS. Device profiles are kept apart, in
<code>Documents/ModbusLens/Profiles</code>. Nothing is written to the
installation folder, so a normal user can never hit permission problems, and you can back up or
migrate a setup by copying this one folder.</p>
<p>All JSON and CSV files are UTF-8 text, so they diff well in version control and can be
generated or post-processed with any scripting language. The CSV layout is deliberately equal to
the export columns, so an export - edit - import round trip works for bulk tag edits.</p>
<h3>Related topics</h3>
<p>Files and Folders | Profiles and Register Maps | CSV Import and Export | Appendix G: Message Catalog</p>
"""),
    ("Appendix J: Limits", """
<h2>Appendix J: Limits</h2>
<p>Every hard limit ModbusLens enforces or inherits, in one place. When a dialog stops you, the
number behind it is listed here.</p>
<h3>Protocol limits (from the Modbus specification)</h3>
<table>
<tr><th>Quantity</th><th>Limit</th><th>Function codes affected</th></tr>
<tr><td>Coils / discrete inputs per read</td><td>2000</td><td>FC 1, FC 2</td></tr>
<tr><td>Registers per read</td><td>125</td><td>FC 3, FC 4</td></tr>
<tr><td>Registers per write</td><td>123</td><td>FC 16; FC 23 (write 121, read 125)</td></tr>
<tr><td>Coils written by bit list</td><td>1968</td><td>FC 15</td></tr>
<tr><td>Unit ID range</td><td>0 - 255</td><td>all</td></tr>
<tr><td>Register address range</td><td>0 - 65535 (per table)</td><td>all</td></tr>
</table>
<p align="center"><i>Table 41 - Modbus protocol size limits.</i></p>
<h3>ModbusLens limits and defaults</h3>
<table>
<tr><th>Setting</th><th>Range / default</th><th>Where</th></tr>
<tr><td>Tags poll interval</td><td>100 - 10000 ms, default 1000 ms</td><td>Tags tab toolbar</td></tr>
<tr><td>Overview (background) interval</td><td>100 - 10000 ms</td><td>Overview tab</td></tr>
<tr><td>Connection poll interval</td><td>Auto (Tags tab value) or 0 - 60000 ms</td><td>Connection Settings</td></tr>
<tr><td>Min. gap between requests</td><td>Auto (0 ms TCP / 5 ms serial) or 0 - 1000 ms</td><td>Connection Settings</td></tr>
<tr><td>Modbus TCP port</td><td>default 502</td><td>Connection Settings</td></tr>
<tr><td>Server listen port</td><td>default 5020</td><td>Server tab</td></tr>
<tr><td>Server unit ID</td><td>default 1</td><td>Server tab</td></tr>
<tr><td>Trend pages</td><td>up to 10 per trend</td><td>Trend tab</td></tr>
<tr><td>Live recording retention</td><td>1 - 1,000,000 whole ticks, default 10,000</td><td>Trend Record / Replay</td></tr>
<tr><td>Serial baud rates</td><td>1200 - 115200 (8 steps)</td><td>Connection Settings, Server gateway</td></tr>
</table>
<p align="center"><i>Table 42 - Application-enforced limits and defaults.</i></p>
<p>Two limits deserve explanation. <b>Duplicate start addresses are blocked</b> before monitoring
starts (identical address on two tags would race for the same registers), while <b>overlapping
ranges only warn</b> - the reads are correct, just less efficient. And the 10000 ms maximum
poll interval is a deliberate ceiling, not a protocol one; for anything slower, poll on demand
or use the Script tab's WAIT instruction.</p>
<h3>Related topics</h3>
<p>Timing: How Fast Can I Poll? | Tags Monitoring | Connecting to a Device | Server Mode | Appendix F: Serial Port and RS-485 Reference</p>
"""),
    ("Appendix K: Resources", """
<h2>Appendix K: Resources</h2>
<p>Where to go when this manual is not enough. Everything below is reachable without leaving the
app except the external specification links.</p>
<h3>Inside ModbusLens</h3>
<table>
<tr><th>Resource</th><th>Where</th><th>What it gives you</th></tr>
<tr><td>Documentation</td><td>Help &gt; Documentation</td><td>this manual, all chapters, searchable</td></tr>
<tr><td>About</td><td>Help &gt; About</td><td>version, build and licence information</td></tr>
<tr><td>System Logs</td><td>Diagnostics &gt; System Logs</td><td>timestamped log of connections, polls and errors - the first place to look when something misbehaves</td></tr>
<tr><td>Sample profiles</td><td>Profiles tab, mbmap Library</td><td>ready-made register maps for common devices; Community is under development and disabled</td></tr>
<tr><td>Profile submission (disabled)</td><td>Profiles tab</td><td>Community is under development; sharing is unavailable</td></tr>
</table>
<p align="center"><i>Table 43 - Built-in resources.</i></p>
<h3>License and support</h3>
<p>ModbusLens is free software under the Apache License 2.0 (the full text is the LICENSE file in the source repository). Bugs, questions and feature requests go to the project's Issues page at github.com/CraftParking/ModbusLens/issues - include the version from <b>Help &gt; About</b>, what you did, and the relevant lines from <b>Diagnostics &gt; System Logs</b>. Releases and the source code are at github.com/CraftParking/ModbusLens, and the website is craftparking.github.io/ModbusLens.</p>
<h3>On the website</h3>
<p>The project website mirrors this manual chapter for chapter (identical text, updated with each
release) and hosts the downloads: the Windows Setup installer, the portable executable, and the
Linux AppImage. The README in the source repository documents installation details, the Npcap
requirement for raw network diagnostics on Windows, and the data-directory locations.</p>
<h3>Modbus specifications</h3>
<p>The protocol itself is defined by free specifications maintained by the Modbus Organization
(modbus.org): the <b>Modbus Application Protocol Specification</b> (function codes, exception
codes, the size limits in Appendix J) and the <b>Modbus over Serial Line Specification</b>
(RS-485 electrical layer, frame timing, biasing and termination). For Modbus TCP, the same
organization publishes the mapping over TCP/IP; the MBAP header layout used by every gateway is
described there. For register maps of a specific device there is no central authority: the
device vendor's manual is the only source, which is why ModbusLens puts the Profiles system at
the centre of its workflow.</p>
<h3>Related topics</h3>
<p>Installing ModbusLens | Profiles and Register Maps | Appendix B: Function Code Reference | Appendix F: Serial Port and RS-485 Reference</p>
"""),
    ("Appendix L: Alphabetical Index", """
<h2>Appendix L: Alphabetical Index</h2>
<p>Topics in alphabetical order. Each entry links to the chapter that treats it in depth; where
several chapters matter, all are listed.</p>
<table>
<tr><th>Topic</th><th>Chapters</th></tr>
<tr><td>Address Table</td><td><a href="#address-table">Address Table</a> | <a href="#quick-start">Quick Start</a></td></tr>
<tr><td>Addressing (0-based vs 1-based)</td><td><a href="#addressing-basics">Addressing Basics</a> | <a href="#addressing-in-depth">Addressing In Depth</a> | <a href="#appendix-d-address-reference">Appendix D</a></td></tr>
<tr><td>Alarms (High/Low)</td><td><a href="#tags-monitoring">Tags Monitoring</a></td></tr>
<tr><td>App installation</td><td><a href="#installing-modbuslens">Installing ModbusLens</a></td></tr>
<tr><td>ASCII (Modbus ASCII)</td><td><a href="#modbus-flavours">The Three Flavours</a></td></tr>
<tr><td>Bit View</td><td><a href="#tags-monitoring">Tags Monitoring</a></td></tr>
<tr><td>Byte order (endianness)</td><td><a href="#data-types-and-byte-order">Data Types and Byte Order</a> | <a href="#appendix-e-data-formats">Appendix E</a></td></tr>
<tr><td>Coils</td><td><a href="#modbus-data-model">The Four Data Tables</a> | <a href="#function-codes">Function Codes</a></td></tr>
<tr><td>Community profiles (under development)</td><td><a href="#device-profiles">Device Profiles</a> | <a href="#how-to-guides-profiles-and-register-maps">How-To Guides: Profiles</a></td></tr>
<tr><td>Connections</td><td><a href="#connecting-to-a-device">Connecting to a Device</a> | <a href="#how-to-guides-connections">How-To Guides: Connections</a></td></tr>
<tr><td>CSV export and import</td><td><a href="#how-to-guides-tags-and-scaling">How-To Guides: Tags and Scaling</a> | <a href="#appendix-i-file-formats">Appendix I</a></td></tr>
<tr><td>Data Decoder</td><td><a href="#data-decoder">Data Decoder</a> | <a href="#data-types-and-byte-order">Data Types and Byte Order</a></td></tr>
<tr><td>Data types (formats)</td><td><a href="#data-types-and-byte-order">Data Types and Byte Order</a> | <a href="#appendix-e-data-formats">Appendix E</a></td></tr>
<tr><td>Device profiles</td><td><a href="#device-profiles">Device Profiles</a> | <a href="#how-to-guides-profiles-and-register-maps">How-To Guides: Profiles</a></td></tr>
<tr><td>Diagnostic functions</td><td><a href="#diagnostic-functions">Diagnostic Functions</a></td></tr>
<tr><td>Error messages</td><td><a href="#appendix-g-message-catalog">Appendix G: Message Catalog</a> | <a href="#troubleshooting">Troubleshooting</a></td></tr>
<tr><td>Exception codes</td><td><a href="#appendix-c-exception-codes">Appendix C</a> | <a href="#function-codes">Function Codes</a></td></tr>
<tr><td>Fast LAN Mode</td><td><a href="#connecting-to-a-device">Connecting to a Device</a> | <a href="#settings-reference">Settings Reference</a></td></tr>
<tr><td>Files and folders</td><td><a href="#files-and-folders">Files and Folders</a> | <a href="#appendix-i-file-formats">Appendix I</a></td></tr>
<tr><td>Float values</td><td><a href="#data-types-and-byte-order">Data Types and Byte Order</a> | <a href="#appendix-e-data-formats">Appendix E</a></td></tr>
<tr><td>Function codes</td><td><a href="#function-codes">Function Codes</a> | <a href="#appendix-b-function-code-reference">Appendix B</a></td></tr>
<tr><td>Gateway mode (serial to TCP)</td><td><a href="#server-mode">Server Mode</a> | <a href="#how-to-guides-server-and-simulation">How-To Guides: Server</a></td></tr>
<tr><td>Hex values</td><td><a href="#data-types-and-byte-order">Data Types and Byte Order</a> | <a href="#raw-data">Raw Data</a></td></tr>
<tr><td>Holding registers</td><td><a href="#modbus-data-model">The Four Data Tables</a></td></tr>
<tr><td>Input registers</td><td><a href="#modbus-data-model">The Four Data Tables</a></td></tr>
<tr><td>Installing</td><td><a href="#installing-modbuslens">Installing ModbusLens</a> | <a href="#appendix-k-resources">Appendix K</a></td></tr>
<tr><td>Keyboard shortcuts</td><td><a href="#keyboard-shortcuts">Keyboard Shortcuts</a> | <a href="#appendix-h-keyboard-shortcuts">Appendix H</a></td></tr>
<tr><td>Logging to CSV</td><td><a href="#how-to-guides-trending-and-recording">How-To Guides: Trending</a> | <a href="#appendix-i-file-formats">Appendix I</a></td></tr>
<tr><td>Master / slave</td><td><a href="#masters-and-slaves">Masters, Slaves, Clients and Servers</a></td></tr>
<tr><td>MBAP header</td><td><a href="#modbus-tcp-specifics">Modbus TCP Specifics</a></td></tr>
<tr><td>Modbus TCP</td><td><a href="#modbus-tcp-specifics">Modbus TCP Specifics</a> | <a href="#modbus-flavours">The Three Flavours</a></td></tr>
<tr><td>Multiple devices</td><td><a href="#overview">Overview</a> | <a href="#how-to-guides-connections">How-To Guides: Connections</a></td></tr>
<tr><td>Multiple windows</td><td><a href="#multiple-windows">Multiple Windows</a></td></tr>
<tr><td>Npcap (Windows)</td><td><a href="#installing-modbuslens">Installing ModbusLens</a></td></tr>
<tr><td>Polling and intervals</td><td><a href="#timing-and-polling">Timing: How Fast Can I Poll?</a> | <a href="#tags-monitoring">Tags Monitoring</a> | <a href="#appendix-j-limits">Appendix J</a></td></tr>
<tr><td>Port 502</td><td><a href="#modbus-tcp-specifics">Modbus TCP Specifics</a> | <a href="#appendix-j-limits">Appendix J</a></td></tr>
<tr><td>Profiles (register maps)</td><td><a href="#device-profiles">Device Profiles</a></td></tr>
<tr><td>Raw frames</td><td><a href="#raw-data">Raw Data</a> | <a href="#modbus-flavours">The Three Flavours</a></td></tr>
<tr><td>Read / write tags</td><td><a href="#writing-safely">Writing Safely</a> | <a href="#how-to-guides-reading-and-writing">How-To Guides: Reading and Writing</a></td></tr>
<tr><td>Register maps</td><td><a href="#device-profiles">Device Profiles</a> | <a href="#appendix-d-address-reference">Appendix D</a></td></tr>
<tr><td>RS-485</td><td><a href="#rs485-wiring">RS-485 Wiring and Serial Settings</a> | <a href="#appendix-f-serial-port-and-rs-485-reference">Appendix F</a></td></tr>
<tr><td>RTU framing</td><td><a href="#modbus-flavours">The Three Flavours</a> | <a href="#appendix-f-serial-port-and-rs-485-reference">Appendix F</a></td></tr>
<tr><td>Scaling</td><td><a href="#scaling-values">Scaling and Engineering Units</a> | <a href="#how-to-guides-tags-and-scaling">How-To Guides: Tags</a></td></tr>
<tr><td>Scanner (network)</td><td><a href="#scanner">Scanner</a></td></tr>
<tr><td>Scripting</td><td><a href="#scripting">Scripting</a> | <a href="#how-to-guides-scripting">How-To Guides: Scripting</a></td></tr>
<tr><td>Serial connection</td><td><a href="#rs485-wiring">RS-485 Wiring and Serial Settings</a> | <a href="#how-to-guides-connections">How-To Guides: Connections</a></td></tr>
<tr><td>Serial discovery</td><td><a href="#serial-discovery">Serial Discovery</a></td></tr>
<tr><td>Server (Modbus simulator)</td><td><a href="#server-mode">Server Mode</a> | <a href="#tutorial-5-simulate-a-device-for-your-plc-or-scada">Tutorial 5</a></td></tr>
<tr><td>Session files</td><td><a href="#appendix-i-file-formats">Appendix I</a> | <a href="#files-and-folders">Files and Folders</a></td></tr>
<tr><td>Simulator (built-in)</td><td><a href="#tutorial-1-first-read-with-the-built-in-simulator">Tutorial 1</a> | <a href="#server-mode">Server Mode</a></td></tr>
<tr><td>Tags</td><td><a href="#tags-monitoring">Tags Monitoring</a> | <a href="#address-table">Address Table</a></td></tr>
<tr><td>Trend (graphing)</td><td><a href="#trend">Trend</a> | <a href="#how-to-guides-trending-and-recording">How-To Guides: Trending</a></td></tr>
<tr><td>Troubleshooting</td><td><a href="#troubleshooting">Troubleshooting</a> | <a href="#common-problems">Common Problems</a> | <a href="#appendix-g-message-catalog">Appendix G</a></td></tr>
<tr><td>Unit IDs</td><td><a href="#unit-ids">Unit IDs</a> | <a href="#serial-discovery">Serial Discovery</a></td></tr>
<tr><td>Uninstalling</td><td><a href="#installing-modbuslens">Installing ModbusLens</a></td></tr>
<tr><td>What's new</td><td><a href="#what-s-new-in-this-version">What's New in This Version</a></td></tr>
<tr><td>Write bounds</td><td><a href="#address-table">Address Table</a> | <a href="#writing-safely">Writing Safely</a></td></tr>
<tr><td>Writes (safe practice)</td><td><a href="#writing-safely">Writing Safely</a> | <a href="#tutorial-3-write-safely">Tutorial 3</a> | <a href="#tips-and-safety">Tips &amp; Safety</a></td></tr>
</table>
<p align="center"><i>Table 44 - Alphabetical index of topics and where they are covered.</i></p>
<h3>Related topics</h3>
<p><a href="#how-to-read-this-manual">How to Read This Manual</a> | <a href="#faq">FAQ</a></p>
"""),
]


class DocumentationDialog(QDialog):
    """A simple two-pane Help viewer: topic list on the left, content on the right.

    The topic list already shows which topic is "current" via its own native selection
    highlight the moment one is picked -- there's no separate scroll-spy to add on top of
    that, since (unlike the website's single continuously-scrolled page) each topic here
    is its own freshly-loaded document in the viewer, not one long page you scroll through
    across topics."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("ModbusLens Documentation")
        self.resize(900, 650)

        layout = QVBoxLayout(self)

        splitter = QSplitter(Qt.Horizontal)

        sidebar = QWidget()
        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(6)

        search_row = QHBoxLayout()
        search_row.setSpacing(4)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search this topic...")
        self.search_input.setClearButtonEnabled(True)
        self.search_input.textChanged.connect(self._on_search_text_changed)
        # Plain Enter falls through to this and searches forward; Shift+Enter is caught by
        # the eventFilter below (consumed there, so it never also reaches returnPressed).
        self.search_input.returnPressed.connect(lambda: self._do_search(backward=False))
        self.search_input.installEventFilter(self)
        search_row.addWidget(self.search_input, 1)

        self.search_count_label = QLabel("")
        self.search_count_label.setMinimumWidth(36)
        self.search_count_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        search_row.addWidget(self.search_count_label)

        self.search_prev_btn = QPushButton("▲")
        self.search_prev_btn.setToolTip("Previous match (Shift+Enter)")
        self.search_prev_btn.setFixedWidth(28)
        self.search_prev_btn.setEnabled(False)
        self.search_prev_btn.clicked.connect(lambda: self._do_search(backward=True))
        search_row.addWidget(self.search_prev_btn)

        self.search_next_btn = QPushButton("▼")
        self.search_next_btn.setToolTip("Next match (Enter)")
        self.search_next_btn.setFixedWidth(28)
        self.search_next_btn.setEnabled(False)
        self.search_next_btn.clicked.connect(lambda: self._do_search(backward=False))
        search_row.addWidget(self.search_next_btn)

        sidebar_layout.addLayout(search_row)

        self.full_search_checkbox = QCheckBox("Full search")
        self.full_search_checkbox.setToolTip("Search every topic instead of just the one currently shown")
        self.full_search_checkbox.toggled.connect(self._on_full_search_toggled)
        sidebar_layout.addWidget(self.full_search_checkbox)

        self.topic_list = QListWidget()
        for title, _ in DOCS:
            self.topic_list.addItem(title)
        self.topic_list.currentRowChanged.connect(self._show_topic)
        sidebar_layout.addWidget(self.topic_list, 1)

        sidebar.setMaximumWidth(240)
        splitter.addWidget(sidebar)

        self.viewer = QTextBrowser()
        self.viewer.setOpenExternalLinks(True)
        splitter.addWidget(self.viewer)

        splitter.setSizes([220, 680])
        layout.addWidget(splitter, 1)

        button_row = QHBoxLayout()
        button_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        button_row.addWidget(close_btn)
        layout.addLayout(button_row)

        main_window = self.parent()
        if hasattr(main_window, "_get_input_style"):
            self.search_input.setStyleSheet(main_window._get_input_style())
        if hasattr(main_window, "_get_button_style"):
            btn_style = main_window._get_button_style(small=True)
            self.search_prev_btn.setStyleSheet(btn_style)
            self.search_next_btn.setStyleSheet(btn_style)

        # Full-search state: a flat list of (topic_index, start_pos_in_that_topic's_plain_text)
        # tuples covering every topic, plus where we currently are in it. Kept separate from the
        # single-topic path (which just drives QTextBrowser.find() directly) since jumping to a
        # match here may also need to switch which topic is loaded.
        self._full_search_matches = []
        self._full_search_index = -1
        self._navigating_full_search = False  # sidesteps _show_topic's own re-sync while
                                               # a full-search jump is the thing switching topics

        self.topic_list.setCurrentRow(0)

    def eventFilter(self, obj, event):
        """Shift+Enter for the previous match -- plain QLineEdit only exposes a single
        returnPressed signal with no modifier info, so the modifier-aware case is caught
        here instead, before it reaches (and would otherwise separately trigger)
        returnPressed's own forward-search handler."""
        if obj is self.search_input and event.type() == QEvent.Type.KeyPress:
            if (
                event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                self._do_search(backward=True)
                return True
        return super().eventFilter(obj, event)

    def _fit_images(self, html):
        """The page markup gives each figure a width (640 for diagrams, 800 for screenshots). Qt's
        viewer never scales an image down to fit, so a figure wider than the viewer would be
        clipped at the right edge: cap every width at what the viewer can show."""
        available = self.viewer.viewport().width() - 28
        if available < 300:                       # not laid out yet (first topic, before show)
            available = max(300, self.width() - 240 - 60)

        def cap(match):
            width = int(match.group(2))
            return '%s width="%d"' % (match.group(1), min(width, available))
        return _IMG_WIDTH_RE.sub(cap, html)

    def _show_topic(self, row):
        if 0 <= row < len(DOCS):
            html = DOCS[row][1]
            # Register the topic's SVG diagrams before setHtml parses the <img> tags, so
            # layout sees real pixel sizes instead of alt-text boxes. Re-rendering on every
            # topic switch is cheap (a few small SVGs) and keeps this correct even if
            # setHtml ever starts clearing the resource map.
            doc = self.viewer.document()
            for src in _IMG_SRC_RE.findall(html):
                image = _diagram_image(src)
                if image is not None:
                    doc.addResource(QTextDocument.ResourceType.ImageResource, QUrl(src), image)
            self.viewer.setHtml(self._fit_images(html))
            if self._navigating_full_search:
                # A full-search jump is what triggered this topic switch -- it'll position
                # the selection/scroll itself right after, so don't let the single-topic
                # re-sync below fight it.
                return
            if self.full_search_checkbox.isChecked():
                # Topic was changed by clicking the list directly while in full-search mode
                # -- leave the existing whole-search count/results as they are; only a
                # search-text edit or Next/Previous should recompute them in this mode.
                return
            # A search typed before switching topics stays in the box (searching the same
            # term in a different topic is a normal thing to want) -- just re-sync the
            # count/highlight against whatever's now loaded instead of clearing it.
            self._on_search_text_changed(self.search_input.text())

    def _on_full_search_toggled(self, checked):
        self.search_input.setPlaceholderText(
            "Search every topic..." if checked else "Search this topic..."
        )
        # Re-run whatever's currently typed under the new mode, so toggling the checkbox with
        # an active query switches scope immediately instead of waiting for the next keystroke.
        self._on_search_text_changed(self.search_input.text())

    def _on_search_text_changed(self, text):
        if self.full_search_checkbox.isChecked():
            self._rebuild_full_search_matches(text)
            if self._full_search_matches:
                self._go_to_full_search_match(0)
            else:
                self._set_search_status(0, 0)
            return

        cursor = self.viewer.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.viewer.setTextCursor(cursor)
        if text:
            self._do_search(backward=False)
        else:
            self._set_search_status(0, 0)

    def _do_search(self, backward):
        """Uses QTextBrowser's own find() -- native text-cursor selection, so a match is
        highlighted with the app's normal selection color (already theme-correct via the
        global QPalette, no custom highlight styling needed) and scrolled into view for
        free. find() doesn't wrap around on its own, so a failed search retries once from
        the opposite end before actually reporting no match -- Enter/Next past the last
        match cycles back to the first, matching how the website's version behaves."""
        query = self.search_input.text()
        if not query:
            return

        if self.full_search_checkbox.isChecked():
            if not self._full_search_matches:
                return
            step = -1 if backward else 1
            self._go_to_full_search_match(self._full_search_index + step)
            return

        flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
        found = self.viewer.find(query, flags)
        if not found:
            cursor = self.viewer.textCursor()
            cursor.movePosition(
                QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start
            )
            self.viewer.setTextCursor(cursor)
            found = self.viewer.find(query, flags)
        self._update_search_count(query, found)

    def _update_search_count(self, query, found):
        plain = self.viewer.toPlainText()
        total = plain.lower().count(query.lower()) if query else 0
        if not found or total == 0:
            self._set_search_status(0, 0)
            return
        cursor = self.viewer.textCursor()
        current_index = plain[: cursor.selectionStart()].lower().count(query.lower()) + 1
        self._set_search_status(current_index, total)

    def _rebuild_full_search_matches(self, query):
        """Every occurrence of query across every topic, as (topic_index, start_pos) pairs --
        start_pos is a character offset into that topic's own plain text, recomputed fresh
        here via a throwaway QTextDocument rather than by actually loading each topic into
        the visible viewer just to count. Rebuilt on every query change; 16 topics/~60KB of
        text is cheap enough to rescan on every keystroke without a debounce."""
        self._full_search_matches = []
        self._full_search_index = -1
        if not query:
            return
        lower_query = query.lower()
        for topic_index, (_title, html) in enumerate(DOCS):
            scratch = QTextDocument()
            scratch.setHtml(html)
            lower_plain = scratch.toPlainText().lower()
            start = 0
            while True:
                pos = lower_plain.find(lower_query, start)
                if pos == -1:
                    break
                self._full_search_matches.append((topic_index, pos))
                start = pos + len(lower_query)

    def _go_to_full_search_match(self, index):
        if not self._full_search_matches:
            return
        self._full_search_index = index % len(self._full_search_matches)
        topic_index, start_pos = self._full_search_matches[self._full_search_index]
        query_len = len(self.search_input.text())

        if self.topic_list.currentRow() != topic_index:
            self._navigating_full_search = True
            self.topic_list.setCurrentRow(topic_index)
            self._navigating_full_search = False

        cursor = QTextCursor(self.viewer.document())
        cursor.setPosition(start_pos)
        cursor.setPosition(start_pos + query_len, QTextCursor.MoveMode.KeepAnchor)
        self.viewer.setTextCursor(cursor)
        self.viewer.ensureCursorVisible()
        self._set_search_status(self._full_search_index + 1, len(self._full_search_matches))

    def _set_search_status(self, current, total):
        self.search_count_label.setText(f"{current}/{total}" if total else ("0/0" if self.search_input.text() else ""))
        has_matches = total > 0
        self.search_prev_btn.setEnabled(has_matches)
        self.search_next_btn.setEnabled(has_matches)
