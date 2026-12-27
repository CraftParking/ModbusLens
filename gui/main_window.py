import sys
import os
import re
import subprocess
import logging
import time
import struct
import csv
import json
import math
import socket
import threading
from pathlib import Path

try:
    import psutil
except ImportError:
    psutil = None

from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QComboBox, QSpinBox, QDoubleSpinBox, QTabWidget, QGroupBox,
    QApplication, QMessageBox, QDialog, QCheckBox,
    QAbstractItemView, QFrame, QGridLayout, QSizePolicy, QMenu, QRadioButton, QInputDialog, QTabBar
)
from PySide6.QtCore import Qt, QTimer, QEvent, Signal
from PySide6.QtGui import QIcon, QActionGroup, QShortcut, QKeySequence, QColor

# Add the gui directory to the path for relative imports
sys.path.insert(0, str(Path(__file__).parent))

# Import extracted components
from widgets.status_indicator import StatusIndicator
from widgets.address_table import AddressTableWidget
from widgets.device_profiles import DeviceProfilesPanel
from widgets.tag_devices import ADD_DEVICE_SENTINEL, TAG_DEVICE_COLUMN, TAG_EXPRESSION_COLUMN
from device_manager import DeviceManagerMixin
from device_links import normalize_connection
from widgets.overview_widget import OverviewWidget, DeviceStatusBar
from widgets.trend_widget import TrendWidget
from widgets.server_widget import ServerWidget
from widgets.script_widget import ScriptWidget, validate_tag_name
from widgets.documentation_dialog import DocumentationDialog
from widgets.about_dialog import AboutDialog
from diagnostics.advanced_diagnostics import AdvancedDiagnostics
from diagnostics.diagnostics_dialogs import DiagnosticsDialogs
from diagnostics.register_scanner import RegisterScannerWidget
from diagnostics.serial_discovery import SerialDiscoveryDialog
from diagnostics.diagnostic_functions import DiagnosticFunctionsDialog
from diagnostics.data_decoder import DataDecoderDialog
from monitoring.monitoring_manager import MonitoringManager
from monitoring.shared_read_cache import SharedReadCache
from tag_store import TagRecord, TagStore
from tags_table_view import TagTableModel, TagTableView, default_format_for
from network.network_diagnostics import NetworkDiagnosticsDialog
from network.find_devices import FindDevicesDialog

from core.modbus_client import ModbusClient
from widgets.traffic_indicator import TrafficIndicator
from app_paths import resource_path, app_data_dir
from log_format import format_log_html
from gui.csv_sanitize import sanitize_csv_row, unsanitize_csv_row
from modbus_meta import (
    MULTI_WORD_FORMAT_WIDTHS, format_word_width, function_code_for, parse_value_format,
    raw_bit_pattern, swap_register_bytes,
)
import theme

__version__ = "2.4.0"

logging.basicConfig(level=logging.WARNING, format='%(levelname)s: %(message)s')


apply_theme = theme.apply_theme  # kept as a module-level name other code may reference

# Tags table Group column: the sentinel entry that opens the "new group" popup, and the
# label shown for a tag with no group assigned (stored internally as "").
ADD_GROUP_SENTINEL = "+ Add Group..."
UNGROUPED_LABEL = "(Ungrouped)"


