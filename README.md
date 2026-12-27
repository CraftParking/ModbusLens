<p align="center">
  <img src="assets/modbuslens_banner.png" alt="ModbusLens Banner" width="100%">
</p>

<h1 align="center">ModbusLens</h1>
<p align="center">Free Modbus TCP &amp; RTU Client with Advanced Network Discovery &amp; Diagnostics</p>

<p align="center">
  <a href="#overview">Overview</a> |
  <a href="#highlights">Highlights</a> |
  <a href="#screenshots">Screenshots</a> |
  <a href="#features">Features</a> |
  <a href="#installation">Installation</a> |
  <a href="#notes">Notes</a> |
  <a href="#upcoming-features">Upcoming Features</a>
</p>

<p align="center">
  <a href="https://craftparking.github.io/ModbusLens/"><img src="assets/badge_website.svg" alt="Website"></a>
  <a href="https://github.com/CraftParking/ModbusLens/releases"><img src="assets/badge_releases.svg" alt="Releases"></a>
  <a href="https://github.com/nobrega8/mbmap-library"><img src="assets/badge_mbmap.svg" alt=".mbmap: supported"></a>
</p>

---

**Documentation:** read the [manual online](https://craftparking.github.io/ModbusLens/documentation.html) or download the [PDF manual](docs/ModbusLens-Manual.pdf) (150 pages, for printing or offline use).

## Overview

**ModbusLens** is a **free desktop tool** built for engineers working with **Modbus devices**, combining communication, monitoring, and network diagnostics in one place.

> Supports **Modbus TCP/IP** and **Modbus Serial**, both RTU and ASCII framing

---

## Highlights

- **Multiple devices in one window** - an Overview tab with a live card per device (status, success rate, latency, pinned values); each device has its own connection and Unit ID, and devices behind one gateway share one link. Select one or more devices in the top bar for Device Settings, Connect/Disconnect Selected, or check a card to Remove Selected
- **Per-device everything** - Tags (device tabs, Import CSV per meter), Trend pens, Raw Data filter, and a Device picker in Address Table, Script (plus a `DEVICE` command), Scanner and diagnostics
- Modbus TCP and Modbus Serial (RTU or ASCII framing) client, switchable per connection
- Fast parallel network scan, sized to your actual subnet mask - a full /24 in about a second, each hit already Modbus-verified
- Fast LAN Mode - short timeout, no retries, and an instant reachability check instead of retrying every tag when a device drops off
- Optional interface binding - pick a specific NIC so a multi-homed machine (VPN + Ethernet + Wi-Fi) connects out the one you actually chose
- ARP-based device discovery (no IP needed)
- Automatic Modbus device detection
- Continuous live scanning (no repeated manual scans)
- Clean, non-spam device listing
- Integrated diagnostics + communication
- Trend graphing with up to 20 tag-based pens, pages of 20 pens each, detachable into its own resizable, always-on-top window
- Act as a Modbus TCP slave for testing your own SCADA/PLC programs
- Talk to several devices at once from independent windows (File > New Window)
- Simple scripting for repeatable write/wait/read test sequences, against either a live device or ModbusLens's own Server simulator
- Serial Discovery: sweep common baud rate/parity/stop-bit/Unit ID combinations to find the settings a serial device actually uses
- Scanner: auto-discover which addresses actually respond on a connected device (TCP or serial)
- Modbus Diagnostic Functions: FC07/08/11/12/17/20/21/22/24/43 - exception status, diagnostics, comm event counter/log, report server ID, file record read/write, mask write register, FIFO queue, and device identification
- Save/Load Session: connection settings, Tags, Address Table range, and write bounds together in one file
- Data Decoder: paste raw hex, see it decoded as U16 through F64/HEX/binary/ASCII/BCD/bits, in all four byte/word orderings - no connection needed
- Device Profiles: save a device's Address Table range and Tags as one reusable template; browse the mbmap Library (Community is under development)
- .mbmap register maps: browse the open [mbmap library](https://github.com/nobrega8/mbmap-library) of device register maps from the Profiles tab and apply one as Tags, or import any `.mbmap.json` file
- Raw Data: every transaction's real TX/RX wire bytes, decoded exceptions, latency and statistics, plus a Frame Viewer that decodes each frame field by field
- Windows installer or portable exe, and a Linux AppImage

---

## Screenshots

### Overview - Multiple Devices
<p align="center">
  <img src="assets/Overview.png" width="90%">
</p>
<p align="center"><em>Every device at a glance - two energy meters behind one RS485-to-Ethernet gateway, each with its own Unit ID, live status, read success rate, latency and pinned values.</em></p>

### Main Interface
<p align="center">
  <img src="assets/Main_window.PNG" width="90%">
</p>
<p align="center"><em>Address Table - quick read/write grid for a contiguous register range, with live monitoring and a status log alongside it.</em></p>

### Tag Monitoring
<p align="center">
  <img src="assets/tag_address.PNG" width="90%">
</p>
<p align="center"><em>Named tags across different addresses and types, monitored and written together in one list.</em></p>

### Device Profiles
<p align="center">
  <img src="assets/Profile.png" width="90%">
</p>
<p align="center"><em>Save a device's Address Table range and Tags as a reusable profile - browse the mbmap Library; Community is under development.</em></p>

### Raw Data
<p align="center">
  <img src="assets/Raw_data.PNG" width="90%">
</p>
<p align="center"><em>Every transaction's actual wire bytes, decoded value, latency, and status - the ground truth behind whatever a Tag or Address Table row shows.</em></p>

### Trend
<p align="center">
  <img src="assets/trend.PNG" width="90%">
</p>
<p align="center"><em>Live graphing of monitored values over time, up to 20 pens per graph.</em></p>

### Server Mode
<p align="center">
  <img src="assets/server.PNG" width="90%">
</p>
<p align="center"><em>ModbusLens acting as a Modbus TCP slave, so you can test a SCADA/PLC program - or another ModbusLens window - against it without real hardware.</em></p>

### Scripting
<p align="center">
  <img src="assets/script-tab.png" width="90%">
</p>
<p align="center"><em>A write/wait/read test sequence running against the Server simulator, with the live Variables panel tracking state on the right.</em></p>

### Scanner
<p align="center">
  <img src="assets/scanner-grid.png" width="90%">
</p>
<p align="center"><em>Auto-discovering which Holding Register addresses respond on the connected device, in blocks rather than one address at a time.</em></p>

### Connection Settings
<p align="center">
  <img src="assets/connection_para.PNG" width="45%">
  <img src="assets/connection_para_serial.PNG" width="45%">
</p>
<p align="center"><em>Modbus TCP (left) and Modbus Serial RTU/ASCII (right) - one dialog, switchable per connection.</em></p>

### Find Devices
<p align="center">
  <img src="assets/serial_discovery.PNG" width="70%">
</p>
<p align="center"><em>TCP network scan and serial parameter sweep (Serial Discovery) in one shared results table, with a single Apply to Connection Settings.</em></p>

### IP Configuration
<p align="center">
  <img src="assets/ip_config_window.PNG" width="70%">
</p>
<p align="center"><em>Read-only view of this machine's own network adapters, for figuring out which one to connect from.</em></p>

### Theme
<p align="center">
  <img src="assets/Theme.png" width="70%">
</p>
<p align="center"><em>Light, Dark, or Follow System, switchable from View > Theme (takes effect after restart).</em></p>

### Network Discovery & Diagnostics
<p align="center">
  <img src="assets/network_diag.PNG" width="90%">
</p>
<p align="center"><em>ARP-based device discovery plus Modbus detection, for finding a device's IP when you don't already know it.</em></p>

---

## Features

### Modbus TCP & RTU
- Read coils, inputs, holding & input registers  
- Write single/multiple coils & registers  
- Modbus TCP (IP/Port/Unit ID) or Modbus Serial (COM port, baud, parity, stop bits, byte size, and RTU/ASCII framing) - pick per connection in Connection Settings  
- Address table for quick testing  
- Optional Min/Max write bounds per register - a write outside the range is rejected before it reaches the device, no matter if it came from the Address Table, Tags, or a Script  
- Auto-reconnect with backoff after an unexpected drop, and automatic resume of Tags monitoring once the connection recovers  
- Multiple simultaneous connections via independent windows (File > New Connection Window)  
- Optional interface binding in Connection Settings - "Auto" leaves routing to the OS (default); picking a NIC binds the outgoing TCP socket to it  
- Fast LAN Mode (Connection Settings, TCP) - 200ms timeout, no retries; on a poll failure it probes reachability once instead of paying a timeout for every remaining tag  
- Save/Load Session (File menu) - connection settings, Tags (with scaling), Address Table range, and any live write bounds together in one `.mlsession` file, not just Tags on their own (Export/Import CSV is still there for Tags-only round trips)  
- TCP Framing option (Connection Settings, TCP) - "Modbus TCP (standard)" or "RTU over TCP", for transparent serial-to-Ethernet gateways (e.g. Waveshare RS485-TO-ETH) that tunnel raw RTU frames over a plain TCP socket instead of translating them to real Modbus-TCP framing  

### Data Handling
- BOOL, U16/S16, U32/S32/F32, U64/S64/F64, HEX support  
- BOOL on a register shows the full 16-bit pattern, not just a single flag  
- Word order handling (*_SWAP), for both 32-bit and 64-bit formats  
- 0-based / 1-based addressing, selectable per Address Table range and per Tag  
- Raw hex value shown alongside the decoded value, in both the Address Table and Tags  

### Monitoring
- Real-time tag monitoring, with Read Value/Write Value/Timestamp built into the same Tags table  
- Insert new tags anywhere in the list (new tags drop in below the selected row), not just at the end  
- Drag and drop to reorder rows, preserving live values, alarm, and scaling config  
- Write to a tag while monitoring stays active, or press **Enter** in the Write Value cell to write just that row immediately - mirrors the type-and-Enter workflow classic tools like Modbus Poll use  
- Multi-select rows via Ctrl+click / Shift+click on the row-number header, for **Write Selected** across several tags at once; **Write All** writes every Write-mode tag in the list regardless of selection (both ignore the Enabled checkbox, same as the one-shot Enter write - a manual write is a deliberate action, not something Enabled's polling-pause should block)  
- A single misconfigured or failing tag doesn't stop the rest of the list from updating  
- Per-tag alarms (High/Low limits, or ON/OFF for coils/discrete/BOOL) with red highlighting  
- Engineering-unit scaling per tag - check the **Scale** box for either a linear transform (Raw Min/Max -> Scaled Min/Max, e.g. raw 0-4095 -> 0-100 PSI) or a simple multiply-by-constant factor, shown live in the **Engineering Value** column; choose whether the scaled result displays as Real or Integer  
- Tag names are validated as they're typed - letters/numbers/underscore only, no spaces, and script keywords/reserved words are rejected with a warning, since a tag's name also doubles as its reference in a Script and in Trend's pen picker  
- Per-tag **Enabled** checkbox - unchecked, a tag is skipped by continuous polling (both the Read cycle and Write-mode refresh) without deleting the row; manual actions (Write Selected, one-shot write via Enter) still work regardless  
- Column reorder (drag a header) and a show/hide picker (right-click a header) on the Tags table, so columns you don't need (e.g. Comment, Timestamp) can be hidden without touching the underlying data  
- Bit View - for a Holding/Input Register tag, right-click > **Bit View...** opens a live, per-bit breakdown of its raw value (each bit individually named and shown as 0/1), for VFD-style control/status words that pack several booleans into one register; a Bool-format tag can also expand its bits inline as rows directly under it in the Tags table. For a Holding Register (writable), each bit row gets its own Write Value cell - type 1/0 and press Enter to read-modify-write just that one bit, without touching the rest of the register  
- Log live tag values to CSV  
- CSV import/export (Enabled included as a column; older exports without it import as enabled)  

### Device Profiles
- Save a device's Address Table range and selected Tags together as one named, reusable profile (Name, Manufacturer, Type, Author) - build it once per device model, apply it to any connection to that model  
- **Create New Profile** / **Edit** / **Delete**, and double-click a profile card (or select it and press Enter) to open **View Profile** - a read-only look at its tags, each marked red/green (yellow on a Tag Group header for a mix) against your current live Tags list, so you can tell at a glance which would actually be new  
- **Apply** imports the checked tags (and the profile's Address Table range) into your live session without closing the dialog, so you can adjust the selection and apply again  
- Local profiles live under your own Documents folder (`Documents/ModbusLens/Profiles`), one file per profile  
- **Community**: under development and currently disabled; its button is greyed out in Profiles and shows an explanation on hover
- Profiles downloaded before Community was disabled remain in **Local** and keep their **Community** badge, distinguishing them from hand-made local profiles
- **mbmap Library**: search the open [.mbmap library](https://github.com/nobrega8/mbmap-library) of device register maps (meters, inverters, drives, I/O...) by vendor or model and open any map in the same preview - Apply its registers as Tags or Download it as a local profile. Names, groups, register type, data format (word order included), scale/offset, units, enum values and bit fields come over from the map; addresses follow the Tags table's current 1-based/0-based mode  
- **Import .mbmap** (Local) turns a `.mbmap.json` file on disk into a local profile, carrying an **mbmap** badge on its card  

### Raw Data
- One row per Modbus transaction: time, operation, raw value in decimal and hex, Success/Failed status, and round-trip latency  
- TX/RX Bytes - the literal bytes sent and received on the wire for that transaction (captured via pymodbus's trace hook), one level more raw than the decoded register values  
- Exception column - the decoded Modbus exception (e.g. "Illegal Data Address") when the device itself refused the request, left blank for a plain communications timeout, so the two don't just blur into the same red Failed status. Hover for a tooltip with the exception's plain-English meaning and a short list of likely causes  
- Color-coded status (green success, red failure) at a glance, same coloring as the other logs  
- Filter by tag name/address/value, and by Success/Failed status, live as new rows arrive  
- Show Statistics - total requests, success/failure counts, average/min/max response times, and a failure-cause breakdown (Connection, Timeout, Device-returned Exception, Rejected locally, Other) across everything logged, not just what's currently visible  
- Export CSV of whatever's currently visible (respects the active filter); right-click a row (or Ctrl+C) to copy selected rows as text or as raw TX/RX hex bytes  
- Capped at 1000 rows so it can't grow unbounded; oldest rows fall off automatically  
- **Frame Viewer** - an integrated panel below the table that decodes the selected transaction's TX/RX frames side by side: the MBAP header for TCP or Unit ID + CRC/LRC for RTU/ASCII, then function code, data bytes, and any exception code, plus the raw hex for both directions. Select a row by clicking or with the arrow keys/Home/End/Page Up/Page Down - either way the panel updates immediately and the table auto-scrolls to keep the selection in view, even while new transactions keep arriving. A **Hide Frame Viewer** button collapses it to give the table the full tab height without losing the last decoded frame. Every decoded field and the raw hex footer can be selected and copied - right-click or Ctrl+C.  

### Trend
- Up to 20 pens, each picked straight from your Tags list (no retyping type/address/format) - only Holding/Input Register tags with a numeric format show up, since a trend line is for continuously varying values, not on/off state  
- A pen automatically plots its tag's scaled Engineering Value if scaling is enabled for that tag, or the raw decoded value otherwise - it always follows whatever the Tags tab is currently set to show  
- **Auto Scroll** checkbox shows and controls live-following: checked, it keeps advancing to "now" as new data arrives; scrolling away, zooming, or jumping to a From/To range unchecks it automatically and the view stays exactly there however long the trend keeps running; checking it again jumps straight back to the live edge - travels with the view into the detached window too  
- A scrollbar below the graph pans through everything collected in the session, live or not  
- Hovering over the graph shows a crosshair, updates the value column per pen in the stats table below, and shows each pen's value right in the legend  
- Live stats strip (current value, min, max, average) for every active pen, over whatever's currently visible - collapsible in the detached window to give the graph more room  
- **Detach** pops the whole view into its own resizable window that stays on top of the main window - the Trend tab shows a red X while it's out; **Fixed** at the bottom of that window (or just closing it) docks it back  
- Adjustable time window, zoom in/out, and a From/To jump to a specific range  
- Graph Properties: axis titles, background/axis/grid colors, grid on/off, Y-axis auto or manual range  
- Log plotted values to CSV  
- Print to PNG or PDF  
- **Record / Replay** - captures whatever pens are currently active to a `.mltrend` file (its own format, not the CSV log) and plays it back later with Play/Pause, speed (1x/2x/4x/8x), and a scrub bar, in a separate window with a large RECORDING/REPLAY heading so a loaded replay can never be mistaken for the live view - it renders into its own chart and never touches the live Trend tab's pens or data  

### Server Mode
- Act as a Modbus TCP slave so another master can poll ModbusLens directly  
- Coils, Discrete Inputs, Holding Registers, and Input Registers are all editable live, as if you were the field device  
- Useful for testing your own SCADA/PLC program without real hardware  
- Gateway mode - instead of simulating a device, relay real requests to a real downstream serial (RTU/ASCII) device and return its actual response, turning a serial-only device into one reachable over TCP; runs only while ModbusLens stays open (an interactive bridge for testing/commissioning, not an unattended 24/7 production gateway)  
- Gateway Activity log shows every relayed request (time, direction, function, address, result), including real device exceptions and gateway-side failures (no response / downstream unreachable) passed through transparently  

### Scripting
- A small, purpose-built test-sequence language instead of embedded Python - built so a controls/automation engineer can write a test sequence without knowing how to program: no imports, no client objects, no exception handling to write, just `WRITE HR 1 = 100`. The tradeoff is deliberate - it can only do Modbus reads/writes/waits/logging/arithmetic, never arbitrary code, which is also what makes the safety limits below possible in the first place  
- `WRITE`, `READ`, `WAIT`, `LOG`, `LET`, `REPEAT...END`, `REPEAT UNTIL...END`, `IF...THEN`, `ASSERT`  
- Runs step by step without freezing the UI, with a console showing what ran  
- Target either a live connected device (Client-target) or ModbusLens's own Server simulator (Server-target), so you can dry-run a script safely before pointing it at real hardware  
- Live Variables panel next to the editor shows every `LET` variable's current value while the script runs, no extra `LOG` lines needed just to watch state  
- Assertion Results panel logs every `ASSERT` as PASS/FAIL/ERROR with the compared values - a FAIL is recorded and logged but doesn't stop the script, so a single run can report every check's outcome, not just the first failure; a genuine evaluation error (e.g. a failed read) still stops the script like any other command  
- Insert Tag menu drops a tag's name straight into the script - `WRITE <tag name> = <value>` and `READ <tag name>` (and bare tag names in expressions, e.g. `LET x = Boiler_Temp + 1`) resolve against whatever that tag is currently configured as, instead of only accepting a fixed type+address  
- An Add Tag button on the Script tab opens a popup listing every tag (any type), and picking one drops its name in at the cursor - if the tag doesn't exist yet, the popup's own Add Tag... button jumps to the Tags tab to create one  
- Live CPU usage indicator, useful for spotting a runaway loop  
- Steps never run faster than a 20ms floor, even if a script uses `WAIT 0` or skips WAIT entirely, so a typo can't flood the device or network  

### Network Diagnostics
- Fast parallel TCP discovery scan, sized to the real interface subnet mask (not just a hardcoded /24), with live Modbus verification (no Npcap needed)  
- Scan progress shows the current IP being probed, not just a percentage  
- Optional ARP Mode for MAC/vendor lookup (requires Npcap)  
- Packet capture (Npcap required)  
- Device filtering (Modbus only)  

### Serial Discovery
- Diagnostics menu tool that sweeps common baud rate/parity/stop-bit combinations - plus a Unit ID range - against a COM port to find which one a serial device actually speaks, for when its settings aren't documented  
- Opens its own short-lived connection per combination (byte size fixed at 8), so it needs the port free - disconnect ModbusLens first if it's the one holding it open  
- A **Scan for Connection Parameters...** button in Connection Settings' Serial section closes that dialog and opens Serial Discovery directly, with the COM port already filled in  

### Diagnostic Functions
- Diagnostics menu tool covering the Modbus function codes beyond basic read/write, in one function-picker dialog: FC07 Read Exception Status, FC08 Diagnostics (Loopback/Query Data, Restart Communications, Read Diagnostic Register, Clear Counters), FC11/12 Get Comm Event Counter/Log, FC17 Report Server ID, FC20/21 Read/Write File Record, FC22 Mask Write Register, FC24 Read FIFO Queue, and FC43 Read Device Information  
- Niche next to everyday polling, but a real gap for compliance/interop testing - each function needs at most a few parameters, filled in right in the dialog  

### Data Decoder
- Diagnostics > Decode Registers - a standalone "paste hex, see every interpretation" tool, no connection or live tag needed  
- Type or paste raw hex (spaces, commas, and `0x` prefixes all fine) and see it live as U16, S16, U32, S32, U64, S64, F32, F64, HEX, binary, ASCII (only shown when every byte is printable), BCD (only shown when every nibble is a valid decimal digit), and each register's individual bits  
- All four byte/word orderings - ABCD, BADC, CDAB, DCBA - switchable live with no re-typing, for figuring out which ordering makes an unfamiliar device's data actually make sense  
- Modeless - stays open alongside the Raw Data tab or an external datasheet instead of blocking the main window  

### Scanner
- Auto-discovers which addresses respond for a chosen function type (Coils/Discrete Inputs/Holding/Input Registers) over a given range - works the same way whether the current connection is TCP or serial  
- Probes the largest block the function allows first, and only narrows down address-by-address where a block doesn't fully respond - far fewer requests than checking one address at a time  
- Reuses the app's existing connection (like Address Table/Tags/Script), pausing Tags/Address Table live monitoring first so nothing else is polling the same connection at the same time  
- A configurable probe timeout keeps scanning fast over TCP; over a serial connection each probe is one bus round-trip, so a large range takes noticeably longer  
- Create Tags From Scan - after a scan finds responding addresses, pick which ranges to import and generate one new Tags-tab row per address, named with the classic 5-digit Modicon convention (e.g. `HR_40001`); an address that already has a tag of that type is skipped instead of duplicated  
- Export CSV... - save every address the scan resolved (Device, Unit ID, Function, protocol and tag address, Responds / No response / Timeout) to a CSV file; Find Devices and Serial Discovery export their found devices the same way  
- Results shown as an Excel-style color-coded grid (green = responds, red = no response, amber = timed out even after narrowing down - inconclusive, not a confirmed answer) instead of a text log, with a legend above explaining the colors; each cell labeled with its address; a large range splits into spreadsheet-style page tabs sized to fit the screen, with an adjustable text size and a colorblind-friendly color option  
- A timeout on one address narrows down and keeps scanning instead of stopping the whole range - a flaky link shouldn't cost you every result after the first bad reply  

### UI
- Light/Dark/Follow System theme, switchable from View > Theme - restarts to apply it, but never while a device is connected: it queues the switch and asks to restart only once everything is disconnected  
- Help > About has an Updates tab that checks GitHub Releases for a newer version  
- Color-coded logs (Address Table, System Logs, Script console) - writes in blue, connection events in green, errors in red  
- Ctrl+scroll wheel zooms text size in the Status Log, System Logs, and Raw Data table  

---

## Code signing

The Windows installer and portable exe are currently **not code-signed**, so Windows SmartScreen may show an "unknown publisher" warning on first run (More info > Run anyway). Every release is built from this repository by GitHub Actions, and GitHub shows a SHA-256 digest next to each release file, so you can verify your download with `Get-FileHash <file>` in PowerShell. Code signing will be added once a certificate is available.

- **Privacy:** this program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it.

## Installation

Download latest release:  
https://github.com/CraftParking/ModbusLens/releases

Three downloads are provided:

- **ModbusLens-Setup-x.x.x.exe** (recommended) - a normal Windows installer (Start Menu
  shortcut, optional desktop shortcut, uninstalls via Apps & Features). Installs to
  Program Files, so it asks for admin rights once during setup.
- **ModbusLens_vX.X.X.exe** - a portable single-file version, no installation needed. On some
  machines (non-ASCII Windows usernames, aggressive antivirus) this portable form can
  fail to start due to how it unpacks itself at runtime - if it won't launch, use the
  installer instead.
- **ModbusLens-X.X.X-x86_64.AppImage** (Linux) - no install, no root: `chmod +x` it and run it
  (on a system without FUSE, run it with `--appimage-extract-and-run`).

---

## Notes

- ARP Mode (MAC/vendor lookup) and packet capture require **Npcap** (Windows)  
  https://npcap.com/#download  
  - Enable during install:
    - WinPcap compatible mode  
    - Raw 802.11 (optional)
  - Restart the app after installing

- Scapy itself ships bundled with the app (no separate `pip install scapy` needed anymore) - Npcap is the one piece that has to be installed separately, since it's a system driver rather than something that can be packaged into the exe  

- Without Npcap, discovery still works via the fast parallel TCP scan - Npcap only adds the optional ARP Mode's MAC/vendor lookup and raw packet capture

---

## Upcoming Features

- Server tab simulating multiple devices/unit addresses at once, not just one  
- Auto-varying simulated values in Server mode (sine wave, ramp, random noise) instead of only static manually-set values  
- Raw byte injection - send a custom/malformed frame by hand, for testing non-standard device behavior or protocol compliance  
- A string/text data type, beyond the current numeric format set  
- A user-configurable UI scale/zoom factor for very high-resolution displays run at 100% OS scaling (separate from the per-log Ctrl+scroll zoom, and from OS-level HiDPI scaling, which the app already follows automatically)  

---

## Support

ModbusLens is **free software**.

If it helps you, consider supporting development:

<p>
  <a href="https://buymeacoffee.com/craftparking">
    <img src="assets/buy-me-a-coffee.png" height="45">
  </a>
</p>

Donations go strictly toward development of ModbusLens (time, tools, hardware for testing) - nothing else.

---

## Author

**Alvin (CraftParking)**