class ModbusGUI(DeviceManagerMixin, QMainWindow):
    _open_windows = []  # keeps extra connection windows alive (see _new_connection_window)

    WATCHDOG_HEALTHY_INTERVAL_MS = 3000  # how often to check a connection that's currently fine

    # Per-connection polling settings of the active device (None = Auto); kept in step by
    # _sync_active_device. Class-level defaults so the settings dialog can always read them.
    poll_interval_ms = None
    min_gap_ms = None

    def __init__(self):
        super().__init__()

        # The theme was already applied to the QApplication in main() before this window
        # was constructed -- resolve the same mode again here so widget-level style strings
        # (built per-widget below, since QPalette/global QSS in theme.py don't reach every
        # custom-colored table/dialog) use matching colors instead of hardcoded light-only hex.
        self._theme_mode = theme.resolve_mode(theme.load_saved_mode(), QApplication.instance())
        self._c = theme.get_colors(self._theme_mode)
        self._pending_theme_mode = None  # a theme switch queued while a device was connected

        self.modbus = None
        self.connection_history = []

        # Connection parameters
        self.connection_mode = "tcp"  # "tcp" or "serial"
        self.target_ip = "127.0.0.1"
        self.target_port = 502
        self.target_unit_id = 1
        self.serial_port = "COM1"
        self.baudrate = 19200
        self.parity = "N"
        self.stopbits = 1
        self.bytesize = 8
        self.serial_framer = "rtu"  # "rtu" or "ascii"
        self.tcp_framer = "socket"  # "socket" (standard Modbus-TCP) or "rtu" (RTU-over-TCP gateways)
        # Short (~200ms) timeout, no retries, and a bare TCP reachability probe instead of
        # a full retry/timeout cycle when a poll fails -- for LANs where a real timeout
        # means "dead device," not "slow network."
        self.fast_lan_mode = False
        # None = let the OS pick the outgoing route (today's behavior); otherwise the IP of
        # the interface to bind the TCP socket to, e.g. so a VPN + Ethernet + Wi-Fi machine
        # actually goes out the NIC the user picked instead of whatever the OS defaults to.
        self.interface_ip = None

        # Tags table Groups: ordered list of every group name created so far (feature is
        # fully inert -- no header rows rendered at all -- while this stays empty), and
        # which of those groups are currently collapsed. Must exist before the Tags table
        # itself is built below, since its Group column combo reads tag_group_names.
        self.tag_group_names = []
        self.collapsed_groups = set()
        # Devices, each with its own connection + Unit ID (see device_manager.py). Filled
        # by _init_devices() at the end of __init__ -- a fresh install seeds one, but zero
        # is a valid, reachable state once the user removes every device.
        self.tag_devices = []
        self.active_device = None
        self._device_selectors = []  # every tab's DeviceSelector (see widgets/device_selector.py)
        self._tag_device_filter = None  # Tags device tab: None = All, else a device name

        # Shared between Tag Monitoring's poll worker and Trend's own poll timer so the
        # exact same register range configured in both doesn't cost two wire round-trips
        # every cycle -- see shared_read_cache.SharedReadCache.
        self._shared_read_cache = SharedReadCache()

        # The Tags table's data, independent of the cell widgets (see tag_store.py).
        # The widgets render it and collect edits into it; everything that READS tag
        # data goes through it.
        self.tag_store = TagStore()

        # Initialize extracted components
        self.advanced_diagnostics = AdvancedDiagnostics()
        self.diagnostics_dialogs = DiagnosticsDialogs(self)
        self.monitoring_manager = MonitoringManager(self)
        self.network_diagnostics = NetworkDiagnosticsDialog(self)
        self.serial_discovery = SerialDiscoveryDialog(self)
        self.find_devices = FindDevicesDialog(self)
        
        self._updating_tag_table = False
        self._active_ranges = []
        # Guards _active_ranges' check-then-mutate sequence in
        # _reserve_range/_release_range. Reservation decisions are made from more than
        # one thread (Tag Monitoring's poll worker runs continuously alongside
        # Address Table/Trend's GUI-thread polls), so the check-then-set here needs a
        # real lock, not just GIL-assisted luck. (There used to be a global _modbus_busy
        # flag here too -- one wire, one flag -- until the per-link interlock replaced
        # it: see _reserve_range.)
        self._active_ranges_lock = threading.Lock()
        # Opt-out of the per-write confirm dialog, scoped to the current connection --
        # reset on every new connect() so it can't silently stay suppressed for months
        # the way SafetyWarningDialog's permanent "don't show again" can (see notes.md).
        self._write_confirm_suppressed = False
        # Rows currently painted as selected in the Tags table (see
        # _on_tag_table_selection_changed) -- tracked separately from Qt's own
        # selection model because every cell is a setCellWidget(), which paints over
        # QTableWidget's normal ::item:selected background, so selection was
        # otherwise invisible.
        self._highlighted_tag_rows = set()
        # Open Bit View dialogs (see BitViewDialog), keyed by the Tags row they're
        # showing -- at most one dialog per row, closed outright on any row-index-shifting
        # change (reorder/regroup/remove) rather than re-keyed, since those are rare
        # manual actions and a stale dialog silently showing the wrong tag would be worse.
        self._bit_view_dialogs = {}
        self.monitoring_active = False
        self.tag_address_one_based = True
        
        self.monitoring_timer = QTimer(self)
        self.monitoring_timer.timeout.connect(self._update_monitored_data)
        self.write_poll_timer = QTimer(self)
        self.write_poll_timer.timeout.connect(self._update_write_tag_values)

        # Redraws every expanded inline Bit View row's Read Value from tag_last_raw --
        # same 300ms cadence and independence from monitoring_active as BitViewDialog's own
        # timer, just shared across every expanded row instead of one timer per dialog.
        self._bit_child_last_raw = {}
        self._tag_bulk_loading = False   # true while an import or grouped rebuild re-adds rows in bulk
        self._tag_bulk_last_visible = None  # parent row -> last raw seen, to skip no-op redraws
        self._bit_child_refresh_timer = QTimer(self)
        self._bit_child_refresh_timer.timeout.connect(self._refresh_bit_child_rows)
        self._bit_child_refresh_timer.start(300)

        # Auto-reconnect: watches the connection after a successful connect() and, if it
        # drops unexpectedly (not via the user clicking Disconnect), retries with backoff
        # until it's healthy again.
        self._reconnect_watchdog_timer = QTimer(self)
        self._reconnect_watchdog_timer.setSingleShot(True)
        self._reconnect_watchdog_timer.timeout.connect(self._check_connection_watchdog)
        self._monitoring_paused_by_disconnect = False

        self.diagnostics_dialogs.setup_diagnostics_widgets()  # Initialize diagnostics widgets early, the Raw Data tab needs them

        self._setup_window()
        self._setup_menu()
        self._setup_central_widget()
        self._setup_status_bar()
        self._connect_signals()
        self._load_settings()
        self._init_devices()
        self._init_workspace()
        
    def _setup_window(self):
        """Setup main window properties."""
        self.setWindowTitle("ModbusLens - Modbus Client/Server")
        self.setGeometry(100, 100, 1200, 800)
        self.setMinimumSize(1000, 700)

        # Set application icon if available
        icon_path = resource_path("assets", "icon.ico")
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

    def _setup_menu(self):
        """Setup menu bar."""
        menubar = self.menuBar()

        # File menu
        file_menu = menubar.addMenu("&File")
        file_menu.addAction("New Window", self._new_connection_window)
        file_menu.addSeparator()
        file_menu.addAction("New Session", self._new_session)
        file_menu.addAction("Save Session", self._save_session)
        file_menu.addAction("Load Session", self._load_session)
        file_menu.addSeparator()
        restore_action = file_menu.addAction("Restore Last Workspace on Startup")
        restore_action.setCheckable(True)
        restore_action.setChecked(self._restore_workspace_enabled())
        restore_action.toggled.connect(self._set_restore_workspace_enabled)
        file_menu.addSeparator()
        file_menu.addAction("Exit", self.close)

        # View menu
        view_menu = menubar.addMenu("&View")
        theme_menu = view_menu.addMenu("Theme")
        theme_group = QActionGroup(self)
        theme_group.setExclusive(True)
        saved_mode = theme.load_saved_mode()
        self._theme_actions = {}
        for mode, label in (("light", "Light"), ("dark", "Dark"), ("system", "Follow System")):
            action = theme_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(mode == saved_mode)
            action.triggered.connect(lambda checked, m=mode: self._set_theme_mode(m))
            theme_group.addAction(action)
            self._theme_actions[mode] = action

        # Tools menu
        tools_menu = menubar.addMenu("&Tools")
        tools_menu.addAction("Device Settings...", self._device_settings_clicked)
        tools_menu.addSeparator()
        tools_menu.addAction("IP Configuration", self._show_ip_config)
        tools_menu.addSeparator()
        tools_menu.addAction("Show Safety Warning Again", self._show_safety_warning_again)

        # Diagnostics menu
        diagnostics_menu = menubar.addMenu("&Diagnostics")
        diagnostics_menu.addAction("Find Devices", self._find_devices)
        diagnostics_menu.addAction("Network Discovery & Diagnostics", self._network_diagnostics)
        diagnostics_menu.addAction("Serial Discovery", self._serial_discovery)
        diagnostics_menu.addAction("Modbus Diagnostic Functions", self._show_diagnostic_functions)
        diagnostics_menu.addAction("Decode Registers", self._show_data_decoder)
        diagnostics_menu.addSeparator()
        diagnostics_menu.addAction("System Logs", self._show_diagnostics_logs)
        diagnostics_menu.addSeparator()
        diagnostics_menu.addAction("Clear All Logs", self._clear_diagnostics_logs)

        # Help menu
        help_menu = menubar.addMenu("&Help")
        help_menu.addAction("Documentation", self._show_documentation)
        help_menu.addAction("About", self._show_about)

    def _setup_central_widget(self):
        """Setup the main central widget with modern layout."""
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(10)

        # Top section: Connection and status (fixed height)
        self._setup_connection_section(main_layout)
        
        # Add stretch to allow proper resizing
        main_layout.addStretch(0)

        # Operations section (expands to fill available space)
        self._setup_operations_section(main_layout)

    def _setup_connection_section(self, parent_layout):
        """Setup compact connection bar."""
        connection_frame = QFrame()
        connection_frame.setObjectName("connectionBar")
        connection_frame.setStyleSheet(f"""
            QFrame#connectionBar {{
                background-color: {self._c["surface"]};
                border: 1px solid {self._c["border_light"]};
                border-radius: 6px;
            }}
        """)
        connection_frame.setFixedHeight(50)

        main_layout = QHBoxLayout(connection_frame)
        main_layout.setContentsMargins(15, 5, 15, 5)
        main_layout.setSpacing(15)

        # 1. Status Section (Left)
        # The classic single-connection indicator/label are still updated by older code
        # paths, but the bar now shows every device instead (DeviceStatusBar).
        self.status_indicator = StatusIndicator(dark=(self._theme_mode == "dark"))
        self.status_indicator.setVisible(False)
        main_layout.addWidget(self.status_indicator)
        self.device_status_bar = DeviceStatusBar(self)
        main_layout.addWidget(self.device_status_bar, 1)

        # Separator
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setFrameShadow(QFrame.Sunken)
        sep.setStyleSheet(f"color: {self._c['border_light']};")
        sep.setVisible(False)
        main_layout.addWidget(sep)

        # 2. Connection Info Label
        self.connection_info_label = QLabel()
        self.connection_info_label.setStyleSheet(f"color: {self._c['text_dim']}; font-weight: 500; font-size: 12px;")
        self._update_connection_info()
        self.connection_info_label.setVisible(False)
        main_layout.addWidget(self.connection_info_label)

        # 3. Control Buttons
        self.settings_btn = QPushButton("Device Settings")
        self.settings_btn.setToolTip("Connection settings of a device (pick one when there are several,"
                                     " or select exactly one in the top bar first)")
        self.settings_btn.setFixedSize(110, 30)
        self.settings_btn.setStyleSheet(self._get_button_style(small=True))
        self.settings_btn.clicked.connect(self._device_settings_clicked)
        main_layout.addWidget(self.settings_btn)

        self.connect_selected_btn = QPushButton("Connect Selected")
        self.connect_selected_btn.setToolTip("Connect the device(s) selected in the top bar")
        self.connect_selected_btn.setFixedSize(130, 30)
        self.connect_selected_btn.setStyleSheet(self._get_button_style(small=True))
        self.connect_selected_btn.setEnabled(False)
        self.connect_selected_btn.clicked.connect(self._connect_selected)
        main_layout.addWidget(self.connect_selected_btn)

        self.disconnect_selected_btn = QPushButton("Disconnect Selected")
        self.disconnect_selected_btn.setToolTip("Disconnect the device(s) selected in the top bar")
        self.disconnect_selected_btn.setFixedSize(140, 30)
        self.disconnect_selected_btn.setStyleSheet(self._get_button_style(small=True))
        self.disconnect_selected_btn.setEnabled(False)
        self.disconnect_selected_btn.clicked.connect(self._disconnect_selected)
        main_layout.addWidget(self.disconnect_selected_btn)

        self.connect_btn = QPushButton("Connect All")
        self.connect_btn.setFixedSize(100, 30)
        self.connect_btn.setStyleSheet(self._get_button_style(small=True))
        main_layout.addWidget(self.connect_btn)

        self.disconnect_btn = QPushButton("Disconnect All")
        self.disconnect_btn.setFixedSize(110, 30)
        self.disconnect_btn.setStyleSheet(self._get_button_style(small=True))
        self.disconnect_btn.setEnabled(False)
        main_layout.addWidget(self.disconnect_btn)

        parent_layout.addWidget(connection_frame)

    def _update_connection_info(self):
        """Update the connection info label text."""
        if hasattr(self, 'connection_info_label'):
            self.connection_info_label.setText(f"{self._target_description()} (Unit {self.target_unit_id})")

    def _target_description(self):
        if self.connection_mode == "serial":
            framer_label = "ASCII" if self.serial_framer == "ascii" else "RTU"
            return f"{self.serial_port} @ {self.baudrate} baud ({framer_label})"
        if self.tcp_framer == "rtu":
            return f"{self.target_ip}:{self.target_port} (RTU over TCP)"
        return f"{self.target_ip}:{self.target_port}"

    def _build_connection_string(self):
        """Serialize the current connection settings for the Recent Connections history."""
        if self.connection_mode == "serial":
            return (
                f"serial:{self.serial_port}:{self.baudrate}:{self.parity}:"
                f"{self.bytesize}:{self.stopbits}:{self.target_unit_id}:{self.serial_framer}"
            )
        return f"{self.target_ip}:{self.target_port}:{self.target_unit_id}:{self.tcp_framer}"

    def _record_connection_history(self):
        """Push the current connection settings to the front of Recent Connections,
        deduping any existing identical entry. Shared by a successful Connect and by
        Save Settings alone, so history stays current either way instead of only
        updating on a live connect."""
        connection_string = self._build_connection_string()
        if connection_string in self.connection_history:
            self.connection_history.remove(connection_string)
        self.connection_history.insert(0, connection_string)
        self.connection_history = self.connection_history[:10]

    def _setup_operations_section(self, parent_layout):
        """Setup operations section with full height for address tables."""
        # Tab widget for operations
        self.tab_widget = QTabWidget()
        self.tab_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.tab_widget.setStyleSheet(f"""
            QTabWidget::pane {{
                border: 1px solid {self._c["border"]};
                background-color: {self._c["surface"]};
            }}
            QTabBar::tab {{
                background-color: {self._c["surface_alt"]};
                color: {self._c["text_secondary"]};
                padding: 8px 16px;
                border: 1px solid {self._c["border"]};
                margin-right: 2px;
            }}
            QTabBar::tab:selected {{
                background-color: {self._c["surface"]};
                color: {self._c["text_secondary"]};
                border-bottom: 1px solid {self._c["surface"]};
            }}
            QTabBar::tab:hover {{
                background-color: {self._c["hover_strong"]};
            }}
        """)

        # Overview tab -- every device on this connection at a glance (first tab).
        self.overview_widget = OverviewWidget(self)
        self.tab_widget.addTab(self.overview_widget, "Overview")

        # Address Table tab (ModScan-like interface)
        self._setup_address_table_tab()

        # Profiles tab (Device Profile system, roadmap phase 3) -- sits between Address
        # Table and Tags since a profile is a saved template of both together.
        self._setup_profiles_tab()

        # Monitoring tab
        self._setup_monitoring_tab()

        # Raw Data tab
        self._setup_raw_data_tab()

        # Trend tab
        self._setup_trend_tab()

        # Server tab
        self._setup_server_tab()

        # Script tab
        self._setup_script_tab()

        # Scanner tab
        self._setup_register_scanner_tab()

        # Connect tab change signal for interlock
        self.tab_widget.currentChanged.connect(self.on_tab_changed)

        parent_layout.addWidget(self.tab_widget)
        parent_layout.setStretchFactor(self.tab_widget, 1)  # Make tab widget expand

    def _setup_address_table_tab(self):
        """Setup Address Table tab with ModScan-like interface."""
        # Create the address table widget
        self.address_table_widget = AddressTableWidget(self)
        self.tab_widget.addTab(self.address_table_widget, "Address Table")

    def _setup_profiles_tab(self):
        """Setup Profiles tab: Device Profiles (roadmap phase 3) -- a named, reusable
        template of Address Table ranges + Tags for a specific device model, applied
        to any connection in one step instead of rebuilding it by hand. Local profiles
        are a real save/apply/rename/delete flow stored on disk; Community-shared
        profiles are a later phase, still a placeholder. Placed between Address Table
        and Tags since a profile covers both together."""
        self.device_profiles_widget = DeviceProfilesPanel(self)
        self.tab_widget.addTab(self.device_profiles_widget, "Profiles")

    def _setup_trend_tab(self):
        """Setup Trend tab with live/historical multi-pen graphing."""
        self.trend_widget = TrendWidget(self)
        self.tab_widget.addTab(self.trend_widget, "Trend")

    def _setup_server_tab(self):
        """Setup Server tab (Modbus TCP slave simulator)."""
        self.server_widget = ServerWidget(self)
        self.tab_widget.addTab(self.server_widget, "Server")

    def _setup_script_tab(self):
        """Setup Script tab (WRITE/READ/WAIT/REPEAT/IF test sequences)."""
        self.script_widget = ScriptWidget(self)
        self.tab_widget.addTab(self.script_widget, "Script")

    def _setup_register_scanner_tab(self):
        """Setup Scanner tab (register address / serial parameter auto-discovery)."""
        self.register_scanner_widget = RegisterScannerWidget(self)
        self.tab_widget.addTab(self.register_scanner_widget, "Scanner")

    def _setup_monitoring_tab(self):
        """Setup monitoring tab with real-time data display."""
        monitor_widget = QWidget()
        layout = QVBoxLayout(monitor_widget)
        layout.setSpacing(10)
        layout.setContentsMargins(10, 10, 10, 10)

        # Control buttons section
        control_group = QGroupBox("Monitoring Controls")
        control_group.setStyleSheet(self._get_groupbox_style())
        control_layout = QVBoxLayout(control_group)
        control_layout.setSpacing(10)
        control_layout.setContentsMargins(15, 15, 15, 15)

        # First row: Monitoring buttons
        buttons_layout = QHBoxLayout()
        buttons_layout.setSpacing(10)

        self.tag_start_monitoring_btn = QPushButton("Start Monitoring")
        self.tag_start_monitoring_btn.setStyleSheet(self._get_button_style())
        self.tag_start_monitoring_btn.setEnabled(False)  # Initially disabled until connection
        self.tag_start_monitoring_btn.setMinimumWidth(120)
        buttons_layout.addWidget(self.tag_start_monitoring_btn)

        self.tag_stop_monitoring_btn = QPushButton("Stop Monitoring")
        self.tag_stop_monitoring_btn.setStyleSheet(self._get_button_style())
        self.tag_stop_monitoring_btn.setEnabled(False)
        self.tag_stop_monitoring_btn.setMinimumWidth(120)
        buttons_layout.addWidget(self.tag_stop_monitoring_btn)

        self.write_selected_btn = QPushButton("Write Selected")
        self.write_selected_btn.setStyleSheet(self._get_button_style())
        self.write_selected_btn.setMinimumWidth(120)
        buttons_layout.addWidget(self.write_selected_btn)

        self.write_all_btn = QPushButton("Write All")
        self.write_all_btn.setStyleSheet(self._get_button_style())
        self.write_all_btn.setMinimumWidth(120)
        buttons_layout.addWidget(self.write_all_btn)

        self.tags_log_btn = QPushButton("Log to CSV")
        self.tags_log_btn.setStyleSheet(self._get_button_style())
        self.tags_log_btn.setMinimumWidth(120)
        buttons_layout.addWidget(self.tags_log_btn)

        # Add stretch to push interval controls to the right
        buttons_layout.addStretch()

        # Interval controls
        interval_label = QLabel("Interval (ms):")
        interval_label.setStyleSheet(f"color: {self._c['text_secondary']}; font-weight: normal;")
        buttons_layout.addWidget(interval_label)

        self.tag_monitoring_interval = QSpinBox()
        self.tag_monitoring_interval.setRange(100, 10000)
        self.tag_monitoring_interval.setValue(1000)
        self.tag_monitoring_interval.setStyleSheet(self._get_input_style())
        self.tag_monitoring_interval.setMinimumWidth(80)
        buttons_layout.addWidget(self.tag_monitoring_interval)

        # Live readout of what polling actually achieves (fed by MonitoringManager at
        # each cycle's end): the last cycle's wire time and the resulting poll rate for
        # the fastest link, plus a warning when the interval can't be met. "--" until
        # the first cycle of a monitoring session has finished.
        self._cycle_readout_label = QLabel("Cycle --")
        self._cycle_readout_label.setStyleSheet(f"color: {self._c['text_secondary']}; font-weight: normal;")
        self._cycle_readout_label.setToolTip(
            "How long one poll cycle actually took on the wire and how often the\n"
            "fastest link is really polled (period = cycle time + interval)."
        )
        buttons_layout.addWidget(self._cycle_readout_label)

        self.tag_offset_checkbox = QCheckBox("0-Based Addressing")
        self.tag_offset_checkbox.setToolTip("When enabled, use 0-based addressing (tag address 0 is sent as protocol offset 0)")
        # Purely a local address-interpretation preference (see _on_tag_address_mode_changed --
        # it only touches spinbox ranges/table cells, never self.modbus), so it doesn't need a
        # live connection to be safe to use. Only monitoring being actively in progress disables
        # it (via _set_tag_editor_enabled), same as Add/Remove Tag and the tag editor columns.
        self.tag_offset_checkbox.toggled.connect(self._on_tag_address_mode_changed)
        buttons_layout.addWidget(self.tag_offset_checkbox)

        control_layout.addLayout(buttons_layout)
        layout.addWidget(control_group)

        # Tag manager table (Excel-style)
        tag_group = QGroupBox("Tags")
        tag_group.setStyleSheet(self._get_groupbox_style())
        tag_layout = QVBoxLayout(tag_group)
        tag_layout.setSpacing(10)
        tag_layout.setContentsMargins(15, 25, 15, 15)  # Extra top margin for title

        self._tag_model = TagTableModel(self)
        self.monitoring_tag_table = TagTableView(self._tag_model, self)
        self._update_tag_address_header()
        self.monitoring_tag_table.horizontalHeader().setStretchLastSection(True)
        self.monitoring_tag_table.setColumnWidth(12, 130)
        self._update_tag_name_column_width()
        self.monitoring_tag_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.monitoring_tag_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.monitoring_tag_table.customContextMenuRequested.connect(self._show_tag_context_menu)
        # Column drag-reorder is purely a display preference -- every cell lookup elsewhere
        # addresses columns by their stable logical index (cellWidget(row, col)), which Qt
        # keeps unchanged when a user drags a column to a new visual position, so this needs
        # none of the snap-back-and-rebuild machinery the row reorder above does (there, row
        # order is semantically meaningful).
        self.monitoring_tag_table.horizontalHeader().setSectionsMovable(True)
        self.monitoring_tag_table.horizontalHeader().moveSection(TAG_DEVICE_COLUMN, 1)
        # Expression sits right after Mode; only shown once a Calc tag exists.
        header = self.monitoring_tag_table.horizontalHeader()
        header.moveSection(header.visualIndex(TAG_EXPRESSION_COLUMN), header.visualIndex(2) + 1)
        self.monitoring_tag_table.setColumnWidth(TAG_EXPRESSION_COLUMN, 220)
        self.monitoring_tag_table.setColumnHidden(TAG_EXPRESSION_COLUMN, True)
        self.monitoring_tag_table.setColumnHidden(TAG_DEVICE_COLUMN, True)  # until a device exists
        self.monitoring_tag_table.horizontalHeader().setContextMenuPolicy(Qt.CustomContextMenu)
        self.monitoring_tag_table.horizontalHeader().customContextMenuRequested.connect(self._show_tag_column_picker)
        self.monitoring_tag_table.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.monitoring_tag_table.setMinimumHeight(200)  # Ensure minimum height
        self.monitoring_tag_table.setMaximumHeight(16777215)  # Remove maximum height constraint
        
        # Ensure proper scrolling
        self.monitoring_tag_table.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.monitoring_tag_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.monitoring_tag_table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.monitoring_tag_table.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel) 
        self.monitoring_tag_table.setStyleSheet(self._get_table_style())
        self.monitoring_tag_table.selectionModel().selectionChanged.connect(self._on_tag_table_selection_changed)
        # One tab per device -- a filter over the single Tags table, not separate tables
        # (scaling/bit names/groups are all keyed by table row). Hidden until a device exists.
        self.tag_device_tabs = QTabBar()
        self.tag_device_tabs.setExpanding(False)
        self.tag_device_tabs.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tag_device_tabs.customContextMenuRequested.connect(self._show_tag_device_tab_menu)
        self.tag_device_tabs.currentChanged.connect(self._on_tag_device_tab_changed)
        self.tag_device_tabs.setVisible(False)
        tag_layout.addWidget(self.tag_device_tabs)
        tag_layout.addWidget(self.monitoring_tag_table)
        tag_layout.setStretchFactor(self.monitoring_tag_table, 1)  # Make table expand

        first_row_layout = QHBoxLayout()
        first_row_layout.setSpacing(10)
        first_row_layout.setContentsMargins(0, 10, 0, 5)
        
        self.add_tag_btn = QPushButton("Add Tag")
        self.add_tag_btn.setStyleSheet(self._get_button_style())
        self.add_tag_btn.setMinimumWidth(100)
        first_row_layout.addWidget(self.add_tag_btn)

        self.add_device_btn = QPushButton("Add Device")
        self.add_device_btn.setStyleSheet(self._get_button_style())
        self.add_device_btn.setMinimumWidth(100)
        self.add_device_btn.setToolTip("Add another device -- its own name, connection and Unit ID (e.g. a second meter behind the same gateway)")
        self.add_device_btn.clicked.connect(lambda: self._add_tag_device_interactive())
        first_row_layout.addWidget(self.add_device_btn)

        self.remove_tag_btn = QPushButton("Remove Selected Tag")
        self.remove_tag_btn.setStyleSheet(self._get_button_style())
        self.remove_tag_btn.setEnabled(False)
        self.remove_tag_btn.setMinimumWidth(150)
        first_row_layout.addWidget(self.remove_tag_btn)

        self.remove_all_tags_btn = QPushButton("Remove All Tags")
        self.remove_all_tags_btn.setStyleSheet(self._get_button_style())
        self.remove_all_tags_btn.setEnabled(False)
        self.remove_all_tags_btn.setMinimumWidth(120)
        first_row_layout.addWidget(self.remove_all_tags_btn)

        first_row_layout.addStretch()

        csv_row_layout = QHBoxLayout()
        csv_row_layout.setSpacing(10)
        csv_row_layout.setContentsMargins(0, 5, 0, 10)
        
        self.export_csv_btn = QPushButton("Export CSV")
        self.export_csv_btn.setStyleSheet(self._get_button_style())
        self.export_csv_btn.setMinimumWidth(100)
        csv_row_layout.addWidget(self.export_csv_btn)

        self.import_csv_btn = QPushButton("Import CSV")
        self.import_csv_btn.setStyleSheet(self._get_button_style())
        self.import_csv_btn.setMinimumWidth(100)
        csv_row_layout.addWidget(self.import_csv_btn)

        csv_row_layout.addStretch()

        tag_buttons_layout = QVBoxLayout()
        tag_buttons_layout.addLayout(first_row_layout)
        tag_buttons_layout.addLayout(csv_row_layout)
        tag_buttons_layout.addStretch()

        tag_layout.addLayout(tag_buttons_layout)
        layout.addWidget(tag_group)

        self.monitoring_tag_table.selectionModel().selectionChanged.connect(self._update_tag_buttons_state)
        self.add_tag_btn.clicked.connect(self._on_add_tag_clicked)
        self.remove_tag_btn.clicked.connect(self._remove_monitoring_tag)
        self.remove_all_tags_btn.clicked.connect(self._remove_all_monitoring_tags)
        
        # Connect CSV management buttons
        self.export_csv_btn.clicked.connect(self._export_tags_csv)
        self.import_csv_btn.clicked.connect(self._import_tags_csv)

        self.tab_widget.addTab(monitor_widget, "Tags")

    def _setup_raw_data_tab(self):
        """Setup the Raw Data tab, showing the untouched Modbus traffic behind every read/write."""
        raw_data_widget = self.diagnostics_dialogs.build_raw_data_tab(self.advanced_diagnostics)
        self.tab_widget.addTab(raw_data_widget, "Raw Data")

    def _show_diagnostics_logs(self):
        """Show diagnostics dialog with system logs."""
        self.diagnostics_dialogs.show_diagnostics_logs()

    def _clear_diagnostics_logs(self):
        """Clear all diagnostics data."""
        self.diagnostics_dialogs.clear_all_diagnostics_logs()
        self._log("All diagnostics data cleared")

    def _setup_status_bar(self):
        """Setup status bar with additional information."""
        self.status_bar = self.statusBar()

        self.connection_status = QLabel("Not Connected")
        self.status_bar.addWidget(self.connection_status)

        # Always visible, on every tab: lights up for any Modbus frame sent or received.
        self.traffic_indicator = TrafficIndicator(self)
        self.status_bar.addPermanentWidget(self.traffic_indicator)

        version = QApplication.applicationVersion()
        self.status_bar.addPermanentWidget(QLabel(f"ModbusLens v{version}"))

    def _get_table_style(self):
        c = self._c
        return f"""
            QTableWidget {{
                background-color: {c["surface"]};
                color: {c["text"]};
                border: 1px solid {c["border"]};
            }}
            QHeaderView::section {{
                background-color: {c["header_bg"]};
                color: {c["text"]};
                border: 1px solid {c["border"]};
                padding: 5px;
            }}
            QTableWidget::item:selected {{
                background-color: {c["selection_bg"]};
                color: {c["selection_text"]};
            }}
            QTableWidget::item:selected:!active {{
                background-color: {c["selection_inactive_bg"]};
                color: {c["selection_inactive_text"]};
            }}
            QLineEdit[tagRowSelected="true"], QComboBox[tagRowSelected="true"],
            QSpinBox[tagRowSelected="true"], QCheckBox[tagRowSelected="true"] {{
                background-color: {c["selection_bg"]};
                color: {c["selection_text"]};
            }}
        """

    def _get_groupbox_style(self):
        c = self._c
        return f"""
            QGroupBox {{
                font-weight: bold;
                color: {c["heading"]};
                border: 1px solid {c["border"]};
                margin-top: 1ex;
                background-color: {c["surface_alt2"]};
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 10px 0 10px;
            }}
        """

    def _colors(self):
        """The current theme's color tokens -- other widget files reach this via
        self.parent_window._colors() the same way they already call _get_button_style()."""
        return self._c

    def _set_theme_mode(self, mode):
        previous_mode = theme.load_saved_mode()
        if mode == previous_mode:
            return

        if self._any_device_connected():
            # Don't force-close a live connection just to restart for a theme change --
            # queue it instead; _refresh_connection_controls() fires the actual restart
            # once every device is (manually) disconnected.
            if mode == self._theme_mode:
                # Picking the theme that's actually running right now cancels an
                # earlier pending switch instead of queuing a now-pointless restart.
                theme.save_mode(mode)
                self._pending_theme_mode = None
                self._log(f"Theme switch to {previous_mode} cancelled -- still on {mode}")
                return
            theme.save_mode(mode)
            self._pending_theme_mode = mode
            self._log(f"Theme switch to {mode} queued -- restarting once every device is disconnected")
            QMessageBox.information(
                self, "Restart Required",
                f"ModbusLens will switch to the {mode.title()} theme once every device is "
                "disconnected -- it needs to restart to apply this, and won't interrupt an "
                "active connection to do it.")
            return

        reply = QMessageBox.question(
            self, "Restart Required",
            f"Switch to the {mode.title()} theme?\n\nModbusLens needs to restart to apply this.",
            QMessageBox.Ok | QMessageBox.Cancel, QMessageBox.Ok,
        )
        if reply != QMessageBox.Ok:
            self._theme_actions[previous_mode].setChecked(True)
            return

        theme.save_mode(mode)
        self._restart_application()

    def _restart_application(self):
        """Relaunch the app (frozen exe or `python gui_main.py`) and quit this instance,
        closing every open connection window first so each one's normal cleanup
        (stop monitoring, disconnect, stop the Server tab's listener) still runs.

        Passes this process's own PID via --wait-for-pid so the new instance (see
        gui_main.py's _wait_for_previous_instance) holds off touching Qt until this one
        has actually exited -- a --onefile build extracts its Qt plugins to a temp folder
        on launch and deletes it on exit, and starting the new copy immediately raced that
        cleanup, intermittently producing "no Qt platform plugin" on relaunch."""
        cmd = [sys.executable]
        if not getattr(sys, "frozen", False):
            cmd.append(os.path.abspath(sys.argv[0]))
        cmd.extend(sys.argv[1:])
        cmd.append(f"--wait-for-pid={os.getpid()}")
        subprocess.Popen(cmd)

        for window in list(ModbusGUI._open_windows) + [self]:
            try:
                window.close()
            except Exception:
                pass
        QApplication.instance().quit()

    def _get_input_style(self):
        """Get consistent input widget style."""
        c = self._c
        up_arrow, down_arrow = theme.get_arrow_icon_paths(self._theme_mode)
        return f"""
            QSpinBox, QLineEdit {{
                background-color: {c["surface"]};
                color: {c["text"]};
                border: 1px solid {c["border"]};
                padding: 5px;
            }}
            QSpinBox {{
                padding-right: 2px;
            }}
            QSpinBox:focus, QLineEdit:focus {{
                border-color: {c["accent"]};
            }}
            QSpinBox::up-button, QSpinBox::down-button {{
                subcontrol-origin: border;
                width: 16px;
                border-left: 1px solid {c["border"]};
                background-color: {c["window_bg"]};
            }}
            QSpinBox::up-button {{
                subcontrol-position: top right;
                border-bottom: 1px solid {c["border"]};
            }}
            QSpinBox::down-button {{
                subcontrol-position: bottom right;
            }}
            QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
                background-color: {c["hover"]};
            }}
            QSpinBox::up-button:pressed, QSpinBox::down-button:pressed {{
                background-color: {c["pressed"]};
            }}
            QSpinBox::up-arrow {{
                image: url({up_arrow});
                width: 7px;
                height: 7px;
            }}
            QSpinBox::down-arrow {{
                image: url({down_arrow});
                width: 7px;
                height: 7px;
            }}
        """

    def _get_button_style(self, color=None, small=False):
        """Get professional button style (gray theme)."""
        c = self._c
        font_size = "11px" if small else "12px"
        padding = "4px 8px" if small else "8px 16px"

        return f"""
            QPushButton {{
                background-color: {c["surface_alt"]};
                color: {c["text_secondary"]};
                border: 1px solid {c["border"]};
                padding: {padding};
                font-weight: 500;
                font-size: {font_size};
                text-align: center;
            }}
            QPushButton:hover {{
                background-color: {c["hover_strong"]};
                border-color: {c["button_hover_border"]};
            }}
            QPushButton:pressed {{
                background-color: {c["button_pressed_bg"]};
                border-color: {c["button_pressed_border"]};
            }}
            QPushButton:disabled {{
                background-color: {c["surface_alt2"]};
                color: {c["text_disabled"]};
                border-color: {c["button_disabled_border"]};
            }}
            QPushButton:checked {{
                background-color: {c["selection_bg"]};
                color: {c["selection_text"]};
                border-color: {c["selection_bg"]};
            }}
            QPushButton:checked:hover {{
                background-color: {c["selection_bg"]};
                border-color: {c["selection_bg"]};
            }}
        """

    def _on_add_tag_clicked(self):
        """Add Tag button -- a thin wrapper around _add_monitoring_tag (which is also
        called internally by _move_tag_row/_rebuild_tag_table_grouped/session-import,
        none of which should trigger a nested regroup) so a brand-new tag always lands
        in its correct (Ungrouped) visual position while grouping is in use."""
        self._add_monitoring_tag()
        if self.tag_group_names:
            self._rebuild_tag_table_grouped()

    def _add_monitoring_tag(self, tag_name="", mode="Read", tag_type="Coil", address=1, count=1, value_format=None,
                             comment="", insert_row=None, read_value="", raw_hex="", write_value="", timestamp="",
                             engineering_value="", enabled=True, group="", device=None, expression=""):
        # An explicit insert_row is used when rebuilding a row that's being dragged to a new
        # position (see _move_tag_row) -- otherwise fall back to the normal Add Tag behavior.
        if insert_row is None:
            if getattr(self, "_tag_bulk_loading", False):
                insert_row = self._tag_model.rowCount()
            selected_rows = None if insert_row is not None else self._get_selected_tag_rows()
            if selected_rows:
                # Insert below the last selected row
                insert_row = max(selected_rows) + 1
            elif insert_row is None:
                # Append to end if no row selected
                insert_row = self._tag_model.rowCount()

        self._tag_model.insert_row(insert_row, None)
        self.monitoring_manager.handle_row_inserted(insert_row)

        if value_format is None:
            value_format = "Bool" if tag_type in ("Coil", "Discrete Input") else "U16"
        if not device:
            # A new tag added while a device's tab is open belongs to that device.
            device = self._default_tag_device()

        # The store position matching the display row: number of tag rows above it.
        pos = sum(1 for r in range(insert_row) if self._tag_model.kind(r) == "tag")
        record = TagRecord(tag_name=tag_name, group=group, mode=mode, tag_type=tag_type,
                           address=address, count=count, value_format=value_format,
                           read_value=read_value, raw_hex=raw_hex, write_value=write_value,
                           comment=comment, timestamp=timestamp,
                           engineering_value=engineering_value, enabled=enabled,
                           device=device, expression=expression)
        self.tag_store.add(record, insert_row=pos)
        self.monitoring_manager.tag_groups[insert_row] = group

        # A fresh non-Calc row can't change the Expression column's visibility (that
        # depends only on whether ANY Calc row exists) -- only a Calc row needs the mode
        # UI (pinning + unhide). The Calc->Read transition goes through
        # _tag_mode_selected, which still runs the full rescan.
        if self._row_mode(insert_row) == "Calc":
            self._apply_tag_mode_ui(insert_row)
        self._coerce_monitoring_tag_count(insert_row)
        self._ensure_unique_monitoring_tag_address(insert_row)

        # A row for another device than the open device tab (an Add Device from Profile
        # while a different tab is open) or in a collapsed group starts hidden -- callers
        # that don't regroup afterward would otherwise show it in the wrong tab.
        filter_device = self._tag_device_filter
        hidden = (filter_device is not None and self._row_device(insert_row) != filter_device) \
            or (group or "") in self.collapsed_groups
        self.monitoring_tag_table.setRowHidden(insert_row, hidden)

        # Auto-select the newly inserted row -- unless it's hidden: a selected row the user
        # can't see would be what Remove Tag/Write Selected act on next. During a bulk
        # load (import / grouped rebuild) the per-row selection and header refreshes are
        # O(N) each; _tag_bulk_finish() replays only their end state once, after the loop.
        if getattr(self, "_tag_bulk_loading", False):
            self._tag_bulk_last_visible = insert_row if not hidden else None
        elif hidden:
            self.monitoring_tag_table.clearSelection()
        else:
            self.monitoring_tag_table.selectRow(insert_row)
            self.monitoring_tag_table.setCurrentCell(insert_row, 0)
            # A row insertion shifts every later row's arrow-N vertical-header label --
            # refresh here, the one place every single-row insertion funnels through.
            self._refresh_bit_row_header_labels()

    def _note_tag_name_changed(self, old_name, new_name):
        """Incremental Tag Name column width after one name edit: growing is O(1);
        shrinking only needs the exact recompute when the edited name might have been
        the unique widest one (its width equaled the current column). Same final width
        as _update_tag_name_column_width, without the per-keystroke O(N) measure."""
        min_width, padding = 90, 24
        metrics = self.monitoring_tag_table.fontMetrics()
        table = self.monitoring_tag_table
        current = table.columnWidth(0)
        new_w = metrics.horizontalAdvance(new_name or "") + padding
        if new_w > current:
            table.setColumnWidth(0, new_w)
        elif current > min_width and \
                metrics.horizontalAdvance(old_name or "") + padding >= current:
            self._update_tag_name_column_width()

    def _update_tag_name_column_width(self):
        """Tag Name (column 0) auto-sizes to whichever current tag name is widest, so a
        long name is never truncated and a table of short names doesn't waste horizontal
        space. The model renders text directly (no QLineEdit sizeHint floor), so measuring
        each tag's name via font metrics against the store is what actually does it."""
        min_width, padding = 90, 24
        metrics = self.monitoring_tag_table.fontMetrics()
        widest = min_width
        for pos in range(len(self.tag_store)):
            widest = max(widest, metrics.horizontalAdvance(self.tag_store.record_at(pos).tag_name or "") + padding)
        self.monitoring_tag_table.setColumnWidth(0, widest)

    def _tag_table_rows(self):
        """Table row indices of actual tag rows, in order -- excludes group header rows
        and inline bit-child rows. Store position i == the i-th entry of this list."""
        mgr = self.monitoring_manager
        return [r for r in range(self.monitoring_tag_table.rowCount())
                if r not in mgr.group_header_rows and r not in mgr.tag_bit_rows]

    def _store_pos_map(self):
        """{table row: store position} for every tag row, in one pass."""
        return {row: pos for pos, row in enumerate(self._tag_table_rows())}

    def _rebuild_store_from_widgets(self):
        """Safety net: rebuild the whole store from the live widgets, preserving tag
        order. Only needed if a structural change bypassed the incremental updates."""
        rows = self._tag_table_rows()
        pos_map = {row: pos for pos, row in enumerate(rows)}
        records = [TagRecord(**self._capture_tag_row(row, pos_map=pos_map)) for row in rows]
        self.tag_store.restore(records)

    def _monitoring_tags_from_store(self):
        """The poll/write tag dicts, built from the store instead of by walking cell
        widgets (monitoring_manager.get_monitoring_tags delegates here). Output shape is
        identical to the old widget-walk version, including 'row' being the TABLE row."""
        rows = self._tag_table_rows()
        pos_map = {row: pos for pos, row in enumerate(rows)}
        for row in rows:
            self._capture_tag_row(row, pos_map=pos_map)
        tags = []
        for pos, rec in enumerate(self.tag_store):
            name = (rec.tag_name or "").strip()
            if not name:
                continue
            # Skip default placeholder names like Tag_1, Tag_2, etc.
            if name.startswith("Tag_") and name.split("_")[-1].isdigit():
                continue
            device = rec.device or ""
            tags.append({
                "row": rows[pos],
                "name": name,
                "mode": rec.mode,
                "type": rec.tag_type,
                "address": rec.address,
                "count": rec.count,
                "format": rec.value_format or "U16",
                "comment": rec.comment,
                "enabled": rec.enabled,
                "group": rec.group,
                "device": device,
                "expression": rec.expression if rec.mode == "Calc" else "",
                "unit": self._tag_device_unit(device),
                "link": self._device_link_key(device),
                "client": self._device_client(device),
            })
        return tags

    # --- TagTableModel edit hooks ------------------------------------------------
    # The model's setData()/check toggles call these row-based hooks; they replace the
    # old per-widget signal handlers (which located their row by walking cellWidget()).

    def _tag_device_entries(self):
        """(label, data) pairs for the Device column's combo editor -- the same items
        _fill_device_combo used to build."""
        entries = [(f"{d['name']} (Unit {d['unit']})", d["name"]) for d in self.tag_devices]
        entries.append((ADD_DEVICE_SENTINEL, ADD_DEVICE_SENTINEL))
        return entries

    def _tag_count_editor_bounds(self, row):
        """(minimum, maximum, single step) for a row's Count editor: multi-word formats
        step by their word width and cap at 124 (a multiple of both 2 and 4)."""
        rec = self._tag_model.record(row)
        value_format = (rec.value_format or "U16").strip().upper()
        width = format_word_width(value_format) if rec.tag_type in ("Holding Register", "Input Register") else 1
        if width > 1:
            return (1, 124, width)
        return (1, 125, 1)

    def _tag_enabled_toggled(self, row, checked):
        """No further action: polling reads rec.enabled from the store directly."""
        return

    def _tag_device_selected(self, row, value):
        """A Device was picked in a tag's Device editor (or the Add Device sentinel)."""
        if self._updating_tag_table:
            return
        if value == ADD_DEVICE_SENTINEL:
            device = self._add_tag_device_interactive()
            chosen = device["name"] if device else self.active_device
            self.tag_store.update(self._tag_model.pos_of_row(row), device=chosen or None)
            self._tag_model.refresh_cell(row, TAG_DEVICE_COLUMN)
        self._ensure_unique_monitoring_tag_address(row)
        self._apply_tag_row_visibility()

    def _capture_tag_row(self, row, pos_map=None):
        """Snapshot every column of a Tags row so it can be torn down and rebuilt at a new
        row index -- used for drag-and-drop reordering and the grouped rebuild. The store
        IS the data now, so this is a plain record copy; `pos_map` is kept for the bulk
        callers' signatures (the old read-through widget sync is gone -- edits land in the
        store directly via the model's setData)."""
        rec = self._tag_model.record(row)
        return {
            "tag_name": rec.tag_name, "group": rec.group, "mode": rec.mode,
            "tag_type": rec.tag_type, "address": rec.address, "count": rec.count,
            "value_format": rec.value_format, "read_value": rec.read_value,
            "raw_hex": rec.raw_hex, "write_value": rec.write_value, "comment": rec.comment,
            "timestamp": rec.timestamp, "engineering_value": rec.engineering_value,
            "enabled": rec.enabled, "device": rec.device, "expression": rec.expression,
        }

    def _move_tag_row(self, source_row, target_row):
        """Move a Tags row to a new position by rebuilding it there, preserving its live
        values and alarm configuration. Called from TagTableView's row-header drag handler.

        source_row/target_row use the same semantics as QHeaderView.sectionMoved's
        oldVisualIndex/newVisualIndex: target_row is where the row ends up in the *final*
        list, i.e. plain list.pop(source_row); list.insert(target_row, item) semantics.
        """
        if self.tag_group_names:
            # Row order is derived entirely from Group membership while grouping is in
            # use (see _rebuild_tag_table_grouped) -- a manual drag would just get
            # visually undone by the next regroup, so it's disabled outright instead of
            # silently not sticking. Move a tag between groups via its Group dropdown.
            self._log("Drag-reorder is disabled while Tag Groups are in use.")
            return

        if self.monitoring_manager.expanded_bit_tags:
            # Simplest safe behavior, same precedent as the Tag Groups case above: rather
            # than teach drag-reorder about moving a parent and its bit-child rows together
            # (or blocking a drop landing between them), just refuse it outright while
            # anything is expanded. Collapse first, then reorder.
            self._log("Drag-reorder is disabled while bit rows are expanded -- collapse them first.")
            return

        row_count = self._tag_model.rowCount()
        if source_row == target_row or not (0 <= source_row < row_count) or not (0 <= target_row < row_count):
            return

        self._close_all_bit_view_dialogs()
        pos_map = self._store_pos_map()
        data = self._capture_tag_row(source_row, pos_map=pos_map)
        alarm = self.monitoring_manager.tag_alarms.get(source_row)
        scaling = self.monitoring_manager.tag_scaling.get(source_row)
        bit_names = self.monitoring_manager.tag_bits.get(source_row)

        self._tag_model.remove_row(source_row)
        self.monitoring_manager.handle_row_removed(source_row)
        pos_src = pos_map.get(source_row)
        if pos_src is not None:
            self.tag_store.remove_rows([pos_src])
        # Every row's display state is re-derived below, so any tracked highlight-by-index
        # from before the move is meaningless now -- drop it (see _remove_monitoring_tag).
        self._highlighted_tag_rows.clear()

        self._add_monitoring_tag(insert_row=target_row, **data)

        if alarm:
            self.monitoring_manager.tag_alarms[target_row] = alarm

        if scaling:
            self.monitoring_manager.tag_scaling[target_row] = scaling
            self._tag_model.refresh_row(target_row)

        if bit_names:
            self.monitoring_manager.tag_bits[target_row] = bit_names

        self._log(f"Moved tag '{data['tag_name']}' to row {target_row + 1}")

    def _rebuild_tag_table_grouped(self):
        """The single choke point that lays the Tags table out in grouped, collapsible
        order: Ungrouped's tags first, then each named group in tag_group_names (creation)
        order, each behind its own header row. A no-op while tag_group_names is empty --
        the feature stays fully inert and the table looks exactly like it always did until
        the user actually creates a group.

        Mirrors the existing full-wipe-and-rebuild _apply_imported_tag_rows already uses
        for bulk changes, generalized to preserve alarm/scaling config across the rebuild
        exactly the way _move_tag_row already does for a single row. Called after any
        tag/group mutation while grouping is in use (Add/Remove Tag, group reassignment,
        CSV/Session/Profile import) -- NOT after collapse/expand, which is a cheap
        setRowHidden pass instead (see _toggle_tag_group_collapsed)."""
        if not self.tag_group_names:
            return

        self._close_all_bit_view_dialogs()
        table = self.monitoring_tag_table
        header_rows = set(self.monitoring_manager.group_header_rows)

        # Snapshot every current tag row (skip existing header rows and inline bit-child
        # rows -- the latter are re-derived from tag_bits after their parent lands at its
        # new row index, never captured/moved as rows of their own) plus its alarm/
        # scaling/bit-name config, in existing relative order -- preserves any prior
        # within-group ordering across the rebuild.
        bit_rows = set(self.monitoring_manager.tag_bit_rows)
        captured = []
        for row in range(table.rowCount()):
            if row in header_rows or row in bit_rows:
                continue
            data = self._capture_tag_row(row)
            alarm = self.monitoring_manager.tag_alarms.get(row)
            scaling = self.monitoring_manager.tag_scaling.get(row)
            bit_names = self.monitoring_manager.tag_bits.get(row)
            was_expanded = row in self.monitoring_manager.expanded_bit_tags
            captured.append((data, alarm, scaling, bit_names, was_expanded))

        # Cluster: Ungrouped ("") first, then each named group. A named group with 0
        # tags right now just gets no header -- it still exists in every Group combo's
        # dropdown via tag_group_names.
        clusters = [("", [c for c in captured if not c[0]["group"]])]
        for name in self.tag_group_names:
            clusters.append((name, [c for c in captured if c[0]["group"] == name]))

        table.clearSpans()
        self._tag_model.reset_layout()
        self.monitoring_manager.tag_alarms.clear()
        self.monitoring_manager.tag_scaling.clear()
        self.monitoring_manager.tag_groups.clear()
        self.monitoring_manager.group_header_rows.clear()
        self.monitoring_manager.tag_bits.clear()
        self.monitoring_manager.tag_bit_rows.clear()
        self.monitoring_manager.expanded_bit_tags.clear()
        self._bit_child_last_raw.clear()
        self._highlighted_tag_rows.clear()
        # The per-tag re-adds below go through _add_monitoring_tag, which repopulates
        # the store in the new clustered order -- so it starts empty here.
        self.tag_store.clear()

        was_bulk = self._tag_bulk_loading
        self._tag_bulk_loading = True
        try:
            self._rebuild_tag_table_grouped_rows(clusters)
        finally:
            self._tag_bulk_loading = was_bulk
        self._tag_bulk_finish()

        self._apply_tag_row_visibility()

        # A drag would just get visually undone by the next regroup -- see _move_tag_row.
        self._apply_tag_row_drag_movable()

    def _rebuild_tag_table_grouped_rows(self, clusters):
        """The re-add half of _rebuild_tag_table_grouped (runs with _tag_bulk_loading set)."""
        for group_key, entries in clusters:
            if not entries:
                continue
            header_row = self._tag_model.rowCount()
            self._tag_model.insert_row(header_row, ("header", group_key))
            self.monitoring_tag_table.setSpan(header_row, 0, 1, self._tag_model.columnCount())
            self.monitoring_manager.group_header_rows[header_row] = group_key

            for data, alarm, scaling, bit_names, was_expanded in entries:
                insert_row = self._tag_model.rowCount()
                self._add_monitoring_tag(insert_row=insert_row, **data)
                if alarm:
                    self.monitoring_manager.tag_alarms[insert_row] = alarm
                if bit_names:
                    self.monitoring_manager.tag_bits[insert_row] = bit_names
                if scaling:
                    self.monitoring_manager.tag_scaling[insert_row] = scaling
                    self._tag_model.refresh_row(insert_row)
                if was_expanded:
                    self._insert_bit_child_rows(insert_row)

    def _set_group_rows_hidden(self, group_key, hidden):
        """Kept for callers that collapse/expand one group: visibility now has two
        inputs (collapsed groups AND the device tab), so it's always recomputed whole."""
        self._apply_tag_row_visibility()

    def _apply_tag_row_visibility(self):
        """The single place Tags rows get hidden/shown. A tag row is hidden when its group
        is collapsed or it belongs to another device than the open device tab; an inline
        bit row follows its parent tag; a group header is shown only while at least one
        of its tags belongs to the open device (collapsed or not -- the header is how a
        collapsed group gets expanded again)."""
        table = self.monitoring_tag_table
        manager = self.monitoring_manager
        device_filter = self._tag_device_filter
        header_rows = manager.group_header_rows
        bit_rows = manager.tag_bit_rows

        def device_matches(row):
            return device_filter is None or self._row_device(row) == device_filter

        hidden = {}
        groups_with_matches = set()
        for row in range(table.rowCount()):
            if row in header_rows or row in bit_rows:
                continue
            group = manager.tag_groups.get(row, "")
            matches = device_matches(row)
            if matches:
                groups_with_matches.add(group)
            hidden[row] = (not matches) or group in self.collapsed_groups
        for row in range(table.rowCount()):
            if row in header_rows:
                table.setRowHidden(row, header_rows[row] not in groups_with_matches)
            elif row in bit_rows:
                table.setRowHidden(row, hidden.get(bit_rows[row]["parent_row"], False))
            else:
                table.setRowHidden(row, hidden[row])

    def _toggle_tag_group_collapsed(self, group_key):
        """A group header was clicked -- flip its collapsed state. Cheap: just a
        setRowHidden pass over that one group's rows plus its own header-row refresh,
        no full rebuild needed since no row indices change."""
        collapsed = group_key not in self.collapsed_groups
        if collapsed:
            self.collapsed_groups.add(group_key)
        else:
            self.collapsed_groups.discard(group_key)

        self._set_group_rows_hidden(group_key, collapsed)

        for row, header_group in self.monitoring_manager.group_header_rows.items():
            if header_group == group_key:
                self._tag_model.refresh_row(row)
                break

    def _on_tag_address_mode_changed(self, checked):
        """Toggle Tags between user-facing 1-based and protocol 0-based address input."""
        self.tag_address_one_based = not bool(checked)
        minimum = 1 if self.tag_address_one_based else 0
        maximum = 65536 if self.tag_address_one_based else 65535

        try:
            self._updating_tag_table = True
            for row in self._tag_model.tag_rows():
                rec = self._tag_model.record(row)
                if rec.address < minimum:
                    self.tag_store.update(self._tag_model.pos_of_row(row), address=minimum)
                    self._tag_model.refresh_cell(row, 4)
        finally:
            self._updating_tag_table = False

        self._update_tag_address_header()
        self._log(f"Tag address mode: {'1-based' if self.tag_address_one_based else '0-based'}")

    def _update_tag_address_header(self):
        """Label the Address column with the active addressing mode, so it's visible right
        where a user is typing an address instead of only on the far-off toolbar checkbox."""
        self._tag_model.headerDataChanged.emit(Qt.Orientation.Horizontal, 4, 4)

    def _tag_user_address_to_offset(self, tag):
        """Convert a tag's user-facing address to the 0-based Modbus protocol offset."""
        user_address = int(tag["address"])
        offset = user_address - 1 if self.tag_address_one_based else user_address
        if offset < 0:
            raise ValueError(f"address {user_address} converts to negative protocol offset {offset}")
        if offset > 65535:
            raise ValueError(f"address {user_address} converts to protocol offset {offset} above 65535")
        return offset


    def _tag_format_selected(self, row, value):
        """A Format was committed: re-coerce the count for the new word width, and collapse
        an expanded row whose bits no longer make sense rather than showing stale bit rows
        for a format that isn't Bool anymore."""
        if self._updating_tag_table:
            return
        self._coerce_monitoring_tag_count(row)
        if row in self.monitoring_manager.expanded_bit_tags and not self._tag_row_qualifies_for_bit_expansion(row):
            self._remove_bit_child_rows(row)
        self._refresh_bit_row_header_labels()

    def _tag_count_committed(self, row, value):
        if self._updating_tag_table:
            return
        self._coerce_monitoring_tag_count(row)

    def _tag_name_edited(self, row, name):
        """A Tag Name was committed. Returns False (and reverts) when the name is invalid;
        the strict identifier grammar only matters for a tag a Script actually references
        by bare name -- see _tag_name_used_in_script."""
        if self._tag_name_used_in_script(name):
            error = validate_tag_name(name)
            if error:
                QMessageBox.warning(self, "Invalid Tag Name", error)
                try:
                    self._updating_tag_table = True
                    self.tag_store.update(self._tag_model.pos_of_row(row), tag_name="")
                    self._tag_model.refresh_cell(row, 0)
                    self._update_tag_name_column_width()
                finally:
                    self._updating_tag_table = False
                return False
        rec = self._tag_model.record(row)
        old_key = (rec.device or "", rec.tag_name)
        new_key = (rec.device or "", name)
        if old_key != new_key:
            self.monitoring_manager.tag_numbers.pop(old_key, None)
            self.monitoring_manager.tag_raw_numbers.pop(old_key, None)
        return True

    def _tag_name_used_in_script(self, name):
        """validate_tag_name's strict [A-Za-z_][A-Za-z0-9_]* rule exists because tag names
        are bare tokens in the WRITE/READ/LET script grammar -- the script parser
        (_parse_write_args/_parse_read_args in script_widget.py) already enforces that same
        grammar itself, independently, at parse time, whenever a script line actually
        references a tag by name. So this only needs to gate the UI-level warning, not
        correctness: a tag never mentioned in the current Script text is free to use any
        name (spaces, punctuation, etc.), since nothing ever tokenizes it as an identifier.
        A whole-word text search is a deliberately simple heuristic (vs. re-parsing the
        script) -- good enough to catch the common case without a fragile dependency on the
        rest of the script's text being currently valid."""
        name = name.strip()
        if not name or not hasattr(self, "script_widget"):
            return False
        return re.search(r"\b" + re.escape(name) + r"\b", self.script_widget.editor.toPlainText()) is not None

    def _tag_address_committed(self, row, value):
        """An Address was committed (on editor confirm, not per keystroke) -- run the
        duplicate-address check once the user commits a value."""
        self._ensure_unique_monitoring_tag_address(row)

    def _tag_type_selected(self, row, value):
        """A Type was committed: re-coerce count, re-check the address, and collapse an
        expanded row whose bits no longer make sense."""
        if self._updating_tag_table:
            return
        self._coerce_monitoring_tag_count(row)
        self._ensure_unique_monitoring_tag_address(row)
        if row in self.monitoring_manager.expanded_bit_tags and not self._tag_row_qualifies_for_bit_expansion(row):
            self._remove_bit_child_rows(row)
        self._refresh_bit_row_header_labels()

    def _tag_group_selected(self, row, value):
        """A Group was picked in a tag's Group editor."""
        if value == ADD_GROUP_SENTINEL:
            self._add_new_tag_group(row)
            return
        self.monitoring_manager.tag_groups[row] = value or ""
        self.tag_store.update(self._tag_model.pos_of_row(row), group=value or "")
        self._tag_model.refresh_cell(row, 1)
        if self.tag_group_names:
            self._rebuild_tag_table_grouped()

    def _add_new_tag_group(self, row):
        """"+ Add Group..." was picked in a tag's Group editor -- ask for a name, register
        it everywhere, and assign it to the tag that triggered this. On Cancel or an
        invalid/reserved name the model just re-renders the cell from the store, which
        still holds the tag's previous group."""
        name, ok = QInputDialog.getText(self, "Add Group", "Group name:")
        name = (name or "").strip()
        if not ok or not name:
            self._tag_model.refresh_cell(row, 1)
            return
        if name in (ADD_GROUP_SENTINEL, UNGROUPED_LABEL):
            QMessageBox.warning(self, "Invalid Group Name", f'"{name}" is a reserved name -- pick another.')
            self._tag_model.refresh_cell(row, 1)
            return

        if name not in self.tag_group_names:
            self.tag_group_names.append(name)
        self.monitoring_manager.tag_groups[row] = name
        self.tag_store.update(self._tag_model.pos_of_row(row), group=name)
        self._rebuild_tag_table_grouped()



    def _coerce_monitoring_tag_count(self, row):
        """Keep `count` valid for the tag's type/format: register formats wider than one
        word force a multiple of the word width (max 124, a multiple of both 2 and 4);
        everything else stays 1..125."""
        rec = self._tag_model.record(row)
        value_format = (rec.value_format or "U16").strip().upper()
        width = format_word_width(value_format) if rec.tag_type in ("Holding Register", "Input Register") else 1
        pos = self._tag_model.pos_of_row(row)
        try:
            self._updating_tag_table = True
            if width > 1:
                if rec.count < width:
                    self.tag_store.update(pos, count=width)
                elif rec.count % width != 0:
                    self.tag_store.update(pos, count=rec.count + (width - rec.count % width))
            elif rec.count > 125:
                self.tag_store.update(pos, count=125)
        finally:
            self._updating_tag_table = False

    def _row_mode(self, row):
        if self._tag_model.is_header_row(row) or self._tag_model.is_bit_row(row):
            return ""
        return self._tag_model.record(row).mode

    def _row_expression(self, row):
        if self._tag_model.is_header_row(row) or self._tag_model.is_bit_row(row):
            return ""
        return (self._tag_model.record(row).expression or "").strip()

    def _apply_tag_mode_ui(self, row):
        """Calc rows: Type/Address/Count/Format/Write Value/Scale don't apply (nothing is
        read from the wire) and the Expression cell does; other rows the other way round.
        The model's flags()/roles derive the greyed-out look from the record's mode; here
        we only pin a Calc row's numeric shape (a fixed register/F32/count-2 form so
        alarms/Trend treat the value as a number)."""
        if self._row_mode(row) == "Calc":
            pos = self._tag_model.pos_of_row(row)
            try:
                self._updating_tag_table = True
                self.tag_store.update(pos, tag_type="Holding Register", value_format="F32", count=2)
            finally:
                self._updating_tag_table = False
            self._tag_model.refresh_row(row)
            self.monitoring_tag_table.setColumnHidden(TAG_EXPRESSION_COLUMN, False)
        else:
            self._refresh_expression_column()

    def _refresh_expression_column(self):
        table = self.monitoring_tag_table
        any_calc = any(self._row_mode(r) == "Calc" for r in range(table.rowCount()))
        table.setColumnHidden(TAG_EXPRESSION_COLUMN, not any_calc)

    def _tag_mode_selected(self, row, value):
        if self._updating_tag_table:
            return
        self._apply_tag_mode_ui(row)

    def _tag_expression_edited(self, row, value):
        """An Expression was committed on a Calc row: compile-check it and surface the
        result as the cell's tooltip (plus a red border on error)."""
        if self._row_mode(row) != "Calc":
            return
        from monitoring.calc_tags import CalcError, compile_expression
        try:
            compile_expression(value)
            self._tag_model.set_expression_tooltip(
                row, "Calculated tag expression -- evaluated after every Tags poll cycle.")
        except CalcError as e:
            self._tag_model.set_expression_tooltip(row, f"Expression error: {e}", is_error=True)
            self._log(f"Calculated tag expression error: {e}")

    def _ensure_unique_monitoring_tag_address(self, row):
        if self._row_mode(row) == "Calc":
            return  # a calculated tag has no address on the wire
        rec = self._tag_model.record(row)
        tag_type = rec.tag_type
        address = int(rec.address)
        bit_field = parse_value_format(rec.value_format or "U16")[3]

        # Per device: two meters on one line legitimately share the same register map.
        device = self._row_device(row)
        used = set()
        my_pos = self._tag_model.pos_of_row(row)
        active = self.active_device if getattr(self, "active_device", None) else ""
        for pos, other in enumerate(self.tag_store):
            if pos == my_pos or other.tag_type != tag_type or other.mode == "Calc":
                continue
            if (other.device or active) != device:
                continue
            other_bit_field = parse_value_format(other.value_format or "U16")[3]
            if bit_field is not None or other_bit_field is not None:
                continue
            used.add(int(other.address))

        if address not in used:
            return

        # Duplicate start address: advance to next free address in this memory space.
        next_addr = address
        while next_addr in used and next_addr < 65535:
            next_addr += 1

        if next_addr in used:
            QMessageBox.critical(self, "Duplicate Address", f"No free address available for {tag_type}.")
            return

        try:
            self._updating_tag_table = True
            self.tag_store.update(self._tag_model.pos_of_row(row), address=next_addr)
        finally:
            self._updating_tag_table = False
        self._tag_model.refresh_cell(row, 4)

        self._log(f"Duplicate {tag_type} address {address} detected; moved to next free address {next_addr}.")

    def _close_all_bit_view_dialogs(self):
        """Close every open Bit View dialog -- called before anything that changes which
        tag a row index refers to (reorder, regroup, remove), since a dialog's row key
        would otherwise silently point at the wrong tag afterward."""
        for dialog in list(self._bit_view_dialogs.values()):
            dialog.close()
        self._bit_view_dialogs.clear()

    def _remove_monitoring_tag(self):
        self._remove_tag_rows(self._get_selected_tag_rows())

    def _remove_tag_rows(self, rows):
        """Remove these tag rows (visible or not -- Remove Device deletes a device's tags
        while another device's tab is open) plus their inline bit rows."""
        self._close_all_bit_view_dialogs()
        selected_rows = set(rows)
        # Pull in any selected row's inline bit-child rows too, so they're deleted alongside
        # their parent in the same descending-order pass below instead of being orphaned --
        # computed up front, before anything is actually removed, so later index shifts from
        # this same loop can't invalidate an already-selected row.
        for row in list(selected_rows):
            selected_rows.update(
                r for r, info in self.monitoring_manager.tag_bit_rows.items() if info["parent_row"] == row
            )
        pos_map = self._store_pos_map()
        store_positions = [pos_map[r] for r in selected_rows if r in pos_map]
        store_position_set = set(store_positions)
        removed_keys = {(rec.device or "", rec.tag_name) for pos, rec in enumerate(self.tag_store)
                        if pos in store_position_set}
        selected_rows = sorted(selected_rows, reverse=True)
        for row in selected_rows:
            self._tag_model.remove_row(row)
            self.monitoring_manager.handle_row_removed(row)
        self.tag_store.remove_rows(store_positions)
        for key in removed_keys:
            self.monitoring_manager.tag_numbers.pop(key, None)
            self.monitoring_manager.tag_raw_numbers.pop(key, None)
        # Removed rows' display state is gone with them; nothing left to un-highlight, but
        # the tracked set still holds now-meaningless indices -- drop them so a future
        # diff doesn't skip highlighting a row that reused a stale index.
        self._highlighted_tag_rows.clear()
        self._bit_child_last_raw = {
            row: raw for row, raw in self._bit_child_last_raw.items()
            if row in self.monitoring_manager.expanded_bit_tags
        }
        self._update_tag_buttons_state()
        if self.tag_group_names:
            self._rebuild_tag_table_grouped()
        self._update_tag_name_column_width()

    def _show_tag_context_menu(self, pos):
        table = self.monitoring_tag_table
        row = table.rowAt(pos.y())
        if row < 0 or row in self.monitoring_manager.group_header_rows or row in self.monitoring_manager.tag_bit_rows:
            return
        selected_rows = sorted(self._get_selected_tag_rows())
        if row not in selected_rows:
            # Right-clicking a row that isn't already selected should act on that row,
            # not whatever was selected before -- same convention as the Raw Data table.
            table.selectRow(row)
            selected_rows = [row]

        is_register = self._tag_model.record(row).tag_type in ("Holding Register", "Input Register")
        can_expand_bits = self._tag_row_qualifies_for_bit_expansion(row)

        menu = QMenu(self)
        alarm_action = menu.addAction("Configure Alarm...")
        bit_view_action = menu.addAction("Bit View...")
        bit_view_action.setEnabled(bool(is_register))
        bit_view_action.setToolTip(
            "Show and name the individual bits of this register (e.g. a VFD status/control word)"
        )
        show_bits_inline_action = menu.addAction("Show Bits Inline")
        show_bits_inline_action.setCheckable(True)
        show_bits_inline_action.setEnabled(can_expand_bits or row in self.monitoring_manager.expanded_bit_tags)
        show_bits_inline_action.setChecked(row in self.monitoring_manager.expanded_bit_tags)
        show_bits_inline_action.setToolTip(
            "Expand each bit of this Bool-format register as its own row directly below it"
        )
        menu.addSeparator()
        copy_action = menu.addAction("Copy Row(s)")
        action = menu.exec(table.viewport().mapToGlobal(pos))
        if action == alarm_action:
            self._configure_tag_alarm(row)
        elif action == bit_view_action:
            self._open_tag_bit_view(row)
        elif action == show_bits_inline_action:
            self._toggle_bit_rows_expanded(row)
        elif action == copy_action:
            self._copy_tag_rows(selected_rows)

    def _copy_tag_rows(self, rows):
        """Copy every column of the given Tags-table rows, tab-separated, one line per row --
        reads the store (the single copy of the tag data the model renders), so it reflects
        exactly what's on screen, including read-only Read Value/Raw Hex/Engineering Value."""
        if not rows:
            return
        lines = []
        for row in sorted(rows):
            if self._tag_model.is_header_row(row) or self._tag_model.is_bit_row(row):
                continue
            rec = self._tag_model.record(row)
            device = rec.device or (self.active_device or "")
            lines.append("\t".join([
                rec.tag_name or "",
                rec.group or UNGROUPED_LABEL,
                rec.mode or "",
                rec.tag_type or "",
                str(int(rec.address)),
                str(int(rec.count)),
                rec.value_format or default_format_for(rec.tag_type),
                rec.read_value or "",
                rec.raw_hex or "",
                rec.write_value or "",
                rec.comment or "",
                rec.timestamp or "",
                rec.engineering_value or "",
                "Yes" if row in self.monitoring_manager.tag_scaling else "No",
                "Yes" if rec.enabled else "No",
                f"{device} (Unit {self._tag_device_unit(device)})" if device else "",
                rec.expression or "",
            ]))
        if lines:
            QApplication.clipboard().setText("\n".join(lines))

    @staticmethod
    @staticmethod
    def _tag_cell_text(widget):
        """Legacy widget-text reader, kept only for callers outside the Tags table."""
        widget = getattr(widget, "checkbox", widget)
        if isinstance(widget, QComboBox):
            return widget.currentText()
        if isinstance(widget, QCheckBox):
            return "Yes" if widget.isChecked() else "No"
        if isinstance(widget, (QSpinBox, QDoubleSpinBox)):
            return str(widget.value())
        if isinstance(widget, QLineEdit):
            return widget.text()
        return ""

    def _show_tag_column_picker(self, pos):
        """Right-click on the Tags table's column header: a checklist of every column,
        toggling setColumnHidden -- lets a user hide columns they don't care about (e.g.
        Comment, Timestamp) without touching the underlying data, same spirit as the
        Enabled checkbox skipping a row without deleting it."""
        header = self.monitoring_tag_table.horizontalHeader()
        menu = QMenu(self)
        for col in range(self._tag_model.columnCount()):
            label = self._tag_model.headerData(col, Qt.Orientation.Horizontal) or f"Column {col}"
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(not self.monitoring_tag_table.isColumnHidden(col))
            action.toggled.connect(lambda checked, c=col: self.monitoring_tag_table.setColumnHidden(c, not checked))
        menu.exec(header.mapToGlobal(pos))

    def _configure_tag_alarm(self, row):
        tags_by_row = {tag["row"]: tag for tag in self._get_monitoring_tags()}
        tag = tags_by_row.get(row)
        if not tag:
            QMessageBox.warning(self, "No Tag", "This row doesn't have a configured tag yet.")
            return

        existing = self.monitoring_manager.tag_alarms.get(row)
        dialog = AlarmConfigDialog(tag, existing, self)
        if dialog.exec() == QDialog.Accepted:
            self.monitoring_manager.tag_alarms[row] = dialog.values()
            self._log(f"Alarm configured for {tag['name']}")

    def _open_tag_bit_view(self, row):
        """Open (or re-focus) the Bit View window for one Holding/Input Register tag --
        a live, per-bit breakdown of its raw value, each bit independently named and
        persisted with the tag (see BitViewDialog, tag_bits)."""
        tags_by_row = {tag["row"]: tag for tag in self._get_monitoring_tags()}
        tag = tags_by_row.get(row)
        if not tag:
            QMessageBox.warning(self, "No Tag", "This row doesn't have a configured tag yet.")
            return
        if tag["type"] not in ("Holding Register", "Input Register"):
            QMessageBox.warning(self, "Not a Register", "Bit View is only available for Holding/Input Register tags.")
            return

        existing_dialog = self._bit_view_dialogs.get(row)
        if existing_dialog:
            existing_dialog.raise_()
            existing_dialog.activateWindow()
            return

        bit_names = dict(self.monitoring_manager.tag_bits.get(row, {}))
        dialog = BitViewDialog(tag, bit_names, self.monitoring_manager, self)
        self._bit_view_dialogs[row] = dialog

        def on_names_changed(names, r=row):
            if names:
                self.monitoring_manager.tag_bits[r] = names
            else:
                self.monitoring_manager.tag_bits.pop(r, None)

        dialog.names_changed.connect(on_names_changed)
        dialog.finished.connect(lambda _res, r=row: self._bit_view_dialogs.pop(r, None))
        dialog.show()

    # -- Inline Bit View (per-bit rows expanded directly under a Bool-format register row) --
    # A second, inline way to see/name/write the same bits BitViewDialog shows in a popup --
    # both read from and write into the exact same MonitoringManager.tag_bits/tag_last_raw,
    # so naming or writing a bit in either place is immediately reflected in the other.

    _BIT_TRUE_TEXTS = {"1", "true", "on", "yes"}
    _BIT_FALSE_TEXTS = {"0", "false", "off", "no"}

    def _tag_row_qualifies_for_bit_expansion(self, row):
        """Whether `row` is a plain register tag row eligible for inline bit expansion --
        never true for a group header or an existing bit-child row."""
        if row in self.monitoring_manager.group_header_rows or row in self.monitoring_manager.tag_bit_rows:
            return False
        if self._tag_model.is_header_row(row) or self._tag_model.is_bit_row(row):
            return False
        rec = self._tag_model.record(row)
        return (
            rec.tag_type in ("Holding Register", "Input Register")
            and (rec.value_format or default_format_for(rec.tag_type)) == "Bool"
        )

    def _on_tag_row_header_clicked(self, row):
        """A row's header number was clicked (not dragged) -- toggle its inline bit rows if
        it's a qualifying Bool-format register row; otherwise a plain click does nothing,
        same as before this feature existed."""
        if row < 0 or row >= self.monitoring_tag_table.rowCount():
            return
        if not self._tag_row_qualifies_for_bit_expansion(row):
            return
        self._toggle_bit_rows_expanded(row)

    def _toggle_bit_rows_expanded(self, parent_row):
        if parent_row in self.monitoring_manager.expanded_bit_tags:
            self._remove_bit_child_rows(parent_row)
        else:
            self._insert_bit_child_rows(parent_row)

    def _insert_bit_child_rows(self, parent_row):
        """Insert 16 inline bit rows directly under `parent_row` (Bool format is always one
        16-bit register -- format_word_width ignores Count for Bool). Each child row only
        carries Tag Name/Read Value/Write Value/Timestamp cells; the model's flags() leave
        every other column inert and get_monitoring_tags() excludes tag_bit_rows, so these
        rows never join polling, CSV export, Session save, or Device Profile export, and
        they never get a tag_groups entry -- no separate exclusion logic needed anywhere."""
        rec = self._tag_model.record(parent_row)
        writable = rec.tag_type == "Holding Register"

        for bit in range(16):
            child_row = parent_row + 1 + bit
            self._tag_model.insert_row(child_row, ("bit", parent_row, bit))
            self.monitoring_manager.handle_row_inserted(child_row)
            self.monitoring_manager.tag_bit_rows[child_row] = {"parent_row": parent_row, "bit_index": bit}

        self.monitoring_manager.expanded_bit_tags.add(parent_row)
        self._refresh_bit_row_header_labels()
        self._apply_tag_row_drag_movable()
        self._refresh_bit_child_rows(only_parent_row=parent_row)

    def _remove_bit_child_rows(self, parent_row):
        """Collapse `parent_row` -- removes its bit-child rows (highest index first, so each
        removal's handle_row_removed reindex never has to touch a not-yet-removed sibling).
        Bit names in tag_bits[parent_row] are left untouched; only the materialized rows and
        expand-state disappear, so re-expanding later shows the same names again."""
        child_rows = sorted(
            (row for row, info in self.monitoring_manager.tag_bit_rows.items() if info["parent_row"] == parent_row),
            reverse=True,
        )
        for row in child_rows:
            self._tag_model.remove_row(row)
            self.monitoring_manager.handle_row_removed(row)
        self.monitoring_manager.expanded_bit_tags.discard(parent_row)
        self._bit_child_last_raw.pop(parent_row, None)
        self._refresh_bit_row_header_labels()
        self._apply_tag_row_drag_movable()


    def _bit_name_edited(self, row, name):
        """A bit-child row's name was committed. tag_bits[parent][str(bit)] was already
        updated by the model (it owns the display state); nothing further to do."""
        return

    def _refresh_bit_row_header_labels(self):
        """Vertical-header text for every row: a plain row number, except a \u25b6/\u25bc arrow
        prefix for a row currently eligible/showing inline bit rows, and a plain indent
        glyph (no number, not independently addressable) for a bit-child row -- mirrors
        the group headers' \u25b6/\u25bc convention. The model computes the labels; this
        re-emits the header change after any state feeding them moved."""
        self._tag_model.refresh_vertical_headers()

    def _refresh_bit_child_rows(self, only_parent_row=None):
        """Redraw every expanded row's bit-child Read Value cells from tag_last_raw --
        called on the shared 300ms timer for every expanded row, or immediately for one
        `only_parent_row` right after a manual bit write, same reasoning as
        BitViewDialog._refresh_values (skip a redraw if nothing's changed since last tick)."""
        parent_rows = [only_parent_row] if only_parent_row is not None else list(
            self.monitoring_manager.expanded_bit_tags
        )
        for parent_row in parent_rows:
            if parent_row not in self.monitoring_manager.expanded_bit_tags:
                continue
            raw_registers = self.monitoring_manager.tag_last_raw.get(parent_row)
            if raw_registers is None:
                continue
            if only_parent_row is None and raw_registers == self._bit_child_last_raw.get(parent_row):
                continue
            self._bit_child_last_raw[parent_row] = raw_registers

            rec = self._tag_model.record(parent_row)
            value_format = rec.value_format or "Bool"
            raw_uint, _ = raw_bit_pattern(raw_registers, value_format)
            timestamp = time.strftime("%H:%M:%S")

            for child_row, info in self.monitoring_manager.tag_bit_rows.items():
                if info["parent_row"] != parent_row:
                    continue
                bit = info["bit_index"]
                is_set = bool((raw_uint >> bit) & 1)
                self._tag_model.set_live_cell(child_row, 7, "True" if is_set else "False", bit_set=is_set)
                self._tag_model.set_live_cell(child_row, 11, timestamp)

    def _bit_write_enter(self, row, text):
        """Enter in a bit-child row's Write Value cell writes just that bit."""
        if self._updating_tag_table:
            return
        info = self._tag_model.bit_info(row)
        if info is None:
            return
        self._write_tag_bit(info["parent_row"], info["bit_index"], text)

    def _write_tag_bit(self, parent_row, bit_index, text):
        """Read-modify-write a single bit of `parent_row`'s register -- the "Single-bit
        write" roadmap item (notes.md external feature-idea list). Mirrors _write_tag_rows/
        _write_tag's confirm -> pause-monitoring -> validate -> reserve -> write -> verify ->
        resume-monitoring shape, applied to one bit instead of a whole register."""
        if not self._check_connection():
            return

        tags_by_row = {tag["row"]: tag for tag in self._get_monitoring_tags()}
        tag = tags_by_row.get(parent_row)
        if not tag:
            QMessageBox.warning(self, "No Tag", "This row doesn't have a configured tag yet.")
            return
        if tag["type"] == "Input Register":
            QMessageBox.warning(self, "Read-Only", "Input Registers are read-only; this bit can't be written.")
            return

        raw_text = (text or "").strip()
        text = raw_text.lower()
        if text in self._BIT_TRUE_TEXTS:
            desired = True
        elif text in self._BIT_FALSE_TEXTS:
            desired = False
        else:
            self._log(f"Invalid bit write value for {tag['name']} bit {bit_index}: {raw_text!r}")
            return

        bit_name = self.monitoring_manager.tag_bits.get(parent_row, {}).get(str(bit_index), "")
        display_name = f"{tag['name']} bit {bit_index}" + (f" ({bit_name})" if bit_name else "")

        if not self._confirm_write([{
            "name": display_name, "address": tag["address"], "type": tag["type"],
            "write_value": "1" if desired else "0",
        }]):
            self._log("Write cancelled by user")
            self.status_bar.showMessage("Write cancelled -- no value was sent to the device", 5000)
            return

        was_monitoring = self.monitoring_active
        if was_monitoring:
            self.monitoring_timer.stop()
            self._log("Safety interlock: Tags monitoring paused while write request is active")

        try:
            try:
                self._validate_tag_request(tag, "write")
                if not self._begin_modbus_operation(tag, "write"):
                    self._log(f"Safety interlock: skipped write for {display_name} because the range is busy")
                    return

                try:
                    current = self._read_tag_value(tag)
                    if not isinstance(current, list):
                        current = [current]
                    raw_uint, _ = raw_bit_pattern(current, tag["format"])

                    already_set = bool((raw_uint >> bit_index) & 1)
                    if already_set == desired:
                        self._log(f"Skipped write; {display_name} already matches")
                        return

                    new_raw = (raw_uint | (1 << bit_index)) if desired else (raw_uint & ~(1 << bit_index))
                    protocol_offset = self._tag_user_address_to_offset(tag)

                    start_time = time.perf_counter()
                    success = self._tag_client(tag).write_register(protocol_offset, new_raw & 0xFFFF, unit_id=tag.get("unit"))
                    elapsed_ms = (time.perf_counter() - start_time) * 1000
                    self._display_raw_data(
                        f"Tag[{display_name}] Write", [new_raw & 0xFFFF] if success else None, elapsed_ms,
                        function_code_for(tag["type"], is_write=True, count=1), device=tag.get("device"),
                    )
                    if not success:
                        self._log(f"Write failed: {display_name}")
                        return

                    verified = self._read_tag_value(tag)
                    if not isinstance(verified, list):
                        verified = [verified]
                    self.monitoring_manager.tag_last_raw[parent_row] = verified
                    self._refresh_bit_child_rows(only_parent_row=parent_row)
                    self._log(f"Write verified: {display_name} = {desired}")
                finally:
                    self._end_modbus_operation(tag, "write")
            except ValueError as e:
                self._log(f"Invalid write value for {display_name}: {e}")
            except Exception as e:
                self._log(f"Write error for {display_name}: {e}")
        finally:
            if was_monitoring and self.monitoring_active:
                self.monitoring_timer.start(self.monitoring_manager.effective_tick_ms())
                self._log("Safety interlock: Tags monitoring resumed after write request")

    def _tag_scale_toggled(self, row, checked):
        """The Scale checkbox was toggled: unchecked clears the scaling config (and the
        Engineering Value); checked opens ScalingConfigDialog and reverts the checkbox on
        cancel -- the model re-renders the check state from tag_scaling, so a plain
        refresh_cell is the revert."""
        if self._updating_tag_table:
            return
        if not checked:
            self.monitoring_manager.tag_scaling.pop(row, None)
            self._tag_model.set_live_cell(row, 12, "")
            return

        existing = self.monitoring_manager.tag_scaling.get(row)
        dialog = ScalingConfigDialog(existing, self)
        if dialog.exec() == QDialog.Accepted:
            self.monitoring_manager.tag_scaling[row] = dialog.values()
        self._tag_model.refresh_cell(row, 13)

    def _remove_all_monitoring_tags(self):
        """Remove all tags -- or, with a device tab open, all of that device's tags."""
        device = self._tag_device_filter
        if device is not None:
            manager = self.monitoring_manager
            rows = [r for r in range(self.monitoring_tag_table.rowCount())
                    if r not in manager.group_header_rows and r not in manager.tag_bit_rows
                    and self._row_device(r) == device]
            if not rows:
                return
            reply = QMessageBox.question(
                self, "Remove All Tags",
                f"Remove all {len(rows)} tag(s) of {device}? Other devices' tags are kept.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if reply == QMessageBox.Yes:
                self._remove_tag_rows(rows)
                self._log(f"All tags of {device} removed")
            return
        reply = QMessageBox.question(
            self,
            "Remove All Tags",
            "Are you sure you want to remove all tags (every device's)?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            self._close_all_bit_view_dialogs()
            self.monitoring_tag_table.clearSpans()
            self._tag_model.reset_layout()
            self.monitoring_manager.tag_alarms.clear()
            # Also clear tag_scaling/tag_groups/group_header_rows/tag_bits -- Remove All
            # wipes every row, so nothing should be left pointing at now-nonexistent ones.
            self.monitoring_manager.tag_scaling.clear()
            self.monitoring_manager.tag_groups.clear()
            self.monitoring_manager.group_header_rows.clear()
            self.monitoring_manager.tag_bits.clear()
            self.monitoring_manager.tag_numbers.clear()
            self.monitoring_manager.tag_raw_numbers.clear()
            # Also drop the bit-expansion tracking: tag_bit_rows/expanded_bit_tags
            # would keep pointing at now-nonexistent rows, which leaves drag-reorder
            # permanently disabled (_apply_tag_row_drag_movable) and makes a future
            # row landing on a stale tag_bit_rows key un-selectable
            # (_get_selected_tag_rows) -- same cleanup _rebuild_tag_table_grouped
            # and _apply_imported_tag_rows already do on their full wipes.
            self.monitoring_manager.tag_bit_rows.clear()
            self.monitoring_manager.expanded_bit_tags.clear()
            self._bit_child_last_raw.clear()
            self._highlighted_tag_rows.clear()
            self.tag_store.clear()
            self._update_tag_buttons_state()
            self._update_tag_name_column_width()
            self._log("All tags removed")

    def _update_tag_buttons_state(self):
        selected = bool(self._get_selected_tag_rows())
        has_tags = self.monitoring_tag_table.rowCount() > 0
        self.remove_tag_btn.setEnabled(selected)
        self.remove_all_tags_btn.setEnabled(has_tags)

    def _get_selected_tag_rows(self):
        """Rows Qt's own selection model actually considers selected -- deliberately
        NOT falling back to currentRow() when that set is empty. currentRow() stays
        put after clearSelection() (clicking empty space doesn't reset it), so that
        fallback used to leave a row silently counted as "selected" for Write
        Selected / Remove Tag well after the user had visually deselected it. Also
        excludes group header rows -- those aren't tags, and selecting one shouldn't let
        Remove Tag/Write Selected/Copy act on it. Also excludes inline bit-child rows, which
        aren't independent tags either."""
        table = self.monitoring_tag_table
        # Hidden rows too (another device's tab, a collapsed group): Select All, or a row
        # selected before switching device tabs, must never let Remove Tag/Write Selected
        # touch tags that aren't on screen.
        selected = {index.row() for index in table.selectedIndexes() if not table.isRowHidden(index.row())}
        return selected - set(self.monitoring_manager.group_header_rows) - set(self.monitoring_manager.tag_bit_rows)

    def _on_tag_table_selection_changed(self):
        """The old per-widget highlight dance is gone: QTableView paints the whole selected
        row itself -- there are no opaque cell widgets left to paint over the highlight.
        The tracked set is kept only for the code that clears it on structural changes."""
        self._highlighted_tag_rows = self._get_selected_tag_rows()

    def _set_tag_row_highlight(self, row, highlighted):
        """No-op since the model/view swap: row selection is painted by the view itself."""
        return

    def _connect_signals(self):
        """Connect all UI signals to their handlers."""
        # Connection signals
        self.connect_btn.clicked.connect(self._connect)
        self.disconnect_btn.clicked.connect(self._disconnect)

        # Monitoring tab signals (keep existing monitoring functionality)
        if hasattr(self, 'tag_start_monitoring_btn'):
            self.tag_start_monitoring_btn.clicked.connect(self._start_monitoring)
        if hasattr(self, 'tag_stop_monitoring_btn'):
            self.tag_stop_monitoring_btn.clicked.connect(self._stop_monitoring)
        if hasattr(self, 'write_selected_btn'):
            self.write_selected_btn.clicked.connect(self._write_selected_tags)
        if hasattr(self, 'write_all_btn'):
            self.write_all_btn.clicked.connect(self._write_all_tags)
        if hasattr(self, 'tags_log_btn'):
            self.tags_log_btn.clicked.connect(self._toggle_tags_logging)

    def _toggle_tags_logging(self):
        """Start or stop CSV logging of every Tags poll tick."""
        if self.monitoring_manager.is_logging():
            self.monitoring_manager.stop_csv_logging()
            self.tags_log_btn.setText("Log to CSV")
            self._log("Stopped logging Tags data to CSV")
            return

        from PySide6.QtWidgets import QFileDialog
        file_path, _ = QFileDialog.getSaveFileName(self, "Log Tags to CSV", "tags_log.csv", "CSV Files (*.csv)")
        if not file_path:
            return
        try:
            self.monitoring_manager.start_csv_logging(file_path)
        except OSError as e:
            QMessageBox.warning(self, "Logging Failed", f"Could not open file for logging: {e}")
            return
        self.tags_log_btn.setText("Stop Logging")
        self._log(f"Logging Tags data to {file_path}")

    def _apply_connection_settings(self, vals):
        """Copy a dict of connection fields onto the live attributes _connect() reads --
        the shape ConnectionSettingsDialog.get_values() produces, and also what a loaded
        Session file's "connection" section uses, so both go through the same one place."""
        self.connection_mode = vals['mode']
        self.target_ip = vals['ip']
        self.target_port = vals['port']
        self.target_unit_id = vals['unit']
        self.serial_port = vals['serial_port']
        self.baudrate = vals['baudrate']
        self.parity = vals['parity']
        self.stopbits = vals['stopbits']
        self.bytesize = vals['bytesize']
        self.serial_framer = vals['serial_framer']
        self.tcp_framer = vals['tcp_framer']
        self.fast_lan_mode = vals['fast_lan_mode']
        self.interface_ip = vals['interface_ip']
        self.poll_interval_ms = vals.get('poll_interval_ms')
        self.min_gap_ms = vals.get('min_gap_ms')
        # These are the *active device's* settings now (Device Settings / Find Devices /
        # Recent Connections all land here) -- store them on it.
        device = self._device(self.active_device) if self.active_device else None
        if device is not None:
            device["connection"] = normalize_connection(vals)
            device["unit"] = int(vals['unit'])
            self._refresh_tag_device_ui()
            self._sync_active_device()

    def _show_connection_settings(self, serial_overrides=None, tcp_overrides=None, device=None):
        """Show the connection settings dialog for one device. Without `device` (Find
        Devices / Serial Discovery "Apply to Connection Settings"), ask which device the
        found settings are for when there are several; a connected device can't be edited."""
        if device is None:
            device = self._ask_device_for_settings()
            if device is None:
                return
        if device in self._connected_devices:
            QMessageBox.information(self, "Connection Settings", f"Disconnect {device} before changing its settings.")
            return
        # The dialog reads/writes the classic attrs, which mirror the default device: point
        # them at `device` for the edit, then back (the default stays the first device).
        default_device = self.active_device
        self.active_device = device
        self._sync_active_device()
        try:
            self._run_connection_settings_dialog(serial_overrides, tcp_overrides)
        finally:
            if self._device(default_device) is not None:
                self.active_device = default_device
            self._sync_active_device()

    def _run_connection_settings_dialog(self, serial_overrides=None, tcp_overrides=None):
        dialog = ConnectionSettingsDialog(
            self, self.connection_history, self,
            serial_overrides=serial_overrides, tcp_overrides=tcp_overrides,
        )
        if dialog.exec() == QDialog.Accepted:
            vals = dialog.get_values()
            self._apply_connection_settings(vals)
            self.connection_history = vals['history']
            self._record_connection_history()
            self._update_connection_info()
            self._save_settings()
        elif dialog.find_devices_requested_mode is not None:
            self._find_devices(dialog.find_devices_requested_mode)

    def _get_monitoring_tags(self):
        """Get all monitoring tags from the table."""
        return self.monitoring_manager.get_monitoring_tags()

    TAG_ROW_FIELDS = ['Tag Name', 'Group', 'Mode', 'Type', 'Address', 'Count', 'Format', 'Comment', 'Enabled',
                      'Scale Enabled', 'Scale Mode', 'Raw Min', 'Raw Max', 'Scaled Min',
                      'Scaled Max', 'Factor', 'Scale Factor', 'Value Type', 'Bit Names', 'Expression', 'Device', 'Unit ID']
    # Per-installation, not part of a device *type* -- left out of saved Profiles.
    DEVICE_ROW_FIELDS = ('Device', 'Unit ID')

    def _build_tag_export_rows(self):
        """The Tags table as a list of plain dicts, one per tag, in the exact shape both
        CSV export and a saved Session file use -- a single source of truth so the two
        can never drift out of sync with each other."""
        rows = []
        for tag in self._get_monitoring_tags():
            scaling = self.monitoring_manager.tag_scaling.get(tag['row'])
            bit_names = self.monitoring_manager.tag_bits.get(tag['row'])
            rows.append({
                'Tag Name': tag['name'],
                'Group': tag.get('group', ''),
                'Mode': tag['mode'],
                'Type': tag['type'],
                'Address': tag['address'],
                'Count': tag['count'],
                'Format': tag['format'],
                'Comment': tag['comment'],
                'Enabled': tag['enabled'],
                'Scale Enabled': bool(scaling),
                'Scale Mode': scaling.get('mode', 'linear') if scaling else '',
                'Raw Min': scaling.get('raw_min', '') if scaling else '',
                'Raw Max': scaling.get('raw_max', '') if scaling else '',
                'Scaled Min': scaling.get('scaled_min', '') if scaling else '',
                'Scaled Max': scaling.get('scaled_max', '') if scaling else '',
                'Factor': scaling.get('factor', '') if scaling else '',
                'Scale Factor': scaling.get('scale_factor', '') if scaling else '',
                'Value Type': scaling.get('value_type', '') if scaling else '',
                'Bit Names': json.dumps(bit_names) if bit_names else '',
                # Unit ID travels with the name so an import elsewhere can recreate the
                # device; blank for the connection's own unit.
                'Expression': tag.get('expression', ''),
                'Device': tag.get('device', ''),
                'Unit ID': tag['unit'] if tag.get('unit') is not None else '',
            })
        return rows

    @staticmethod
    def _parse_bit_names(raw_text):
        """Decode the 'Bit Names' export column (a JSON object of bit index -> name)
        back into a plain dict, tolerating blank/old exports and corrupt text alike --
        neither is an import error, just "no bit names configured"."""
        raw_text = (raw_text or '').strip()
        if not raw_text:
            return None
        try:
            names = json.loads(raw_text)
        except (ValueError, TypeError):
            return None
        return names if isinstance(names, dict) and names else None

    def _tag_bulk_finish(self):
        """Replay the end state of a bulk load once. The old per-row flow left the last
        visible added row selected (a hidden add cleared the selection), the Name column
        width reflected every added name, and the vertical-header labels were refreshed
        per row -- same final state, O(N) once instead of per row."""
        last = getattr(self, "_tag_bulk_last_visible", None)
        if self._tag_model.rowCount():
            if last is not None and not self.monitoring_tag_table.isRowHidden(last):
                self.monitoring_tag_table.selectRow(last)
                self.monitoring_tag_table.setCurrentCell(last, 0)
            else:
                self.monitoring_tag_table.clearSelection()
        self._update_tag_name_column_width()
        self._refresh_bit_row_header_labels()

    def _apply_imported_tag_rows(self, rows):
        """Clears the Tags table and repopulates it from `rows` (the same per-tag dict
        shape _build_tag_export_rows produces) -- shared by CSV import and Load Session,
        so a row from either source is handled by the exact same tolerant, older-export
        -friendly logic. Returns the number of tags actually imported."""
        self._close_all_bit_view_dialogs()
        self.monitoring_tag_table.clearSpans()
        self._tag_model.reset_layout()
        self.monitoring_manager.tag_scaling.clear()
        self.monitoring_manager.tag_groups.clear()
        self.monitoring_manager.group_header_rows.clear()
        self.monitoring_manager.tag_bits.clear()
        self.monitoring_manager.tag_bit_rows.clear()
        self.monitoring_manager.expanded_bit_tags.clear()
        self.monitoring_manager.tag_numbers.clear()
        self.monitoring_manager.tag_raw_numbers.clear()
        self._bit_child_last_raw.clear()
        self.tag_store.clear()

        # Old exports have no Device/Unit ID columns -- every tag then simply stays on
        # the connection's own unit, exactly like before devices existed.
        self._ensure_tag_devices((r.get('Device', ''), r.get('Unit ID', '')) for r in rows)
        if not self.tag_devices and any(not (r.get('Device') or '').strip() for r in rows):
            # Old-format rows with no Device column need somewhere to land even when
            # every device was explicitly removed -- same rescue Load Session uses.
            self._ensure_default_device()
            self.active_device = self.tag_devices[0]["name"]
        known_devices = {d["name"] for d in self.tag_devices}

        imported_count = 0
        self._tag_bulk_loading = True
        self._tag_bulk_last_visible = None
        try:
            for row in rows:
                try:
                    new_row = self.monitoring_tag_table.rowCount()
                    device = (row.get('Device') or '').strip()
                    # Older exports have no "Enabled"/"Group" column -- absent means every tag
                    # was implicitly enabled/ungrouped, since neither concept existed yet.
                    enabled = str(row.get('Enabled', 'True')).strip().lower() in ('true', '1', 'yes')
                    group = row.get('Group', '').strip()
                    if group and group not in self.tag_group_names:
                        self.tag_group_names.append(group)
                        # A group that arrives from a load starts collapsed; the user expands it.
                        self.collapsed_groups.add(group)
                    self._add_monitoring_tag(
                        tag_name=row.get('Tag Name', '').strip(),
                        mode=row.get('Mode', 'Read').strip(),
                        tag_type=row.get('Type', 'Coil').strip(),
                        address=int(row.get('Address', 0)),
                        count=int(row.get('Count', 1)),
                        value_format=row.get('Format', 'U16').strip(),
                        comment=row.get('Comment', '').strip(),
                        enabled=enabled,
                        group=group,
                        expression=(row.get('Expression') or '').strip(),
                        # Not "" -- that means "the open device tab" for a new tag, which would
                        # put a whole Device-less (older) import on whatever tab was open.
                        device=device if device in known_devices else self.active_device,
                    )
                    imported_count += 1
                except (ValueError, KeyError) as e:
                    self._log(f"Skipping invalid row: {e}")
                    continue

                bit_names = self._parse_bit_names(row.get('Bit Names', ''))
                if bit_names:
                    self.monitoring_manager.tag_bits[new_row] = bit_names

                # Older exports have no scaling columns -- absent means "not scaled",
                # not an error.
                scale_enabled = str(row.get('Scale Enabled', '')).strip().lower() in ('true', '1', 'yes')
                if not scale_enabled:
                    continue
                # Older exports have no "Scale Mode" column -- linear was the only
                # mode that existed when they were written.
                scale_mode = (row.get('Scale Mode', '') or 'linear').strip().lower()
                try:
                    if scale_mode == 'multiply':
                        scaling = {
                            'enabled': True,
                            'mode': 'multiply',
                            'factor': float(row.get('Factor', 1) or 1),
                            'value_type': row.get('Value Type', '').strip() or 'Real',
                        }
                    else:
                        scaling = {
                            'enabled': True,
                            'mode': 'linear',
                            'raw_min': float(row.get('Raw Min', 0) or 0),
                            'raw_max': float(row.get('Raw Max', 0) or 0),
                            'scaled_min': float(row.get('Scaled Min', 0) or 0),
                            'scaled_max': float(row.get('Scaled Max', 0) or 0),
                            'value_type': row.get('Value Type', '').strip() or 'Real',
                        }
                    scale_factor = str(row.get('Scale Factor') or '').strip()
                    if scale_factor:
                        scaling['scale_factor'] = scale_factor
                except (ValueError, TypeError) as e:
                    self._log(f"Skipping invalid scaling config on imported row: {e}")
                    continue
                self.monitoring_manager.tag_scaling[new_row] = scaling

        finally:
            self._tag_bulk_loading = False
        self._tag_bulk_finish()
        # Import order doesn't reflect group clustering -- lay it out properly in one
        # pass now that every tag/group is in place, instead of per-row during the loop.
        if self.tag_group_names:
            self._rebuild_tag_table_grouped()

        self._refresh_bit_row_header_labels()
        self._refresh_tag_device_ui()
        return imported_count

    def _live_tag_names_for_import(self):
        """Names of the tags already on the device an import would land on -- what the
        Profiles View status dots compare against. Same rule as _import_additional_tag_rows'
        duplicate check: a name only counts as present on that same device."""
        target = self._default_tag_device()
        return {t.get("Tag Name", "") for t in self._build_tag_export_rows()
                if (t.get("Device") or "") == (target or "")}

    def _import_additional_tag_rows(self, rows, device=None):
        """Add `rows` (the same per-tag dict shape _build_tag_export_rows produces) as
        NEW tags alongside whatever's already in the Tags table, instead of
        _apply_imported_tag_rows' clear-and-repopulate -- used by the Profiles tab's
        per-tag import picker, where the user is choosing which of a profile's tags to
        bring in alongside their current ones, not replacing the table outright. A row
        whose Tag Name already matches a live tag is skipped rather than added as a
        duplicate -- it's already present, there's nothing to import. Returns
        (imported_count, skipped_count)."""
        # Selection affects where _add_monitoring_tag(insert_row=None) inserts (below the
        # last selected row) -- clear it first so every row in this batch lands at the end,
        # in order, regardless of whatever happened to be selected before this ran.
        self.monitoring_tag_table.clearSelection()
        # Rows land on `device` (default: whichever device tab is open). A tag only counts
        # as already present on that same device -- two meters both get their own "V1".
        target_device = self._default_tag_device() if device is None else device
        if not target_device:
            # No device exists to land these tags on (e.g. every device was removed) --
            # same rescue CSV import and Load Session use.
            self._ensure_default_device()
            self.active_device = self.tag_devices[0]["name"]
            self._refresh_tag_device_ui()
            target_device = self.active_device
        existing_names = {(t['name'], t.get('device', '')) for t in self.monitoring_manager.get_monitoring_tags()}

        imported_count = 0
        skipped_count = 0
        self._tag_bulk_loading = True
        self._tag_bulk_last_visible = None
        try:
            for row in rows:
                name = row.get('Tag Name', '').strip()
                if name and (name, target_device) in existing_names:
                    skipped_count += 1
                    continue

                new_row = self.monitoring_tag_table.rowCount()
                try:
                    group = row.get('Group', '').strip()
                    if group and group not in self.tag_group_names:
                        self.tag_group_names.append(group)
                        # A group that arrives from a load starts collapsed; the user expands it.
                        self.collapsed_groups.add(group)
                    self._add_monitoring_tag(
                        tag_name=name,
                        mode=row.get('Mode', 'Read').strip(),
                        tag_type=row.get('Type', 'Coil').strip(),
                        address=int(row.get('Address', 0)),
                        count=int(row.get('Count', 1)),
                        value_format=row.get('Format', 'U16').strip(),
                        comment=row.get('Comment', '').strip(),
                        enabled=str(row.get('Enabled', 'True')).strip().lower() in ('true', '1', 'yes'),
                        group=group,
                        expression=(row.get('Expression') or '').strip(),
                        device=target_device,
                    )
                    existing_names.add((name, target_device))
                    imported_count += 1
                except (ValueError, KeyError) as e:
                    self._log(f"Skipping invalid row: {e}")
                    continue

                bit_names = self._parse_bit_names(row.get('Bit Names', ''))
                if bit_names:
                    self.monitoring_manager.tag_bits[new_row] = bit_names

                scale_enabled = str(row.get('Scale Enabled', '')).strip().lower() in ('true', '1', 'yes')
                if not scale_enabled:
                    continue
                scale_mode = (row.get('Scale Mode', '') or 'linear').strip().lower()
                try:
                    if scale_mode == 'multiply':
                        scaling = {
                            'enabled': True,
                            'mode': 'multiply',
                            'factor': float(row.get('Factor', 1) or 1),
                            'value_type': row.get('Value Type', '').strip() or 'Real',
                        }
                    else:
                        scaling = {
                            'enabled': True,
                            'mode': 'linear',
                            'raw_min': float(row.get('Raw Min', 0) or 0),
                            'raw_max': float(row.get('Raw Max', 0) or 0),
                            'scaled_min': float(row.get('Scaled Min', 0) or 0),
                            'scaled_max': float(row.get('Scaled Max', 0) or 0),
                            'value_type': row.get('Value Type', '').strip() or 'Real',
                        }
                    scale_factor = str(row.get('Scale Factor') or '').strip()
                    if scale_factor:
                        scaling['scale_factor'] = scale_factor
                except (ValueError, TypeError) as e:
                    self._log(f"Skipping invalid scaling config on imported row: {e}")
                    continue
                self.monitoring_manager.tag_scaling[new_row] = scaling

        finally:
            self._tag_bulk_loading = False
        self._tag_bulk_finish()
        if self.tag_group_names:
            self._rebuild_tag_table_grouped()

        self._refresh_bit_row_header_labels()
        return imported_count, skipped_count

    def _import_tag_rows_into_device(self, rows, device):
        """Replace `device`'s tags with `rows`, ignoring any Device/Unit ID columns in them
        and leaving every other device's tags alone. Returns (imported, replaced)."""
        manager = self.monitoring_manager
        old_rows = [r for r in range(self.monitoring_tag_table.rowCount())
                    if r not in manager.group_header_rows and r not in manager.tag_bit_rows
                    and self._row_device(r) == device]
        self._remove_tag_rows(old_rows)
        imported, _skipped = self._import_additional_tag_rows(rows, device=device)
        self._apply_tag_row_visibility()
        return imported, len(old_rows)

    def _export_tags_csv(self):
        """Export tags to CSV file."""
        try:
            from PySide6.QtWidgets import QFileDialog

            row_count = self.monitoring_tag_table.rowCount()
            if row_count == 0:
                QMessageBox.warning(self, "No Tags", "No tags to export. Please add tags first.")
                return

            rows = self._build_tag_export_rows()
            if not rows:
                QMessageBox.warning(self, "No Tags", f"No tags to export. Table has {row_count} rows but no valid tags found. Please add tags with valid addresses or names.")
                return

            # Get save file path
            file_path, _ = QFileDialog.getSaveFileName(
                self, "Export Tags CSV", f"tags_{time.strftime('%Y%m%d_%H%M%S')}.csv", "CSV Files (*.csv)"
            )

            if not file_path:
                return

            # Export to CSV
            with open(file_path, 'w', newline='', encoding='utf-8') as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=self.TAG_ROW_FIELDS)
                writer.writeheader()
                writer.writerows(sanitize_csv_row(row) for row in rows)

            self._log(f"Exported {len(rows)} tags to {file_path}")
            QMessageBox.information(self, "Export Complete", f"Successfully exported {len(rows)} tags to CSV file!")

        except Exception as e:
            self._log(f"Error exporting CSV: {e}")
            QMessageBox.critical(self, "Error", f"Failed to export tags: {e}")

    def _import_tags_csv(self):
        """Import tags from CSV file."""
        try:
            from PySide6.QtWidgets import QFileDialog

            # Get file path
            file_path, _ = QFileDialog.getOpenFileName(
                self, "Import Tags CSV", "", "CSV Files (*.csv)"
            )

            if not file_path:
                return

            # Read CSV file
            with open(file_path, 'r', encoding='utf-8') as csvfile:
                reader = csv.DictReader(csvfile)

                # Validate CSV structure
                required_fields = ['Tag Name', 'Mode', 'Type', 'Address', 'Count', 'Format', 'Comment']
                if not reader.fieldnames or not all(field in reader.fieldnames for field in required_fields):
                    QMessageBox.warning(self, "Invalid CSV",
                        "CSV file must contain columns: Tag Name, Mode, Type, Address, Count, Format, Comment")
                    return

                rows = [unsanitize_csv_row(row) for row in reader]

            device = self._tag_device_filter
            if device:
                # A device's tab is open: the file is that device's tag list (the same
                # meter-model CSV gets imported once per meter) -- replace only its tags.
                imported_count, replaced = self._import_tag_rows_into_device(rows, device)
                self._log(f"Imported {imported_count} tags into {device} from {file_path}"
                          + (f" (replaced its {replaced} previous tags)" if replaced else ""))
                QMessageBox.information(self, "Import Complete",
                    f"Successfully imported {imported_count} tags into {device}!"
                    + (f"\n\nIts {replaced} previous tag(s) were replaced; other devices' tags are unchanged."
                       if replaced else ""))
                return

            imported_count = self._apply_imported_tag_rows(rows)
            self._log(f"Imported {imported_count} tags from {file_path}")
            QMessageBox.information(self, "Import Complete",
                f"Successfully imported {imported_count} tags from CSV file!")

        except Exception as e:
            self._log(f"Error importing CSV: {e}")
            QMessageBox.critical(self, "Error", f"Failed to import tags: {e}")

    def _set_connection_controls(self, connected: bool, connecting: bool = False):
        """Update UI control states based on connection status."""
        if connecting:
            self.connect_btn.setEnabled(False)
            self.disconnect_btn.setEnabled(False)
            self.settings_btn.setEnabled(False)
            # STRICT: Always disable monitoring checkbox during connection

            # During connection attempt, disable all monitoring entry points
            if hasattr(self, 'address_table_widget'):
                self.address_table_widget.monitoring_checkbox.setEnabled(False)

            if hasattr(self, 'tag_start_monitoring_btn'):
                self.tag_start_monitoring_btn.setEnabled(False)

            if hasattr(self, 'register_scanner_widget'):
                self.register_scanner_widget.refresh_connection_state()

            return


        self.connect_btn.setEnabled(not connected)
        self.disconnect_btn.setEnabled(connected)
        self.settings_btn.setEnabled(not connected)
        
        # STRICT: Disable all functions when there is no Modbus connection

        # Update Address Table controls
        if hasattr(self, 'address_table_widget'):
            # Its own Device selector decides, not the window-wide state.
            table_connected = self.address_table_widget.has_active_connection()
            self.address_table_widget.function_combo.setEnabled(table_connected)
            self.address_table_widget.address_input.setEnabled(table_connected)
            self.address_table_widget.count_input.setEnabled(table_connected)
            self.address_table_widget.offset_checkbox.setEnabled(table_connected)
            self.address_table_widget.create_btn.setEnabled(table_connected)
            self.address_table_widget.update_monitoring_availability()
        
        # Also disable tag monitoring controls when not connected

        # Update Tag monitoring controls
        if hasattr(self, 'tag_start_monitoring_btn'):
            self.tag_start_monitoring_btn.setEnabled(connected)
            
        if hasattr(self, 'tag_stop_monitoring_btn'):
            self.tag_stop_monitoring_btn.setEnabled(False)
            # Ensure stop is disabled if we are not connected
            if not connected:
                self.tag_stop_monitoring_btn.setEnabled(False)

        # tag_offset_checkbox is deliberately left alone here -- it's a local address-
        # interpretation preference, not a live-connection dependency (see its construction
        # above); only actively monitoring should disable it, already enforced by
        # _set_tag_editor_enabled.

        if hasattr(self, 'register_scanner_widget'):
            self.register_scanner_widget.refresh_connection_state()

    def on_tab_changed(self, index):
        """Handle tab change to implement smart monitoring interlock."""
        try:
            # Get the current tab text
            tab_text = self.tab_widget.tabText(index)
            self._log(f"Switched to tab: {tab_text}")
            
            # Address Table live monitoring and Tags monitoring run side by side: every
            # request takes the shared busy interlock (_reserve_range), so they simply take
            # turns on the connection. Switching tabs only refreshes control states.
            if tab_text in ("Address Table", "Tags"):
                if hasattr(self, 'address_table_widget'):
                    self.address_table_widget.update_monitoring_availability()
            if tab_text == "Tags":
                # Enable tag monitoring controls -- but not if monitoring is already
                # running, or returning to this tab would wrongly re-enable Start and
                # make an active monitoring session look stopped.
                if hasattr(self, 'tag_start_monitoring_btn'):
                    if self._any_device_connected():
                        self.tag_start_monitoring_btn.setEnabled(not self.monitoring_active)
                if hasattr(self, 'tag_stop_monitoring_btn'):
                    self.tag_stop_monitoring_btn.setEnabled(self.monitoring_active)

        except Exception as e:
            self._log(f"Error in tab change: {e}")

    def _tag_write_enter(self, row):
        """Enter in a Write Value cell writes just that tag -- mirrors the Modbus Poll
        workflow of typing a value and hitting Enter, without needing to select the row
        and click Write Selected first."""
        if self._updating_tag_table:
            return
        self.monitoring_tag_table.selectRow(row)
        self.monitoring_tag_table.setCurrentCell(row, 9)
        self._write_selected_tags()

    def _write_selected_tags(self):
        """Write selected rows from the integrated Tags table."""
        if not self._check_connection():
            return

        selected_rows = self._get_selected_tag_rows()
        if not selected_rows:
            QMessageBox.warning(self, "No Tag Selected", "Please select at least one tag row to write.")
            return

        self._write_tag_rows(selected_rows)

    def _write_all_tags(self):
        """Write every Write-mode tag in the table, regardless of selection or of the
        per-tag Enabled checkbox -- same "manual actions always work" carve-out as
        Write Selected and the one-shot Enter write (see the Enabled checkbox's
        tooltip), since Enabled only pauses continuous polling, not a deliberate
        one-off write the user just asked for."""
        if not self._check_connection():
            return

        # With a device tab open, only that device's tags -- never a device the user isn't
        # looking at (collapsed groups still count; they're the user's own tags).
        manager = self.monitoring_manager
        all_rows = {r for r in range(self.monitoring_tag_table.rowCount())
                    if r not in manager.group_header_rows and r not in manager.tag_bit_rows
                    and (self._tag_device_filter is None or self._row_device(r) == self._tag_device_filter)}
        if not all_rows:
            QMessageBox.warning(self, "No Tags", "There are no tags to write.")
            return

        self._write_tag_rows(all_rows)

    def _write_tag_rows(self, rows):
        """Shared by Write Selected and Write All -- validates and writes whichever
        row set the caller collected."""
        tags_to_write = []
        for row in rows:
            if self._tag_model.is_header_row(row) or self._tag_model.is_bit_row(row):
                continue
            rec = self._tag_model.record(row)

            mode = rec.mode
            write_value = (rec.write_value or "").strip()

            if mode != "Write":
                self._log(f"Skipped row {row + 1}: tag is in Read mode")
                continue

            if not write_value:
                self._log(f"Skipped row {row + 1}: no write value specified")
                continue

            # Same device/unit/client attachment get_monitoring_tags() gives every tag --
            # _write_tag -> _tag_client routes through the tag's own device's link and
            # refuses any tag that carries neither a client nor a device name.
            device = self._row_device(row)
            tag = {
                "name": (rec.tag_name or "").strip(),
                "mode": mode,
                "type": rec.tag_type,
                "address": int(rec.address),
                "count": int(rec.count),
                "format": rec.value_format or default_format_for(rec.tag_type),
                "comment": (rec.comment or "").strip(),
                "write_value": write_value,
                "row": row,
                "device": device,
                "unit": self._tag_device_unit(device),
                "client": self._device_client(device),
            }

            tags_to_write.append(tag)

        if not tags_to_write:
            QMessageBox.warning(self, "No Valid Tags", "No write-mode tags with values found.")
            return

        if not self._confirm_write(tags_to_write):
            self._log("Write cancelled by user")
            # A reflexive second Enter (the same key that triggers Enter-in-cell
            # writes) lands on this dialog's No-default button and cancels the
            # write silently -- the System Log line above is easy to miss while
            # watching physical equipment instead of the app, so also flash it
            # somewhere visible without requiring another dismissal click.
            self.status_bar.showMessage("Write cancelled -- no value was sent to the device", 5000)
            return

        wrote_count = 0
        was_monitoring = self.monitoring_active

        if was_monitoring:
            self.monitoring_timer.stop()
            self._log("Safety interlock: Tags monitoring paused while write request is active")

        try:
            for tag in tags_to_write:
                try:
                    self._validate_tag_request(tag, "write")
                    if not self._begin_modbus_operation(tag, "write"):
                        self._log(f"Safety interlock: skipped write for {tag['name']} because the range is busy")
                        continue

                    start_time = time.perf_counter()
                    try:
                        success, written_value, write_status = self._write_tag(tag)
                    finally:
                        self._end_modbus_operation(tag, "write")
                    elapsed_ms = (time.perf_counter() - start_time) * 1000

                    self._display_raw_data(
                        f"Tag[{tag['name']}] Write", written_value if success else None, elapsed_ms,
                        function_code_for(tag["type"], is_write=True, count=tag.get("count", 1)),
                        device=tag.get("device"),
                    )

                    if success:
                        wrote_count += 1
                        timestamp = time.strftime("%H:%M:%S")
                        # Update the Write Value / Timestamp columns in the table
                        self._tag_model.set_live_cell(tag["row"], 9, str(written_value))
                        self._tag_model.set_live_cell(tag["row"], 11, timestamp)

                        self._log(f"{write_status}: {tag['name']} at {tag['address']} = {written_value}")
                    else:
                        self._log(f"{write_status}: {tag['name']}")
                except ValueError as e:
                    self._log(f"Invalid write value for {tag['name']}: {e}")
                except Exception as e:
                    self._log(f"Write error for {tag['name']}: {e}")
        finally:
            if was_monitoring and self.monitoring_active:
                self.monitoring_timer.start(self.monitoring_manager.effective_tick_ms())
                self._log("Safety interlock: Tags monitoring resumed after write request")

        if wrote_count:
            self._log(f"Successfully wrote {wrote_count} tag(s)")

    def _confirm_write(self, tags_to_write):
        """Ask before any value actually reaches the wire -- mirrors the confirm
        already required for "Remove All Tags" (a data-loss risk), extended to writes
        (a real-equipment risk). Defaults to No so a reflexive Enter doesn't confirm it.

        Includes a "don't ask again" checkbox scoped to the CURRENT connection only
        (cleared on every new connect(), see _connect) -- unlike SafetyWarningDialog's
        permanent, no-way-back suppression, this can't silently stay off for months on
        a box someone else later points at live equipment."""
        if self._write_confirm_suppressed:
            return True

        max_listed = 8
        lines = [
            (f"  {tag['device']}: " if len(self.tag_devices) > 1 and tag.get("device") else "  ")
            + f"{tag['name']} @ {tag['address']} ({tag['type']}) = {tag['write_value']}"
            for tag in tags_to_write[:max_listed]
        ]
        if len(tags_to_write) > max_listed:
            lines.append(f"  ...and {len(tags_to_write) - max_listed} more")

        plural = "s" if len(tags_to_write) != 1 else ""
        message = (
            f"About to write {len(tags_to_write)} value{plural}:\n\n"
            + "\n".join(lines)
            + "\n\nContinue?"
        )

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Confirm Write")
        box.setText(message)
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.setDefaultButton(QMessageBox.No)
        suppress_checkbox = QCheckBox("Don't ask again until a device reconnects")
        box.setCheckBox(suppress_checkbox)
        reply = box.exec()

        confirmed = reply == QMessageBox.Yes
        if confirmed and suppress_checkbox.isChecked():
            self._write_confirm_suppressed = True
        return confirmed

    def _tag_client(self, tag):
        """The client a tag's requests go through: its device's link. Raises if that
        device isn't connected -- never fall back to another device's link."""
        client = tag.get("client")
        if client is None and "device" in tag:
            client = self._device_client(tag["device"])
        if client is None:
            raise ValueError(f"device '{tag.get('device', '?')}' is not connected")
        return client

    def _write_tag(self, tag):
        client = self._tag_client(tag)
        if tag["type"] in ("Discrete Input", "Input Register"):
            raise ValueError(f"{tag['type']} is read-only")

        if not tag["write_value"]:
            raise ValueError("write value is empty")

        if tag["type"] == "Coil":
            values = self._parse_coil_values(tag["write_value"])
            protocol_offset = self._tag_user_address_to_offset(tag)
            if tag["count"] == 1:
                desired_value = values[0]
                current_value = self._read_tag_value(tag)
                if current_value == desired_value:
                    return True, desired_value, "Skipped write; value already matches"

                if not client.write_coil(protocol_offset, desired_value, unit_id=tag.get("unit")):
                    return False, desired_value, "Write failed"

                verified_value = self._read_tag_value(tag)
                if verified_value != desired_value:
                    return False, desired_value, f"Write verification failed; read back {verified_value}"
                return True, desired_value, "Write verified"

            values = self._fit_write_values(values, tag["count"])
            current_values = self._read_tag_value(tag)
            if current_values == values:
                return True, values, "Skipped write; values already match"

            if not client.write_coils(protocol_offset, values, unit_id=tag.get("unit")):
                return False, values, "Write failed"

            verified_values = self._read_tag_value(tag)
            if verified_values != values:
                return False, values, f"Write verification failed; read back {verified_values}"
            return True, values, "Write verified"

        value_format = (tag.get("format") or "U16").strip().upper()
        desired_registers = self._parse_register_values(tag["write_value"], value_format, tag["count"])
        protocol_offset = self._tag_user_address_to_offset(tag)

        current_registers = self._read_tag_value(tag)
        if tag["count"] == 1 and not isinstance(current_registers, list):
            current_registers = [current_registers]
        if isinstance(current_registers, list):
            current_registers = current_registers[: tag["count"]]

        if current_registers == desired_registers:
            return True, self._format_written_value(tag, desired_registers), "Skipped write; value already matches"

        if tag["count"] == 1:
            if not client.write_register(protocol_offset, desired_registers[0], unit_id=tag.get("unit")):
                return False, self._format_written_value(tag, desired_registers), "Write failed"
        else:
            if not client.write_registers(protocol_offset, desired_registers, unit_id=tag.get("unit")):
                return False, self._format_written_value(tag, desired_registers), "Write failed"

        verified_registers = self._read_tag_value(tag)
        if tag["count"] == 1 and not isinstance(verified_registers, list):
            verified_registers = [verified_registers]
        if isinstance(verified_registers, list):
            verified_registers = verified_registers[: tag["count"]]

        if verified_registers != desired_registers:
            return (
                False,
                self._format_written_value(tag, desired_registers),
                f"Write verification failed; read back {self._format_written_value(tag, verified_registers)}",
            )
        return True, self._format_written_value(tag, desired_registers), "Write verified"

    def _read_tag_value(self, tag, modbus=None):
        """modbus defaults to self.modbus, but a caller running off the GUI thread (the
        Write-mode Tags poll worker) must pass its own snapshot explicitly instead --
        self.modbus can be swapped out by a disconnect/reconnect on the GUI thread while
        such a worker is still mid-read, same reasoning TagPollWorker already applies to
        the read-mode poll (see poll_worker.py)."""
        modbus = modbus if modbus is not None else self._tag_client(tag)
        try:
            protocol_offset = self._tag_user_address_to_offset(tag)
        except ValueError as e:
            raise ValueError(f"Address error for tag {tag['name']}: {e}")

        unit = tag.get("unit")
        if tag["type"] == "Coil":
            value = modbus.read_coils(protocol_offset, tag["count"], unit_id=unit)
        elif tag["type"] == "Holding Register":
            value = modbus.read_registers(protocol_offset, tag["count"], unit_id=unit)
        else:
            raise ValueError(f"{tag['type']} cannot be written")

        if value is None:
            raise ValueError("pre-read failed; write blocked")

        value = value[:tag["count"]] if isinstance(value, list) else value
        if tag["count"] == 1 and isinstance(value, list):
            return value[0]
        return value

    def _parse_coil_values(self, value_text):
        values = []
        for raw_value in value_text.split(","):
            value = raw_value.strip().lower()
            if not value:
                continue
            if value in ("1", "true", "on"):
                values.append(True)
            elif value in ("0", "false", "off"):
                values.append(False)
            else:
                raise ValueError("coil values must be 0/1, true/false, or on/off")
        if not values:
            raise ValueError("write value is empty")
        return values

    def _parse_register_values(self, value_text, value_format, register_count):
        raw = [part.strip() for part in str(value_text).split(",") if part.strip()]
        if not raw:
            raise ValueError("write value is empty")

        value_format = (value_format or "U16").strip().upper()
        base_format, swap_words, swap_bytes, bit_field = parse_value_format(value_format)
        if bit_field is not None:
            raise ValueError("bit-field writes are not supported; write the raw register instead")

        def wire_word(word):
            return swap_register_bytes([word])[0] if swap_bytes else word

        word_width = format_word_width(base_format)
        if register_count % word_width != 0:
            raise ValueError(f"{value_format} requires count to be a multiple of {word_width}")

        expected_values = register_count // word_width
        if len(raw) != expected_values:
            raise ValueError(f"expected {expected_values} value(s), got {len(raw)}")

        registers = []
        for token in raw:
            if base_format == "HEX":
                raw_hex = token[2:] if token.lower().startswith("0x") else token
                if not raw_hex or any(ch not in "0123456789abcdefABCDEF" for ch in raw_hex):
                    raise ValueError("HEX values must use hexadecimal digits only")
                num = int(raw_hex, 16)
                if num < 0 or num > 0xFFFF:
                    raise ValueError("HEX out of range (0x0000..0xFFFF)")
                registers.append(wire_word(num))
                continue
            if base_format == "S16":
                num = int(token, 10)
                if num < -32768 or num > 32767:
                    raise ValueError("S16 out of range (-32768..32767)")
                registers.append(wire_word(num & 0xFFFF))
                continue
            if base_format == "U16":
                num = int(token, 10)
                if num < 0 or num > 65535:
                    raise ValueError("U16 out of range (0..65535)")
                registers.append(wire_word(num & 0xFFFF))
                continue
            if base_format == "BOOL":
                lowered = token.lower()
                if lowered in ("1", "true", "on"):
                    registers.append(wire_word(1))
                elif lowered in ("0", "false", "off"):
                    registers.append(wire_word(0))
                elif all(ch in "01" for ch in token) and 1 <= len(token) <= 16:
                    # A full 16-bit pattern (e.g. 0000000000000101) sets individual bits directly
                    registers.append(wire_word(int(token, 2)))
                else:
                    raise ValueError("BOOL values must be 0/1, true/false, on/off, or a bit pattern like 0000000000000101")
                continue

            if base_format in ("U32", "S32", "F32", "U64", "S64", "F64"):
                bit_width = word_width * 16
                if base_format in ("F32", "F64"):
                    num = float(token)
                    if not math.isfinite(num):
                        raise ValueError(f"{base_format} must be a finite number")
                    struct_fmt = ">f" if base_format == "F32" else ">d"
                    raw_int = int.from_bytes(struct.pack(struct_fmt, num), "big", signed=False)
                else:
                    num = int(token, 10)
                    if base_format.startswith("U"):
                        max_val = (1 << bit_width) - 1
                        if num < 0 or num > max_val:
                            raise ValueError(f"{base_format} out of range (0..{max_val})")
                        raw_int = num
                    else:
                        min_val = -(1 << (bit_width - 1))
                        max_val = (1 << (bit_width - 1)) - 1
                        if num < min_val or num > max_val:
                            raise ValueError(f"{base_format} out of range ({min_val}..{max_val})")
                        raw_int = num & ((1 << bit_width) - 1)

                # Split into `word_width` 16-bit registers, most-significant first (the same
                # word order the U32/S32/F32 case always used) -- swap_words reverses that,
                # same convention _decode_register_values uses so a value written here reads
                # back identically.
                words = [(raw_int >> shift) & 0xFFFF for shift in range(bit_width - 16, -1, -16)]
                if swap_words:
                    words.reverse()
                if swap_bytes:
                    words = swap_register_bytes(words)
                registers.extend(words)
                continue

            raise ValueError(f"unsupported data format: {value_format}")

        if len(registers) != register_count:
            raise ValueError(f"expected {register_count} register value(s), got {len(registers)}")
        return registers

    def _format_written_value(self, tag, registers):
        if tag["type"] in ("Coil", "Discrete Input"):
            if isinstance(registers, list):
                if len(registers) == 1:
                    return bool(registers[0])
                return [bool(v) for v in registers]
            return bool(registers)

        fmt = (tag.get("format") or "U16").strip().upper()
        try:
            decoded = self._decode_register_values(registers if isinstance(registers, list) else [registers], fmt)
        except Exception:
            decoded = registers
        if isinstance(decoded, list) and len(decoded) == 1:
            return decoded[0]
        return decoded

    def _fit_write_values(self, values, count):
        if len(values) != count:
            raise ValueError(f"expected {count} value(s), got {len(values)}")
        return values

    def _validate_tag_request(self, tag, operation):
        user_address = int(tag["address"])
        minimum_address = 1 if self.tag_address_one_based else 0
        maximum_address = 65536 if self.tag_address_one_based else 65535
        if user_address < minimum_address or user_address > maximum_address:
            raise ValueError(f"address must be between {minimum_address} and {maximum_address}")

        start_offset = self._tag_user_address_to_offset(tag)
        if tag["count"] < 1:
            raise ValueError("count must be at least 1")
        if start_offset + tag["count"] - 1 > 65535:
            raise ValueError("address range exceeds 65535")

        if operation == "read":
            if tag["type"] in ("Holding Register", "Input Register") and tag["count"] > 125:
                raise ValueError("register reads are limited to 125 values")
            if tag["type"] in ("Coil", "Discrete Input") and tag["count"] > 2000:
                raise ValueError("coil/input reads are limited to 2000 values")
            if tag["type"] in ("Holding Register", "Input Register"):
                value_format = (tag.get("format") or "U16").strip().upper()
                width = format_word_width(value_format)
                if width > 1 and (tag["count"] % width != 0):
                    raise ValueError(f"{value_format} requires count to be a multiple of {width}")
            return

        if tag["type"] in ("Discrete Input", "Input Register"):
            raise ValueError(f"{tag['type']} is read-only")
        if tag["type"] == "Coil" and tag["count"] > 1968:
            raise ValueError("multiple-coil writes are limited to 1968 values")
        if tag["type"] == "Holding Register" and tag["count"] > 123:
            raise ValueError("multiple-register writes are limited to 123 values")
        if tag["type"] == "Holding Register":
            value_format = (tag.get("format") or "U16").strip().upper()
            width = format_word_width(value_format)
            if width > 1 and (tag["count"] % width != 0):
                raise ValueError(f"{value_format} requires count to be a multiple of {width}")

    def _begin_modbus_operation(self, tag, operation):
        return self._reserve_range(self._operation_range(tag, operation))

    def _end_modbus_operation(self, tag, operation):
        self._release_range(self._operation_range(tag, operation))

    def _operation_range(self, tag, operation):
        """Build a range dict for the Tags table's own interlock bookkeeping. Uses
        self.tag_address_one_based -- the Tags table's addressing-mode toggle -- so
        this must NOT be reused for another feature with its own independent
        addressing mode (e.g. the Address Table has its own one/zero-based
        checkbox); such callers should build their range dict directly with their
        own already-computed protocol offset and call _reserve_range/_release_range."""
        start_offset = self._tag_user_address_to_offset(tag)
        return {
            "operation": operation,
            "space": tag["type"],
            "start": start_offset,
            "end": start_offset + tag["count"] - 1,
            "unit": tag.get("unit"),
            "link": tag.get("link"),
            "tag": tag["name"],
        }

    def _reserve_range(self, request_range):
        """Shared busy/overlap interlock, keyed on a plain range dict (space/start/end)
        rather than a Tags-table tag -- lets other features (Address Table, Register
        Scanner, Trend, Script, Tag Monitoring's poll worker) participate in the same
        interlock without going through _operation_range's Tags-specific addressing-mode
        assumption. A range that carries a "link" (the link_key() tuple naming the wire
        its request will travel) conflicts with every other range on the SAME link -- an
        RS-485 line or a shared TCP gateway carries one request at a time -- and never
        with a range on a DIFFERENT link (see _ranges_conflict). Ranges with no known
        link (the legacy single connection and the tools that run through it: Address
        Table, Trend, Script, Register Scanner, unit sweep) conflict with EVERYTHING,
        which is exactly the old global-busy behavior, so no tool loses its interlock
        guarantee. Locked because reservations are made from more than one thread (see
        _active_ranges_lock's comment in __init__)."""
        with self._active_ranges_lock:
            for active_range in self._active_ranges:
                if self._ranges_conflict(request_range, active_range):
                    return False
            self._active_ranges.append(request_range)
            return True

    def _release_range(self, request_range):
        with self._active_ranges_lock:
            self._active_ranges = [
                active_range for active_range in self._active_ranges
                if active_range != request_range
            ]

    def _ranges_conflict(self, left, right):
        """Two requests conflict when they share a wire: same link = always (one request
        at a time on that wire), unknown link = conservatively with everything (the old
        global-busy behavior). DIFFERENT links never conflict, even with identical
        register ranges and unit ids -- two meters with the same address map on different
        lines are the common case this per-link lock exists to run in parallel; there is
        no shared wire and the shared read cache is keyed per client."""
        left_link, right_link = left.get("link"), right.get("link")
        if left_link is None or right_link is None:
            return True
        return left_link == right_link

    def _ranges_overlap(self, left, right):
        if left["space"] != right["space"]:
            return False
        # Different devices on one shared line never overlap. A missing/None unit means
        # "the connection's default unit", so it's only known to differ from an explicit
        # one when both are given -- otherwise assume the same device, the safe side.
        left_unit, right_unit = left.get("unit"), right.get("unit")
        if left_unit is not None and right_unit is not None and left_unit != right_unit:
            return False
        return left["start"] <= right["end"] and right["start"] <= left["end"]

    def _start_monitoring(self):
        """Start real-time data monitoring with interlock."""
        if not self._check_connection():
            return

        tags = self._get_monitoring_tags()
        read_tags = [tag for tag in tags if tag["mode"] == "Read"]
        write_tags = [tag for tag in tags if tag["mode"] == "Write"]
        if not read_tags and not write_tags:
            QMessageBox.warning(self, "No Tags", "Please add at least one read or write tag before starting monitoring.")
            return

        if not read_tags and any(tag["mode"] == "Calc" for tag in tags):
            QMessageBox.warning(self, "No Tags", "Calculated tags need at least one Read tag to work from.")
            return
        tags = [tag for tag in tags if tag["mode"] != "Calc"]  # nothing on the wire to clash
        duplicate_messages = self._find_duplicate_tag_addresses(tags)
        if duplicate_messages:
            QMessageBox.critical(
                self,
                "Duplicate Addresses",
                "Duplicate start addresses were found. Please change them before monitoring:\n\n"
                + "\n".join(duplicate_messages[:12]),
            )
            return

        overlap_messages = self._find_overlapping_tag_ranges(tags)
        if overlap_messages:
            QMessageBox.warning(
                self,
                "Overlapping Ranges",
                "Overlapping address ranges were found. Monitoring can continue, but values may be confusing:\n\n"
                + "\n".join(overlap_messages[:12]),
            )

        self._clear_monitoring_results()
        self.monitoring_active = True
        
        # Initialize monitoring manager failure tracking
        self.monitoring_manager._monitoring_failure_count = 0
        self.monitoring_manager._monitoring_poll_in_progress = False
        self.monitoring_manager._write_poll_in_progress = False
        
        # Fresh per-link schedule each start; the tick is the fastest link's interval
        # (falls back to the Tags tab spin until the schedule is built on the first
        # tick). Each tick polls only the links whose due time has arrived.
        self.monitoring_manager._link_poll.clear()
        self.monitoring_manager._cycle_links.clear()
        self.monitoring_manager._link_cycle_ms.clear()
        if hasattr(self, "_cycle_readout_label"):
            self._cycle_readout_label.setText("Cycle --")
        interval = self.monitoring_manager.effective_tick_ms()
        self._restart_monitoring_timers(interval)

        # Update correct button references for Tags tab
        if hasattr(self, 'tag_start_monitoring_btn'):
            self.tag_start_monitoring_btn.setEnabled(False)
        if hasattr(self, 'tag_stop_monitoring_btn'):
            self.tag_stop_monitoring_btn.setEnabled(True)
        self._set_tag_editor_enabled(False)

        self._log(f"Started monitoring with {interval}ms interval")

    def _find_duplicate_tag_addresses(self, tags):
        seen = {}
        duplicates = []
        for tag in tags:
            # Per device -- two meters on one line legitimately share the same addresses.
            key = (tag.get("device", ""), tag["type"], self._tag_user_address_to_offset(tag))
            if key in seen:
                other = seen[key]
                where = f" on {tag['device']}" if tag.get("device") else ""
                duplicates.append(
                    f"{tag['type']} address {tag['address']}{where}: {other['name']} and {tag['name']}"
                )
            else:
                seen[key] = tag
        return duplicates

    def _find_overlapping_tag_ranges(self, tags):
        overlaps = []
        by_type = {}
        for tag in tags:
            # Per device, like _find_duplicate_tag_addresses.
            by_type.setdefault((tag.get("device", ""), tag["type"]), []).append(tag)

        for (_device, tag_type), group in by_type.items():
            ranges = []
            for tag in group:
                start = self._tag_user_address_to_offset(tag)
                end = start + int(tag["count"]) - 1
                ranges.append((start, end, tag["name"]))

            ranges.sort(key=lambda x: (x[0], x[1]))
            for i in range(len(ranges)):
                a_start, a_end, a_name = ranges[i]
                for j in range(i + 1, len(ranges)):
                    b_start, b_end, b_name = ranges[j]
                    if b_start > a_end:
                        break
                    if a_start == b_start:
                        # Exact start duplicates are handled separately.
                        continue
                    overlaps.append(f"{tag_type}: {a_name} [{a_start}..{a_end}] overlaps {b_name} [{b_start}..{b_end}]")
        return overlaps

    def _stop_monitoring(self):
        """Stop real-time data monitoring."""
        self.monitoring_active = False
        self.monitoring_timer.stop()
        self.write_poll_timer.stop()
        
        # Reset monitoring manager state -- non-blocking: self.modbus stays alive across a
        # Stop Monitoring click, so an in-flight poll worker can just finish its current
        # tag in the background rather than needing to be waited on here.
        self.monitoring_manager.stop_poll_worker(wait=False)
        self.monitoring_manager.stop_write_poll_worker(wait=False)
        self.monitoring_manager._monitoring_poll_in_progress = False
        self.monitoring_manager._write_poll_in_progress = False
        self.monitoring_manager._link_poll.clear()
        self.monitoring_manager._cycle_links.clear()

        # Clear monitoring results when stopping
        self.monitoring_manager.clear_monitoring_results()

        # Update correct button references for Tags tab
        if hasattr(self, 'tag_start_monitoring_btn'):
            self.tag_start_monitoring_btn.setEnabled(True)
        if hasattr(self, 'tag_stop_monitoring_btn'):
            self.tag_stop_monitoring_btn.setEnabled(False)
        self._set_tag_editor_enabled(True)

        self._log("Stopped monitoring")

    def _set_tag_editor_enabled(self, enabled):
        """Lock the tag *configuration* columns while monitoring is active, without disabling
        the table itself -- the model's flags() drop editability for the configuration
        columns while self._tag_config_locked is set; column resize and Write Value edits
        keep working, exactly like before."""
        self._tag_config_locked = not enabled
        self._tag_model.refresh_all()
        self.add_tag_btn.setEnabled(enabled)
        self.remove_tag_btn.setEnabled(enabled and bool(self._get_selected_tag_rows()))
        if hasattr(self, 'tag_offset_checkbox'):
            self.tag_offset_checkbox.setEnabled(enabled)
        # Row drag-to-reorder is a configuration action too -- keep it disabled while the
        # poll loop is iterating rows by index, same as Add/Remove Tag.
        self._tag_row_drag_base_enabled = enabled
        self._apply_tag_row_drag_movable()

    def _apply_tag_row_drag_movable(self):
        """Row drag-to-reorder stays off whenever Tag Groups are in use or any bit rows are
        expanded, independent of monitoring state (see _move_tag_row) -- recomputed here so
        toggling bit rows takes effect immediately, not just on the next monitoring
        start/stop. `_set_tag_editor_enabled` is the only place that changes the base
        (poll-loop-safety) component; everything else just re-derives from it."""
        base_enabled = getattr(self, "_tag_row_drag_base_enabled", True)
        self.monitoring_tag_table.verticalHeader().setSectionsMovable(
            base_enabled and not self.tag_group_names and not self.monitoring_manager.expanded_bit_tags
        )

    def _restart_monitoring_timers(self, read_interval):
        tags = self._get_monitoring_tags()
        if any(tag["mode"] == "Read" for tag in tags):
            self.monitoring_timer.start(read_interval)
        if any(tag["mode"] == "Write" for tag in tags):
            self.write_poll_timer.start(1000)

    def _clear_monitoring_results(self):
        """Clear monitoring results table."""
        self.monitoring_manager.clear_monitoring_results()

    def _update_monitored_data(self):
        """Update monitored data in the table."""
        self.monitoring_manager.update_monitored_data()

    def _update_write_tag_values(self):
        """Poll write-mode tags at a fixed 1000ms interval for their current device values."""
        self.monitoring_manager.update_write_tag_values()

    def _format_monitoring_value(self, tag, value):
        if value is None:
            return "ERROR"

        if tag["type"] in ("Coil", "Discrete Input"):
            if isinstance(value, list):
                visible_values = value[: tag["count"]]
                if tag["count"] == 1 and visible_values:
                    return str(bool(visible_values[0]))
                return ", ".join(str(bool(v)) for v in visible_values)
            return str(bool(value))

        registers = value[: tag["count"]] if isinstance(value, list) else [value]
        value_format = (tag.get("format") or "U16").strip().upper()
        try:
            decoded = self._decode_register_values(registers, value_format)
        except Exception:
            decoded = registers

        if isinstance(decoded, list):
            if len(decoded) == 1:
                return str(decoded[0])
            return ", ".join(str(v) for v in decoded)
        return str(decoded)

    def _decode_register_values(self, registers, value_format):
        value_format = (value_format or "U16").strip().upper()
        base_format, swap_words, swap_bytes, bit_field = parse_value_format(value_format)
        registers = [int(register) & 0xFFFF for register in registers]
        if swap_bytes:
            registers = swap_register_bytes(registers)

        if base_format == "HEX":
            return [f"0x{register:04X}" for register in registers]

        if base_format == "S16":
            values = [register - 0x10000 if register & 0x8000 else register
                      for register in registers]
        elif base_format in ("U16", "BOOL"):
            if base_format == "BOOL":
                values = [format(register, "016b") for register in registers]
            else:
                values = list(registers)
        elif base_format in MULTI_WORD_FORMAT_WIDTHS:
            word_width = format_word_width(base_format)
            bit_width = word_width * 16
            if len(registers) % word_width != 0:
                raise ValueError(f"{value_format} requires register count to be a multiple of {word_width}")
            values = []
            for i in range(0, len(registers), word_width):
                words = registers[i:i + word_width]
                if swap_words:
                    words.reverse()
                raw_int = 0
                for word in words:
                    raw_int = (raw_int << 16) | word
                if base_format.startswith("U"):
                    values.append(raw_int)
                elif base_format.startswith("S"):
                    sign_bit = 1 << (bit_width - 1)
                    values.append(raw_int - (1 << bit_width) if raw_int & sign_bit else raw_int)
                else:
                    struct_fmt = ">f" if base_format == "F32" else ">d"
                    value = struct.unpack(struct_fmt, raw_int.to_bytes(word_width * 2, "big"))[0]
                    if base_format == "F32":
                        value = float(f"{value:.7g}")
                    values.append(value)
        else:
            values = list(registers)

        if bit_field is not None:
            offset, width = bit_field
            mask = (1 << width) - 1
            values = [(int(value) >> offset) & mask for value in values]
        return values

    def _check_connection(self):
        """True when at least one device is connected (each tag then uses its own
        device's link -- see _device_client)."""
        if self._any_device_connected():
            return True
        QMessageBox.warning(self, "Not Connected", "Connect a device first (Overview tab, or Connect All).")
        return False

    def _log(self, message):
        """Add message to the System Logs, color-coded by what kind of event it looks like
        (write, connect, error) so the right lines stand out at a glance in a busy log."""
        timestamp = time.strftime("[%H:%M:%S]")
        if hasattr(self, 'diagnostics_log_output'):
            scrollbar = self.diagnostics_log_output.verticalScrollBar()
            # Only follow new lines if the user was already at the bottom -- otherwise a
            # scroll-up to inspect something gets yanked back down on every new entry.
            was_at_bottom = scrollbar.value() >= scrollbar.maximum() - 2
            self.diagnostics_log_output.append(format_log_html(timestamp, message, self._theme_mode))
            if was_at_bottom:
                scrollbar.setValue(scrollbar.maximum())

    def _display_raw_data(self, title, data, elapsed_ms=None, function_info=None, error_category=None,
                           tx_bytes=None, rx_bytes=None, device=None):
        """Log one Modbus transaction to the Raw Data tab: what was requested, its raw
        value(s) in decimal and hex, whether it succeeded, how long it took, and (when the
        caller knows it) which function code was actually used.

        function_info is an optional (code, name) tuple -- callers that already know exactly
        what operation they performed (Address Table, Tags, Script) pass it explicitly rather
        than having it guessed back out of the free-form title string.

        error_category, tx_bytes and rx_bytes let a caller pass through already-captured
        ModbusClient state instead of this method reading self.modbus.last_error_category/
        last_tx_bytes/last_rx_bytes live -- needed by Tag Monitoring's poll workers
        specifically, since their reads happen on a background thread and a later tag's
        read can overwrite these shared attributes before this GUI-thread call runs for an
        earlier tag's result, misattributing one tag's wire bytes to a different tag's Raw
        Data row. Every other caller here reads synchronously right after its own blocking
        call, so the live read below is accurate for them -- tx_bytes/rx_bytes only fall
        back to it when a caller doesn't pass its own (plain None, not just falsy, so an
        explicitly-passed empty/failed capture isn't silently replaced by a stale live read).
        """
        timestamp = time.strftime('%H:%M:%S')
        function_code, _function_name = function_info if function_info else (None, None)
        if function_code is None:
            function_code = self._get_function_code_from_title(title)

        # Error/wire-byte fallbacks come from the client the request actually went through:
        # the named device's link, else the default device's.
        source = (self._device_view(device) if device else None) or self.modbus
        exception_code = getattr(source, 'last_exception_code', None) if data is None and source else None
        if error_category is None and data is None:
            error_category = getattr(source, 'last_error_category', None)

        # Update statistics (Show Statistics still breaks this down by function/exception code)
        self.advanced_diagnostics.update_request_stats(
            success=data is not None,
            response_time=elapsed_ms,
            function_code=function_code,
            exception_code=exception_code,
            error_category=error_category,
        )

        if hasattr(self, 'diagnostics_dialogs'):
            error_text = getattr(source, 'last_error', None) if data is None else None
            if tx_bytes is None:
                tx_bytes = getattr(source, 'last_tx_bytes', None)
            if rx_bytes is None:
                rx_bytes = getattr(source, 'last_rx_bytes', None)
            # Blank for a plain communications failure (timeout, no response) -- only a
            # device that actually replied with a Modbus exception code gets one, so the
            # Raw Data tab's Exception column distinguishes "the device refused this" from
            # "nothing answered at all" instead of lumping both under the same Failed status.
            exception_text = ""
            exception_tooltip = ""
            if exception_code is not None:
                exception_text = self.advanced_diagnostics.get_exception_code_description(exception_code)
                exception_tooltip = self._format_exception_tooltip(exception_code)
            self.diagnostics_dialogs.add_raw_data_row(
                timestamp, title, data, elapsed_ms, error_text, tx_bytes, rx_bytes, exception_text,
                exception_tooltip,
                # Tags pass their own device; everything else (Address Table, Script...)
                # goes through the active device.
                device=device if device is not None else getattr(self, "active_device", ""),
            )

    def _format_exception_tooltip(self, exception_code):
        """Plain-English name/meaning/possible-causes explainer for a Modbus exception
        code, shown as a tooltip on the Raw Data tab's Exception column -- so a device
        refusing a request (e.g. 0x02 Illegal Data Address) points straight at likely
        fixes instead of just a name someone has to go look up."""
        details = self.advanced_diagnostics.get_exception_code_details(exception_code)
        lines = [f"{details['name']} (0x{exception_code:02X})", "", details["meaning"]]
        if details["causes"]:
            lines.append("")
            lines.append("Possible causes:")
            lines.extend(f"• {cause}" for cause in details["causes"])
        return "\n".join(lines)
    
    def _get_function_code_from_title(self, title):
        """Extract function code from title for statistics."""
        # Simple mapping based on title content
        if "Address[" in title or "Tag[" in title:
            return 0x03  # Default to Read Holding Registers
        return 0x01  # Default to Read Coils
    
    def _load_settings(self):
        """Load user settings and preferences."""
        # Load connection history from a simple file
        try:
            history_file = app_data_dir() / "connection_history.txt"
            if history_file.exists():
                with open(history_file, 'r') as f:
                    self.connection_history = [line.strip() for line in f.readlines() if line.strip()][:10]
        except Exception:
            pass

    def _save_settings(self):
        """Save user settings and preferences."""
        try:
            config_dir = app_data_dir()
            config_dir.mkdir(parents=True, exist_ok=True)
            history_file = config_dir / "connection_history.txt"
            with open(history_file, 'w') as f:
                for connection in self.connection_history[:10]:  # Save last 10
                    f.write(f"{connection}\n")
        except Exception:
            pass

    # Menu action handlers
    def _new_session(self):
        """Start a new session."""
        if self.monitoring_active:
            self._stop_monitoring()
        if self._connected_devices or self.link_pool.links:
            self._disconnect()
        self._clear_monitoring_results()
        # Clear logs if they exist
        if hasattr(self, 'log_output'):
            self.log_output.clear()
        if hasattr(self, 'data_output'):
            self.data_output.clear()
        # Clear diagnostics logs if they exist
        if hasattr(self, 'diagnostics_log_output'):
            self.diagnostics_log_output.clear()
        if hasattr(self, 'diagnostics_data_output'):
            self.diagnostics_data_output.clear()
        self._log("New session started")

    def _new_connection_window(self):
        """Open another, fully independent connection window (its own connection, tags, trend, server)."""
        new_window = ModbusGUI()
        new_window.show()
        ModbusGUI._open_windows.append(new_window)

    SESSION_FILE_VERSION = 1

    def _build_address_table_data(self):
        """Address Table's current range config as a plain dict -- shared by Save
        Session and Device Profiles so the two can never drift out of sync."""
        at = self.address_table_widget
        return {
            "function": at.function_combo.currentText(),
            "start_address": at.address_input.value(),
            "count": at.count_input.value(),
            "one_based": at.range_is_one_based,
        }

    def _apply_address_table_data(self, at_data):
        """Reverse of _build_address_table_data. Shared by Load Session and Device
        Profiles. Order matters: one-based toggles the Address spinbox's own min/max
        range, and function affects whether Count is editable at all -- both need to
        land before start_address/count are set, or they can get clamped/ignored."""
        if not at_data:
            return
        at = self.address_table_widget
        if "one_based" in at_data:
            at.offset_checkbox.setChecked(not at_data["one_based"])
        if "function" in at_data:
            at.function_combo.setCurrentText(at_data["function"])
        if "start_address" in at_data:
            at.address_input.setValue(at_data["start_address"])
        if "count" in at_data:
            at.count_input.setValue(at_data["count"])

    def _build_session_data(self):
        """Bundle everything needed to reproduce this session in a fresh window: connection
        settings, the Tags list (+ scaling), Address Table's current range config, and any
        write bounds set on the live connection. Previously only Tags round-tripped at all
        (via their own separate CSV export/import) -- connection settings, Address Table
        config, and write bounds never traveled together with them."""
        return {
            "version": self.SESSION_FILE_VERSION,
            "connection": {
                "mode": self.connection_mode,
                "ip": self.target_ip,
                "port": self.target_port,
                "unit": self.target_unit_id,
                "serial_port": self.serial_port,
                "baudrate": self.baudrate,
                "parity": self.parity,
                "stopbits": self.stopbits,
                "bytesize": self.bytesize,
                "serial_framer": self.serial_framer,
                "tcp_framer": self.tcp_framer,
                "fast_lan_mode": self.fast_lan_mode,
                "interface_ip": self.interface_ip,
            },
            "devices": [dict(d) for d in self.tag_devices],
            "tags": self._build_tag_export_rows(),
            "trend": self.trend_widget.to_data() if hasattr(self, "trend_widget") else None,
            "address_table": self._build_address_table_data(),
            # Write bounds now live in each device record ("devices" above); this flat list
            # is only kept for older versions reading a newer session.
            "write_bounds": (
                [[int(offset), bound[0], bound[1]]
                 for offset, bound in ((self.tag_devices[0].get("write_bounds") or {})
                                       if self.tag_devices else {}).items()]
            ),
        }

    def _apply_session_data(self, data):
        """Reverse of _build_session_data. Connection settings are only copied onto the
        live attributes _connect() reads -- Load Session deliberately does not itself
        connect, the same way applying a Recent Connections entry doesn't, so an
        accidental load can't reach real equipment on its own."""
        # A session replaces the device list -- close every link first.
        if self._connected_devices:
            self._disconnect()
        connection = data.get("connection") or {}
        session_conn = normalize_connection(connection) if connection else self._legacy_connection()
        self.tag_devices = []
        self._tag_device_filter = None
        # Each saved device keeps its own connection; devices from sessions saved before
        # per-device connections existed (and the "connection unit" tags of those) all
        # get the session's connection.
        for saved in (data.get("devices") or []):
            if isinstance(saved, dict):
                self._add_device_record(saved, default_connection=session_conn)
        # Old-format tags with no Device column need somewhere to land -- unlike a
        # modern session genuinely saved with zero devices (and zero/already-tagged
        # tags), which stays empty rather than being resurrected.
        if any(not (r.get("Device") or "").strip() for r in (data.get("tags") or [])):
            unit = connection.get("unit", self.target_unit_id) if connection else self.target_unit_id
            if not any(d["unit"] == int(unit) and d["connection"] == session_conn for d in self.tag_devices):
                name, n = "Device 1", 2
                while self._device(name):
                    name, n = f"Device {n}", n + 1
                self.tag_devices.insert(0, {"name": name, "unit": int(unit), "connection": session_conn})
        self.active_device = self.tag_devices[0]["name"] if self.tag_devices else None
        self._sync_active_device()
        tags = data.get("tags")
        if tags is not None:
            self._apply_imported_tag_rows(tags)
        self._refresh_tag_device_ui()

        self._apply_address_table_data(data.get("address_table"))
        if data.get("trend") and hasattr(self, "trend_widget"):
            self.trend_widget.apply_data(data["trend"])

        # Bounds come back inside each device record; an older session's flat list (before
        # devices existed) belongs to its single device, now the first one.
        legacy = data.get("write_bounds") or []
        if legacy and self.tag_devices and not any(d.get("write_bounds") for d in (data.get("devices") or [])):
            first = self.tag_devices[0]
            first["write_bounds"] = {str(int(a)): [mn, mx] for a, mn, mx in legacy}
            self._save_devices()

    def _save_session(self):
        """Save connection settings, Tags, Address Table range, and any live write bounds
        together in one file."""
        from PySide6.QtWidgets import QFileDialog

        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Session", f"session_{time.strftime('%Y%m%d_%H%M%S')}.mlsession",
            "ModbusLens Session (*.mlsession)",
        )
        if not file_path:
            return
        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(self._build_session_data(), f, indent=2)
        except OSError as e:
            QMessageBox.critical(self, "Save Session Failed", f"Could not write session file: {e}")
            return
        self._log(f"Saved session to {file_path}")
        QMessageBox.information(self, "Save Session", "Session saved successfully!")

    def _load_session(self):
        """Load a saved session."""
        from PySide6.QtWidgets import QFileDialog

        file_path, _ = QFileDialog.getOpenFileName(self, "Load Session", "", "ModbusLens Session (*.mlsession)")
        if not file_path:
            return
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            QMessageBox.critical(self, "Load Session Failed", f"Could not read session file: {e}")
            return
        if not isinstance(data, dict) or "version" not in data:
            QMessageBox.warning(self, "Invalid Session File", "This doesn't look like a ModbusLens session file.")
            return
        devices = data.get("devices") or []
        tags = data.get("tags") or []
        if (not isinstance(devices, list) or not all(isinstance(device, dict) for device in devices)
                or not isinstance(tags, list) or not all(isinstance(tag, dict) for tag in tags)):
            QMessageBox.critical(
                self, "Load Session Failed",
                "Could not apply session file: 'devices' and 'tags' must be lists of objects.",
            )
            return

        previous_data = self._build_session_data()
        try:
            self._apply_session_data(data)
        except Exception as e:
            try:
                self._apply_session_data(previous_data)
            except Exception as rollback_error:
                QMessageBox.critical(
                    self, "Load Session Failed",
                    f"Could not apply session file: {e}\n\n"
                    f"The previous session could not be restored: {rollback_error}",
                )
            else:
                QMessageBox.critical(
                    self, "Load Session Failed",
                    f"Could not apply session file: {e}\n\n"
                    "The previous session settings were restored.",
                )
            return
        self._log(f"Loaded session from {file_path}")
        QMessageBox.information(
            self, "Load Session",
            "Session loaded: devices, Tags, and Address Table range have been applied.\n\n"
            "Connect the devices to start working with them."
        )

    def _show_ip_config(self):
        """Show a small ipconfig-style dialog listing this machine's network adapters."""
        if psutil is None:
            QMessageBox.warning(self, "IP Configuration", "psutil is not available, so adapter information can't be read.")
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("IP Configuration")
        dialog.resize(560, 320)
        layout = QVBoxLayout(dialog)

        table = QTableWidget()
        table.setColumnCount(4)
        table.setHorizontalHeaderLabels(["Adapter", "IP Address", "Subnet Mask", "Status"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setAlternatingRowColors(True)
        table.setStyleSheet(f"""
            QTableWidget {{
                background-color: {self._c["surface"]};
                color: {self._c["text"]};
                gridline-color: {self._c["pressed"]};
                border: 1px solid {self._c["border"]};
            }}
            QHeaderView::section {{
                background-color: {self._c["header_bg"]};
                color: {self._c["text"]};
                border: 1px solid {self._c["border"]};
                padding: 6px;
                font-weight: bold;
            }}
        """)

        rows = []
        try:
            interface_stats = psutil.net_if_stats()
            for name, addresses in psutil.net_if_addrs().items():
                stats = interface_stats.get(name)
                status = "Up" if stats and stats.isup else "Down"
                for addr in addresses:
                    if addr.family == socket.AF_INET:
                        rows.append((name, addr.address, addr.netmask or "-", status))
        except Exception as e:
            self._log(f"IP Configuration error: {e}")

        table.setRowCount(len(rows))
        for row, (name, ip_address, subnet_mask, status) in enumerate(rows):
            table.setItem(row, 0, QTableWidgetItem(name))
            table.setItem(row, 1, QTableWidgetItem(ip_address))
            table.setItem(row, 2, QTableWidgetItem(subnet_mask))
            table.setItem(row, 3, QTableWidgetItem(status))

        layout.addWidget(table)

        button_row = QHBoxLayout()
        button_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setStyleSheet(self._get_button_style())
        close_btn.clicked.connect(dialog.accept)
        button_row.addWidget(close_btn)
        layout.addLayout(button_row)

        dialog.exec()

    def _network_diagnostics(self):
        """Show network diagnostics."""
        self.network_diagnostics.show_diagnostics(self.target_ip, self.target_port, self.target_unit_id)

    def _serial_discovery(self, initial_port=None):
        """Show the Serial Discovery dialog, optionally pre-filled with a COM port."""
        self.serial_discovery.show_discovery(initial_port or self.serial_port)

    def _find_devices(self, initial_mode=None):
        """Show the unified Find Devices dialog (TCP scan + serial sweep, one shared
        results table), pre-filled with whichever transport is currently active."""
        mode = initial_mode or getattr(self, "connection_mode", "tcp")
        self.find_devices.show_dialog(
            initial_ip=self.target_ip, initial_port=self.target_port,
            initial_com_port=self.serial_port, initial_mode=mode,
        )

    def _show_diagnostic_functions(self):
        """Show the FC07/08/11/12/17/20/21/22/24/43 diagnostic functions dialog."""
        dialog = DiagnosticFunctionsDialog(self)
        dialog.exec()

    def _show_data_decoder(self):
        """Show the standalone hex decoder -- modeless (not .exec()), unlike every other
        dialog here, since it needs no live connection and is meant to stay open
        alongside the Raw Data tab or an external datasheet while working, not block the
        main window. Reuses a single instance across repeat menu clicks instead of piling
        up duplicate windows."""
        if getattr(self, '_data_decoder_dialog', None) is None:
            self._data_decoder_dialog = DataDecoderDialog(self, self)
        self._data_decoder_dialog.show()
        self._data_decoder_dialog.raise_()
        self._data_decoder_dialog.activateWindow()

    def _show_documentation(self):
        """Show the Help documentation."""
        dialog = DocumentationDialog(self)
        dialog.exec()

    def _show_about(self):
        """Show about dialog, with a second tab that checks GitHub for a newer release."""
        version = QApplication.applicationVersion()
        dialog = AboutDialog(version, self)
        dialog.exec()

    def _show_safety_warning_again(self):
        """The startup safety warning's "don't show again" had no in-app way back --
        someone testing against a simulator who checked it gets no warning months later
        against the live VFD. This is that way back: re-shows the actual dialog right now
        (a live re-confirmation, not just a settings toggle) and persists whatever the
        checkbox ends up at for future launches. Unlike the startup gate, clicking "Exit"
        here just closes the reminder -- it must not quit the whole running app, since the
        user is already using it and didn't ask to leave."""
        dialog = SafetyWarningDialog(self, colors=self._colors())
        dialog.exec()
        dialog.save_preference()
        if dialog.dont_show_again.isChecked():
            self._log("Safety warning: will stay hidden on next launch")
        else:
            self._log("Safety warning: will show again on next launch")

    def closeEvent(self, event):
        """Handle application close event."""
        self._save_workspace()
        # Stop any in-progress scan before touching the connection it's using --
        # _disconnect() below now does this too, but do it explicitly first so a hang
        # in the worker thread doesn't leave the connection torn down under it.
        if hasattr(self, 'register_scanner_widget'):
            self.register_scanner_widget.stop_all_scans()
        if hasattr(self, 'serial_discovery'):
            self.serial_discovery.stop_all_scans()
        if self.monitoring_active:
            self._stop_monitoring()
        if self._connected_devices or self.link_pool.links:
            self._disconnect()
        if hasattr(self, 'server_widget') and self.server_widget.running:
            self.server_widget._stop_server()
        if hasattr(self, 'trend_widget') and self.trend_widget._detach_window is not None:
            self.trend_widget._redock()
        if self in ModbusGUI._open_windows:
            ModbusGUI._open_windows.remove(self)
        self._save_settings()
        event.accept()
 

class SafetyWarningDialog(QDialog):
    def __init__(self, parent=None, colors=None):
        super().__init__(parent)
        self._c = colors or theme.LIGHT
        self.setWindowTitle("Safety Warning")
        self.setModal(True)
        self.setMinimumWidth(680)

        # No close button. Also blocks the usual close shortcuts by ignoring closeEvent.
        self.setWindowFlags(Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        title = QLabel("WARNING: Live Machine Risk")
        title.setWordWrap(True)
        title.setStyleSheet(f"font-weight: bold; font-size: 14px; color: {self._c['danger']};")
        layout.addWidget(title)

        body = QLabel(
            "This tool can READ and WRITE Modbus values. On live equipment, incorrect writes can cause unintended "
            "motion or process changes.\n\n"
            "Common risks:\n"
            "- Unexpected starts/stops or actuator movement\n"
            "- Changing speeds, setpoints, valves, or outputs\n"
            "- Bypassing interlocks/safety logic by writing the wrong coil/register\n"
            "- Equipment damage or unplanned downtime\n"
            "- Serious injury or death\n\n"
            "Use only if you understand the device register map and have authorization. Prefer testing on a "
            "simulator or isolated network. If you are not sure, exit now."
        )
        body.setWordWrap(True)
        body.setStyleSheet(f"color: {self._c['heading']};")
        layout.addWidget(body)

        # Add "Don't show again" checkbox
        self.dont_show_again = QCheckBox("Don't show this warning again")
        self.dont_show_again.setStyleSheet(f"color: {self._c['heading']};")
        layout.addWidget(self.dont_show_again)

        buttons = QHBoxLayout()
        buttons.addStretch()

        exit_btn = QPushButton("Exit")
        exit_btn.setStyleSheet(self._button_style(danger=True))
        exit_btn.clicked.connect(self.reject)
        # Explicit safe default: a reflexive Enter at dialog-open should back out, not
        # proceed into a live-write tool's warning -- not left to Qt's implicit focus order.
        exit_btn.setDefault(True)
        exit_btn.setFocus()
        buttons.addWidget(exit_btn)

        understand_btn = QPushButton("I Understand")
        understand_btn.setStyleSheet(self._button_style(primary=True))
        understand_btn.clicked.connect(self.accept)
        buttons.addWidget(understand_btn)

        layout.addLayout(buttons)

    def closeEvent(self, event):
        event.ignore()

    def should_show_again(self):
        """Check if the warning should be shown based on user preference."""
        from PySide6.QtCore import QSettings
        settings = QSettings("ModbusLens", "ModbusLens")
        return not settings.value("hide_safety_warning", False, type=bool)

    def save_preference(self):
        """Save the user's checkbox choice either way. Previously this only ever wrote
        True when checked, with no code path that ever wrote it back to False -- so once
        "don't show again" was checked once, there was no way back short of editing
        QSettings by hand. Writing the checkbox's actual current state unconditionally
        fixes that for every caller, including the "Show Safety Warning Again" menu
        action below."""
        from PySide6.QtCore import QSettings
        settings = QSettings("ModbusLens", "ModbusLens")
        settings.setValue("hide_safety_warning", self.dont_show_again.isChecked())

    @staticmethod
    def _button_style(primary: bool = False, danger: bool = False) -> str:
        if danger:
            base = "#F44336"
            hover = "#E53935"
            text = "#FFFFFF"
        elif primary:
            base = "#007ACC"
            hover = "#0066AA"
            text = "#FFFFFF"
        else:
            base = "#E0E0E0"
            hover = "#D5D5D5"
            text = "#000000"

        return f"""
            QPushButton {{
                background-color: {base};
                color: {text};
                border: 1px solid #B0B0B0;
                                padding: 10px 18px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {hover};
            }}
            QPushButton:pressed {{
                background-color: {base};
            }}
            QPushButton:disabled {{
                background-color: #F0F0F0;
                color: #999999;
                border: 1px solid #C8C8C8;
            }}
        """


class AlarmConfigDialog(QDialog):
    """Configure a High/Low (or ON/OFF) alarm threshold for one Tags row."""

    def __init__(self, tag, existing_alarm, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Configure Alarm - {tag['name']}")
        existing_alarm = existing_alarm or {}
        self.is_bool_like = tag["type"] in ("Coil", "Discrete Input") or (tag.get("format") or "").strip().upper() == "BOOL"

        layout = QVBoxLayout(self)

        self.enable_checkbox = QCheckBox("Enable Alarm")
        self.enable_checkbox.setChecked(existing_alarm.get("enabled", False))
        layout.addWidget(self.enable_checkbox)

        if self.is_bool_like:
            state_row = QHBoxLayout()
            state_row.addWidget(QLabel("Alarm when value is:"))
            self.state_combo = QComboBox()
            self.state_combo.addItems(["ON / True", "OFF / False"])
            self.state_combo.setCurrentIndex(0 if existing_alarm.get("bool_state", True) else 1)
            state_row.addWidget(self.state_combo)
            theme.apply_dropdown_delegate(self.state_combo, getattr(parent, "_theme_mode", "light"))
            layout.addLayout(state_row)
        else:
            high_row = QHBoxLayout()
            self.high_enable = QCheckBox("High Limit:")
            self.high_enable.setChecked(existing_alarm.get("high_enabled", False))
            high_row.addWidget(self.high_enable)
            self.high_spin = QDoubleSpinBox()
            self.high_spin.setRange(-1e9, 1e9)
            self.high_spin.setValue(existing_alarm.get("high", 0.0))
            high_row.addWidget(self.high_spin)
            layout.addLayout(high_row)

            low_row = QHBoxLayout()
            self.low_enable = QCheckBox("Low Limit:")
            self.low_enable.setChecked(existing_alarm.get("low_enabled", False))
            low_row.addWidget(self.low_enable)
            self.low_spin = QDoubleSpinBox()
            self.low_spin.setRange(-1e9, 1e9)
            self.low_spin.setValue(existing_alarm.get("low", 0.0))
            low_row.addWidget(self.low_spin)
            layout.addLayout(low_row)

        button_row = QHBoxLayout()
        button_row.addStretch()
        ok_btn = QPushButton("OK")
        ok_btn.clicked.connect(self.accept)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(ok_btn)
        button_row.addWidget(cancel_btn)
        layout.addLayout(button_row)

    def values(self):
        result = {"enabled": self.enable_checkbox.isChecked()}
        if self.is_bool_like:
            result["bool_state"] = self.state_combo.currentIndex() == 0
        else:
            result["high_enabled"] = self.high_enable.isChecked()
            result["high"] = self.high_spin.value()
            result["low_enabled"] = self.low_enable.isChecked()
            result["low"] = self.low_spin.value()
        return result


class ScalingConfigDialog(QDialog):
    """Configure engineering-unit scaling for one Tags row -- either a linear transform
    (raw min/max -> scaled min/max, e.g. raw ADC counts 0-4095 -> 0-100 PSI) or a simple
    multiply-by-constant transform (e.g. raw 151 -> 15.1 via a factor of 0.1)."""

    def __init__(self, existing_scaling, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Configure Engineering Scaling")
        existing_scaling = existing_scaling or {}
        is_multiply = existing_scaling.get("mode") == "multiply"

        layout = QVBoxLayout(self)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Scaling mode:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["Linear (Min/Max)", "Multiply by Constant"])
        self.mode_combo.setCurrentIndex(1 if is_multiply else 0)
        self.mode_combo.currentIndexChanged.connect(self._update_mode_visibility)
        mode_row.addWidget(self.mode_combo)
        layout.addLayout(mode_row)

        self.linear_group = QWidget()
        linear_layout = QVBoxLayout(self.linear_group)
        linear_layout.setContentsMargins(0, 0, 0, 0)

        raw_row = QHBoxLayout()
        raw_row.addWidget(QLabel("Raw Min:"))
        self.raw_min_spin = QDoubleSpinBox()
        self.raw_min_spin.setRange(-1e9, 1e9)
        self.raw_min_spin.setValue(existing_scaling.get("raw_min", 0.0))
        raw_row.addWidget(self.raw_min_spin)
        raw_row.addWidget(QLabel("Raw Max:"))
        self.raw_max_spin = QDoubleSpinBox()
        self.raw_max_spin.setRange(-1e9, 1e9)
        self.raw_max_spin.setValue(existing_scaling.get("raw_max", 4095.0))
        raw_row.addWidget(self.raw_max_spin)
        linear_layout.addLayout(raw_row)

        scaled_row = QHBoxLayout()
        scaled_row.addWidget(QLabel("Scaled Min:"))
        self.scaled_min_spin = QDoubleSpinBox()
        self.scaled_min_spin.setRange(-1e9, 1e9)
        self.scaled_min_spin.setValue(existing_scaling.get("scaled_min", 0.0))
        scaled_row.addWidget(self.scaled_min_spin)
        scaled_row.addWidget(QLabel("Scaled Max:"))
        self.scaled_max_spin = QDoubleSpinBox()
        self.scaled_max_spin.setRange(-1e9, 1e9)
        self.scaled_max_spin.setValue(existing_scaling.get("scaled_max", 100.0))
        scaled_row.addWidget(self.scaled_max_spin)
        linear_layout.addLayout(scaled_row)
        layout.addWidget(self.linear_group)

        self.multiply_group = QWidget()
        multiply_layout = QHBoxLayout(self.multiply_group)
        multiply_layout.setContentsMargins(0, 0, 0, 0)
        multiply_layout.addWidget(QLabel("Multiply raw value by:"))
        self.factor_spin = QDoubleSpinBox()
        self.factor_spin.setRange(-1e9, 1e9)
        self.factor_spin.setDecimals(6)
        self.factor_spin.setValue(existing_scaling.get("factor", 0.1))
        multiply_layout.addWidget(self.factor_spin)
        multiply_layout.addWidget(QLabel("(e.g. 0.1 turns raw 151 into 15.1)"))
        layout.addWidget(self.multiply_group)

        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Store scaled value as:"))
        self.value_type_combo = QComboBox()
        self.value_type_combo.addItems(["Real", "Integer"])
        self.value_type_combo.setCurrentText(existing_scaling.get("value_type", "Real"))
        type_row.addWidget(self.value_type_combo)
        layout.addLayout(type_row)

        scale_factor_row = QHBoxLayout()
        scale_factor_row.addWidget(QLabel("Scale factor tag (optional):"))
        self.scale_factor_input = QLineEdit(str(existing_scaling.get("scale_factor", "")))
        self.scale_factor_input.setPlaceholderText("e.g. W_SF; engineering value uses raw × 10^exponent")
        self.scale_factor_input.setToolTip(
            "Optional name of another tag on the same device whose integer value is the power-of-ten exponent."
        )
        scale_factor_row.addWidget(self.scale_factor_input)
        layout.addLayout(scale_factor_row)

        # Explicit item-paint delegate so popup text stays theme-colored.
        for combo in (self.mode_combo, self.value_type_combo):
            theme.apply_dropdown_delegate(combo, getattr(parent, "_theme_mode", "light"))

        button_row = QHBoxLayout()
        button_row.addStretch()
        ok_btn = QPushButton("OK")
        ok_btn.clicked.connect(self._on_ok)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        button_row.addWidget(ok_btn)
        button_row.addWidget(cancel_btn)
        layout.addLayout(button_row)

        self._update_mode_visibility()

    def _update_mode_visibility(self):
        is_multiply = self.mode_combo.currentIndex() == 1
        self.linear_group.setVisible(not is_multiply)
        self.multiply_group.setVisible(is_multiply)

    def _on_ok(self):
        if self.mode_combo.currentIndex() == 1:
            if self.factor_spin.value() == 0:
                QMessageBox.warning(self, "Invalid Factor", "Multiply factor can't be zero.")
                return
        elif self.raw_min_spin.value() == self.raw_max_spin.value():
            QMessageBox.warning(self, "Invalid Range", "Raw Min and Raw Max can't be equal.")
            return
        self.accept()

    def values(self):
        if self.mode_combo.currentIndex() == 1:
            result = {
                "enabled": True,
                "mode": "multiply",
                "factor": self.factor_spin.value(),
                "value_type": self.value_type_combo.currentText(),
            }
        else:
            result = {
                "enabled": True,
                "mode": "linear",
                "raw_min": self.raw_min_spin.value(),
                "raw_max": self.raw_max_spin.value(),
                "scaled_min": self.scaled_min_spin.value(),
                "scaled_max": self.scaled_max_spin.value(),
                "value_type": self.value_type_combo.currentText(),
            }
        scale_factor = self.scale_factor_input.text().strip()
        if scale_factor:
            result["scale_factor"] = scale_factor
        return result


class BitViewDialog(QDialog):
    """Live, per-bit breakdown of one Holding/Input Register tag's raw value -- each bit
    shown on its own named line (bit index, an editable name, and its current 0/1 state),
    the way an individual register can be named as its own tag. Built for VFD-style
    control/status words (a single INT or DINT packing several independent booleans --
    running, ready-to-energize, fault, at-speed, auto/manual mode, etc.), per user
    feedback (u/automater on reddit; see notes.md).

    Non-modal (show(), not exec()) and left open while the user works elsewhere: it
    redraws its Value column from MonitoringManager.tag_last_raw on a short timer instead
    of needing every poll result pushed to it individually, so it just tracks whatever Tag
    Monitoring's own poll cycle last read for this row. Bit names are emitted via
    names_changed as they're edited, so the caller (ModbusGUI._open_tag_bit_view) can
    persist them into tag_bits immediately rather than waiting for the dialog to close."""

    names_changed = Signal(dict)  # {bit index (str) -> name}, current full set

    REFRESH_MS = 300

    def __init__(self, tag, bit_names, monitoring_manager, parent=None):
        super().__init__(parent)
        self.tag = tag
        self.row = tag["row"]
        self.monitoring_manager = monitoring_manager
        self.bit_names = dict(bit_names or {})
        self._last_raw = None
        self._updating = False

        value_format = tag.get("format") or "U16"
        self.bit_width = format_word_width(value_format) * 16

        self.setWindowTitle(f"Bit View - {tag['name']}")
        self.setMinimumSize(340, 420)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"{tag['name']}  ({tag['type']}, {value_format})\n"
            "Name each bit below -- values update live while Tags monitoring is running."
        ))

        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Bit", "Name", "Value"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setRowCount(self.bit_width)
        self.table.setEditTriggers(QTableWidget.DoubleClicked | QTableWidget.EditKeyPressed)

        self._value_items = []
        try:
            self._updating = True
            for bit in range(self.bit_width):
                bit_item = QTableWidgetItem(str(bit))
                bit_item.setFlags(bit_item.flags() & ~Qt.ItemIsEditable)
                self.table.setItem(bit, 0, bit_item)

                name_item = QTableWidgetItem(self.bit_names.get(str(bit), ""))
                name_item.setToolTip("e.g. Running, Ready, Fault, At Speed, Auto/Manual...")
                self.table.setItem(bit, 1, name_item)

                value_item = QTableWidgetItem("-")
                value_item.setFlags(value_item.flags() & ~Qt.ItemIsEditable)
                value_item.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(bit, 2, value_item)
                self._value_items.append(value_item)
        finally:
            self._updating = False

        self.table.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.table)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_values)
        self._timer.start(self.REFRESH_MS)
        self._refresh_values()

    def _on_item_changed(self, item):
        if self._updating or item.column() != 1:
            return
        bit = item.row()
        name = item.text().strip()
        if name:
            self.bit_names[str(bit)] = name
        else:
            self.bit_names.pop(str(bit), None)
        self.names_changed.emit(dict(self.bit_names))

    def _refresh_values(self):
        raw_registers = self.monitoring_manager.tag_last_raw.get(self.row)
        if raw_registers is None or raw_registers == self._last_raw:
            return  # no tag polled yet, or nothing new since the last tick
        self._last_raw = raw_registers

        raw_uint, _ = raw_bit_pattern(raw_registers, self.tag.get("format") or "U16")
        on_color = QColor("#2E7D32")
        off_color = QColor(0, 0, 0, 0)
        for bit, item in enumerate(self._value_items):
            is_set = bool((raw_uint >> bit) & 1)
            item.setText("1" if is_set else "0")
            item.setBackground(on_color if is_set else off_color)

    def closeEvent(self, event):
        self._timer.stop()
        super().closeEvent(event)


class ConnectionSettingsDialog(QDialog):
    """Dialog for advanced Modbus connection configuration (TCP or serial/RTU)."""

    SERIAL_PORTS_HINT = ["COM1", "COM2", "COM3", "COM4"]
    BAUD_RATES = [1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200]
    PARITIES = [("None", "N"), ("Even", "E"), ("Odd", "O")]
    STOP_BITS = [1, 2]
    BYTE_SIZES = [7, 8]

    def __init__(self, parent, history, current, serial_overrides=None, tcp_overrides=None):
        super().__init__(parent)
        device = getattr(parent, "active_device", None)  # the device being edited (see _show_connection_settings)
        self.setWindowTitle(f"Connection Settings - {device}" if device else "Connection Settings")
        self.setMinimumWidth(450)
        self.history = history[:]
        # Set by _open_find_devices() -- the caller checks this after exec() to decide
        # whether to open Find Devices, pre-selected to whichever transport was active
        # here, once this dialog has closed.
        self.find_devices_requested_mode = None

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setSizeConstraint(QVBoxLayout.SetFixedSize)

        # 0. Connection type
        mode_group = QGroupBox("Connection Type")
        mode_layout = QHBoxLayout(mode_group)
        self.tcp_radio = QRadioButton("Modbus TCP")
        self.serial_radio = QRadioButton("Modbus Serial (RTU/ASCII)")
        (self.serial_radio if current.connection_mode == "serial" else self.tcp_radio).setChecked(True)
        self.tcp_radio.toggled.connect(self._update_mode_visibility)
        mode_layout.addWidget(self.tcp_radio)
        mode_layout.addWidget(self.serial_radio)
        layout.addWidget(mode_group)

        # 1. TCP configuration
        self.tcp_group = QGroupBox("Target Device (TCP)")
        grid = QGridLayout(self.tcp_group)
        grid.setSpacing(10)

        grid.addWidget(QLabel("IP Address:"), 0, 0)
        self.ip_input = QLineEdit(current.target_ip)
        self.ip_input.setStyleSheet(parent._get_input_style())
        grid.addWidget(self.ip_input, 0, 1)

        grid.addWidget(QLabel("Port:"), 1, 0)
        self.port_input = QSpinBox()
        self.port_input.setRange(1, 65535)
        self.port_input.setValue(current.target_port)
        self.port_input.setStyleSheet(parent._get_input_style())
        grid.addWidget(self.port_input, 1, 1)

        grid.addWidget(QLabel("Unit ID:"), 2, 0)
        self.unit_input = self._make_unit_input(parent, current.target_unit_id)
        grid.addWidget(self.unit_input, 2, 1)

        self.fast_lan_checkbox = QCheckBox("Fast LAN Mode (200ms timeout, no retries)")
        self.fast_lan_checkbox.setToolTip(
            "For a local network where a timeout means the device is actually gone, not "
            "just slow. Polling also skips straight to a quick reachability check instead "
            "of retrying every tag when the device drops off."
        )
        self.fast_lan_checkbox.setChecked(getattr(current, "fast_lan_mode", False))
        grid.addWidget(self.fast_lan_checkbox, 3, 0, 1, 2)

        net_scan_btn = QPushButton("Find Devices...")
        net_scan_btn.clicked.connect(self._open_find_devices)
        net_scan_btn.setToolTip("Scan the local network for Modbus devices, verify they speak Modbus, and identify them.")
        grid.addWidget(net_scan_btn, 4, 0, 1, 2)

        grid.addWidget(QLabel("Framing:"), 5, 0)
        self.tcp_framer_combo = QComboBox()
        self.tcp_framer_combo.setStyleSheet(parent._get_input_style())
        self.tcp_framer_combo.addItem("Modbus TCP (standard)", "socket")
        self.tcp_framer_combo.addItem("RTU over TCP (transparent serial-to-Ethernet gateway)", "rtu")
        self.tcp_framer_combo.setToolTip(
            "Use \"RTU over TCP\" for serial-to-Ethernet converters (e.g. Waveshare RS485-TO-ETH)\n"
            "running in transparent/passthrough mode, which tunnel raw RTU frames (with CRC16)\n"
            "over a plain TCP socket instead of translating them to real Modbus TCP framing."
        )
        tcp_framer_index = 1 if getattr(current, "tcp_framer", "socket") == "rtu" else 0
        self.tcp_framer_combo.setCurrentIndex(tcp_framer_index)
        grid.addWidget(self.tcp_framer_combo, 5, 1)

        layout.addWidget(self.tcp_group)

        # 2. Network interface (TCP only)
        self.iface_group = QGroupBox("Network Interface")
        iface_layout = QHBoxLayout(self.iface_group)
        self.iface_combo = QComboBox()
        self.iface_combo.setStyleSheet(parent._get_input_style())

        # "Auto" (data=None) keeps today's behavior -- the OS picks the outgoing route --
        # since actually binding to a NIC is a deliberate opt-in, not a default every
        # existing connection should suddenly start doing.
        self.iface_combo.addItem("Auto (let OS choose route)", None)
        try:
            from network.network_diagnostics import get_network_interfaces
            interfaces = get_network_interfaces()
            for i in interfaces:
                self.iface_combo.addItem(i['display_name'], i['ipv4'])
        except Exception:
            pass

        current_iface_ip = getattr(current, "interface_ip", None)
        if current_iface_ip:
            match_index = self.iface_combo.findData(current_iface_ip)
            if match_index >= 0:
                self.iface_combo.setCurrentIndex(match_index)

        self.iface_combo.currentTextChanged.connect(self._on_iface_changed)
        iface_layout.addWidget(self.iface_combo)
        layout.addWidget(self.iface_group)

        # 3. Serial configuration
        self.serial_group = QGroupBox("Target Device (Serial)")
        serial_grid = QGridLayout(self.serial_group)
        serial_grid.setSpacing(10)

        serial_grid.addWidget(QLabel("COM Port:"), 0, 0)
        self.serial_port_combo = QComboBox()
        self.serial_port_combo.setEditable(True)
        self.serial_port_combo.setStyleSheet(parent._get_input_style())
        for port_name in self._detect_serial_ports():
            self.serial_port_combo.addItem(port_name)
        self.serial_port_combo.setCurrentText(current.serial_port)
        serial_grid.addWidget(self.serial_port_combo, 0, 1)

        serial_grid.addWidget(QLabel("Baud Rate:"), 1, 0)
        self.baud_combo = QComboBox()
        self.baud_combo.setEditable(True)
        self.baud_combo.setStyleSheet(parent._get_input_style())
        for rate in self.BAUD_RATES:
            self.baud_combo.addItem(str(rate))
        self.baud_combo.setCurrentText(str(current.baudrate))
        serial_grid.addWidget(self.baud_combo, 1, 1)

        serial_grid.addWidget(QLabel("Parity:"), 2, 0)
        self.parity_combo = QComboBox()
        self.parity_combo.setStyleSheet(parent._get_input_style())
        for label, code in self.PARITIES:
            self.parity_combo.addItem(label, code)
        index = next((i for i, (_, code) in enumerate(self.PARITIES) if code == current.parity), 0)
        self.parity_combo.setCurrentIndex(index)
        serial_grid.addWidget(self.parity_combo, 2, 1)

        serial_grid.addWidget(QLabel("Stop Bits:"), 3, 0)
        self.stopbits_combo = QComboBox()
        self.stopbits_combo.setStyleSheet(parent._get_input_style())
        for bits in self.STOP_BITS:
            self.stopbits_combo.addItem(str(bits), bits)
        self.stopbits_combo.setCurrentIndex(self.STOP_BITS.index(current.stopbits) if current.stopbits in self.STOP_BITS else 0)
        serial_grid.addWidget(self.stopbits_combo, 3, 1)

        serial_grid.addWidget(QLabel("Byte Size:"), 4, 0)
        self.bytesize_combo = QComboBox()
        self.bytesize_combo.setStyleSheet(parent._get_input_style())
        for size in self.BYTE_SIZES:
            self.bytesize_combo.addItem(str(size), size)
        self.bytesize_combo.setCurrentIndex(self.BYTE_SIZES.index(current.bytesize) if current.bytesize in self.BYTE_SIZES else 1)
        serial_grid.addWidget(self.bytesize_combo, 4, 1)

        serial_grid.addWidget(QLabel("Framing:"), 5, 0)
        self.framer_combo = QComboBox()
        self.framer_combo.setStyleSheet(parent._get_input_style())
        self.framer_combo.addItem("RTU (binary)", "rtu")
        self.framer_combo.addItem("ASCII", "ascii")
        framer_index = 1 if getattr(current, "serial_framer", "rtu") == "ascii" else 0
        self.framer_combo.setCurrentIndex(framer_index)
        serial_grid.addWidget(self.framer_combo, 5, 1)

        serial_grid.addWidget(QLabel("Unit ID:"), 6, 0)
        self.serial_unit_input = self._make_unit_input(parent, current.target_unit_id)
        serial_grid.addWidget(self.serial_unit_input, 6, 1)

        scan_btn = QPushButton("Find Devices...")
        scan_btn.clicked.connect(self._open_find_devices)
        serial_grid.addWidget(scan_btn, 7, 0, 1, 2)
        layout.addWidget(self.serial_group)

        # 3.5 Polling (applies to this connection/link, both modes)
        poll_group = QGroupBox("Polling (this connection)")
        poll_grid = QGridLayout(poll_group)
        poll_grid.setSpacing(10)

        poll_grid.addWidget(QLabel("Poll interval (ms):"), 0, 0)
        self.poll_interval_input = QSpinBox()
        self.poll_interval_input.setRange(-1, 60000)
        self.poll_interval_input.setSpecialValueText("Auto (Tags tab interval)")
        self.poll_interval_input.setSuffix(" ms")
        self.poll_interval_input.setValue(current.poll_interval_ms if current.poll_interval_ms is not None else -1)
        self.poll_interval_input.setToolTip(
            "How long after a finished poll cycle this connection is polled again.\n"
            "Auto = use the Tags tab's interval spin box. If several devices share one\n"
            "link, the slowest device's interval wins."
        )
        self.poll_interval_input.setStyleSheet(parent._get_input_style())
        poll_grid.addWidget(self.poll_interval_input, 0, 1)

        poll_grid.addWidget(QLabel("Min. gap between requests (ms):"), 1, 0)
        self.min_gap_input = QSpinBox()
        self.min_gap_input.setRange(-1, 1000)
        self.min_gap_input.setSpecialValueText("Auto (0 TCP / 5 serial)")
        self.min_gap_input.setSuffix(" ms")
        self.min_gap_input.setValue(current.min_gap_ms if current.min_gap_ms is not None else -1)
        self.min_gap_input.setToolTip(
            "Minimum quiet time between two requests on this link -- for slow meters\n"
            "that need breathing room between polls. Auto = 0 ms for TCP, 5 ms for serial."
        )
        self.min_gap_input.setStyleSheet(parent._get_input_style())
        poll_grid.addWidget(self.min_gap_input, 1, 1)

        layout.addWidget(poll_group)

        # 4. History
        hist_group = QGroupBox("Recent Connections")
        hist_layout = QHBoxLayout(hist_group)
        self.hist_combo = QComboBox()
        self.hist_combo.setStyleSheet(parent._get_input_style())
        self.hist_combo.currentIndexChanged.connect(self._on_history_select)
        hist_layout.addWidget(self.hist_combo)
        layout.addWidget(hist_group)

        # Explicit item-paint delegate on every popup so dropdown text stays
        # theme-colored regardless of palette mutations on the combo bodies.
        for combo in (self.iface_combo, self.serial_port_combo, self.baud_combo,
                      self.parity_combo, self.stopbits_combo, self.bytesize_combo,
                      self.framer_combo, self.hist_combo):
            theme.apply_dropdown_delegate(combo, getattr(parent, "_theme_mode", "light"))

        # Buttons
        btns = QHBoxLayout()
        btns.addStretch()
        save_btn = QPushButton("Save Settings")
        save_btn.clicked.connect(self.accept)
        btns.addWidget(save_btn)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btns.addWidget(cancel_btn)
        layout.addLayout(btns)

        # Pre-fill from a Find Devices match (see FindDevicesDialog._apply_selected) --
        # applied after every field above already exists, but Save Settings is still the
        # action that actually commits it, same as picking a Recent Connections entry.
        if serial_overrides:
            self.serial_radio.setChecked(True)
            self.serial_port_combo.setCurrentText(serial_overrides["serial_port"])
            self.baud_combo.setCurrentText(str(serial_overrides["baudrate"]))
            parity_index = next(
                (i for i, (_, code) in enumerate(self.PARITIES) if code == serial_overrides["parity"]), 0
            )
            self.parity_combo.setCurrentIndex(parity_index)
            self.bytesize_combo.setCurrentIndex(self.BYTE_SIZES.index(8))
            if serial_overrides["stopbits"] in self.STOP_BITS:
                self.stopbits_combo.setCurrentIndex(self.STOP_BITS.index(serial_overrides["stopbits"]))
            self.unit_input.setValue(serial_overrides["unit_id"])
            self.serial_unit_input.setValue(serial_overrides["unit_id"])
            self.framer_combo.setCurrentIndex(1 if serial_overrides.get("framer") == "ascii" else 0)
        elif tcp_overrides:
            self.tcp_radio.setChecked(True)
            self.ip_input.setText(tcp_overrides["ip"])
            self.port_input.setValue(tcp_overrides["port"])

        self._update_mode_visibility()

    @staticmethod
    def _detect_serial_ports():
        try:
            from serial.tools import list_ports
            ports = [p.device for p in list_ports.comports()]
            if ports:
                return ports
        except Exception:
            pass
        return ConnectionSettingsDialog.SERIAL_PORTS_HINT

    def _open_find_devices(self):
        """Close this dialog without saving and let the caller open Find Devices,
        pre-selected to whichever transport is currently active here."""
        self.find_devices_requested_mode = "serial" if self.serial_radio.isChecked() else "tcp"
        self.reject()

    def _update_mode_visibility(self):
        is_serial = self.serial_radio.isChecked()
        self.tcp_group.setVisible(not is_serial)
        self.iface_group.setVisible(not is_serial)
        self.serial_group.setVisible(is_serial)
        self._populate_history_combo()

    def _on_iface_changed(self, _text):
        """Only offer the interface's IP as a convenience when Target IP is blank --
        never overwrite an address the user already typed in. "Auto" carries no IP
        (data=None), so there's nothing to prefill."""
        data = self.iface_combo.currentData()
        if data and not self.ip_input.text().strip():
            self.ip_input.setText(data)

    def _make_unit_input(self, parent, initial_value):
        """Build a Unit ID spinbox that allows free typing of any 4-digit value on the
        wire, then warns and clamps to 0-255 on blur."""
        spin = QSpinBox()
        spin.setRange(0, 9999)
        spin.setFixedWidth(80)
        spin.setValue(initial_value)
        spin.setStyleSheet(parent._get_input_style())
        spin.editingFinished.connect(lambda: self._validate_unit_id(spin))
        return spin

    def _validate_unit_id(self, spin):
        """Allow free typing of any unit ID, but clamp and warn on blur if out of range."""
        val = spin.value()
        if val < 0 or val > 255:
            QMessageBox.warning(
                self, "Unit ID",
                "Unit ID must be between 0 and 255. It has been set to 255."
            )
            spin.setValue(255)

    def _friendly_history_label(self, entry):
        """A raw history token like 'serial:COM5:9600:N:8:1:1:rtu' isn't something a user
        should have to parse by eye -- show it the same way the rest of the dialog does."""
        parts = entry.split(":")
        if entry.startswith("serial:") and len(parts) in (7, 8):
            # Older saved history entries have 7 fields (no framer) -- treat those as RTU,
            # since that's what every version before ASCII support only ever wrote.
            if len(parts) == 8:
                _, serial_port, baud, parity, bytesize, stopbits, unit, framer = parts
            else:
                _, serial_port, baud, parity, bytesize, stopbits, unit = parts
                framer = "rtu"
            parity_label = next((label for label, code in self.PARITIES if code == parity), parity)
            framer_label = "ASCII" if framer == "ascii" else "RTU"
            return (
                f"{serial_port} @ {baud} baud ({parity_label} parity, {bytesize}/{stopbits}, "
                f"{framer_label}, Unit {unit})"
            )
        if len(parts) >= 3:
            tcp_framer = parts[3] if len(parts) >= 4 else "socket"
            suffix = ", RTU over TCP" if tcp_framer == "rtu" else ""
            return f"{parts[0]}:{parts[1]} (Unit {parts[2]}{suffix})"
        return entry

    def _populate_history_combo(self):
        """Show every saved history entry regardless of which connection type is currently
        selected -- each label already says TCP or serial on its face (see
        _friendly_history_label), and selecting one now switches the radio to match.

        Leads with a data-less placeholder rather than the most-recent entry: Qt always
        lands a freshly (re)populated combo on index 0, and if that were the top history
        entry itself, clicking that same already-"selected" entry in the dropdown -- the
        single most likely thing a user picks -- fires no currentIndexChanged (the index
        doesn't actually change), so nothing gets applied. With the placeholder at index 0,
        every real entry sits at index 1+, so picking any of them, including the most
        recent one, always changes the index and always fires the signal."""
        self.hist_combo.blockSignals(True)
        self.hist_combo.clear()
        self.hist_combo.addItem("Select a recent connection...", None)
        for entry in self.history:
            self.hist_combo.addItem(self._friendly_history_label(entry), entry)
        self.hist_combo.blockSignals(False)

    def _on_history_select(self, index):
        entry = self.hist_combo.itemData(index)
        if not entry:
            return

        # History is no longer filtered by the currently selected connection type (see
        # _populate_history_combo), so picking an entry of the other type needs to flip
        # the radio itself -- otherwise the form fields get filled in but the visible
        # TCP/Serial group and mode never actually change to match. That toggle re-runs
        # _populate_history_combo, which would otherwise reset the combo's own visible
        # selection -- restore it once we're done.
        try:
            if entry.startswith("serial:"):
                parts = entry.split(":")
                if len(parts) not in (7, 8):
                    return
                self.serial_radio.setChecked(True)
                if len(parts) == 8:
                    _, serial_port, baud, parity, bytesize, stopbits, unit, framer = parts
                else:
                    # Older saved entries have no framer field -- they predate ASCII
                    # support, so they were always RTU.
                    _, serial_port, baud, parity, bytesize, stopbits, unit = parts
                    framer = "rtu"
                self.serial_port_combo.setCurrentText(serial_port)
                self.baud_combo.setCurrentText(baud)
                parity_index = next((i for i, (_, code) in enumerate(self.PARITIES) if code == parity), 0)
                self.parity_combo.setCurrentIndex(parity_index)
                if int(bytesize) in self.BYTE_SIZES:
                    self.bytesize_combo.setCurrentIndex(self.BYTE_SIZES.index(int(bytesize)))
                if int(stopbits) in self.STOP_BITS:
                    self.stopbits_combo.setCurrentIndex(self.STOP_BITS.index(int(stopbits)))
                self.unit_input.setValue(int(unit))
                self.serial_unit_input.setValue(int(unit))
                self.framer_combo.setCurrentIndex(1 if framer == "ascii" else 0)
                return

            parts = entry.split(":")
            if len(parts) >= 3:
                self.tcp_radio.setChecked(True)
                self.ip_input.setText(parts[0])
                self.port_input.setValue(int(parts[1]))
                self.unit_input.setValue(int(parts[2]))
                # Older saved entries have no framer field -- they predate RTU-over-TCP
                # support, so they were always standard Modbus TCP framing.
                tcp_framer = parts[3] if len(parts) >= 4 else "socket"
                self.tcp_framer_combo.setCurrentIndex(1 if tcp_framer == "rtu" else 0)
        finally:
            restore_index = self.hist_combo.findData(entry)
            if restore_index >= 0 and self.hist_combo.currentIndex() != restore_index:
                self.hist_combo.blockSignals(True)
                self.hist_combo.setCurrentIndex(restore_index)
                self.hist_combo.blockSignals(False)

    def get_values(self):
        is_serial = self.serial_radio.isChecked()
        return {
            'mode': "serial" if is_serial else "tcp",
            'ip': self.ip_input.text(),
            'port': self.port_input.value(),
            'unit': (self.serial_unit_input.value() if is_serial else self.unit_input.value()),
            'serial_port': self.serial_port_combo.currentText(),
            'baudrate': int(self.baud_combo.currentText()),
            'parity': self.parity_combo.currentData(),
            'stopbits': self.stopbits_combo.currentData(),
            'bytesize': self.bytesize_combo.currentData(),
            'serial_framer': self.framer_combo.currentData(),
            'tcp_framer': self.tcp_framer_combo.currentData(),
            'fast_lan_mode': self.fast_lan_checkbox.isChecked(),
            'interface_ip': self.iface_combo.currentData(),
            # The spin boxes' "Auto" special value (-1) means "not set" -> None -> the
            # global Tags-tab interval / the mode-default gap.
            'poll_interval_ms': (None if self.poll_interval_input.value() < 0
                                 else self.poll_interval_input.value()),
            'min_gap_ms': (None if self.min_gap_input.value() < 0
                           else self.min_gap_input.value()),
            'history': self.history,
        }


def main(): 
    try: 
        # Check if QApplication already exists (e.g., in IDE environments) 
        app = QApplication.instance() 
        if app is None: 
            app = QApplication(sys.argv)

        app.setApplicationName("ModbusLens")
        app.setApplicationVersion(__version__)
        app.setOrganizationName("ModbusLens")

        # Resolve the saved theme preference ("light"/"dark"/"system") to a concrete
        # mode and apply it before creating any widgets -- widgets read colors from
        # this resolved mode at construction time (see ModbusGUI._colors).
        resolved_theme = theme.resolve_mode(theme.load_saved_mode(), app)
        theme.apply_theme(app, resolved_theme)

        warning = SafetyWarningDialog(colors=theme.get_colors(resolved_theme))
        if warning.should_show_again():
            if warning.exec() != QDialog.Accepted:
                sys.exit(0)
            warning.save_preference()

        window = ModbusGUI() 
        window.show() 

        sys.exit(app.exec())
    except Exception as e:
        error_msg = str(e)
        if "QApplication" in error_msg or "singleton" in error_msg:
            print("GUI Error: QApplication instance already exists.")
            print("This can happen when running in certain IDE environments.")
            print("Try running from command line: python main.py --gui")
        elif "display" in error_msg.lower() or "headless" in error_msg.lower():
            print("GUI Error: No graphical display available.")
            print("This application requires a graphical desktop environment.")
            print("Try running on a system with a GUI, or use the CLI version:")
            print("  python main.py")
        else:
            print(f"Failed to start GUI: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
