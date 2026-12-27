"""PySide6 desktop interface for the Thorlabs MC2000."""

from __future__ import annotations

import os
import sys
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtGui import QCloseEvent, QFont, QIcon
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from serial.tools import list_ports

from .controller import BLADE_MAP, MC2000Controller

APP_ID = "ShiLab.MC2000.ChopperControl"
ICON_PATH = Path(__file__).resolve().with_name("chopper.ico")


class WorkerSignals(QObject):
    result = Signal(object)
    error = Signal(object, str)
    finished = Signal()


class Worker(QRunnable):
    """Run a device operation away from Qt's interface thread."""

    def __init__(self, operation: Callable[[], Any]) -> None:
        super().__init__()
        self.operation = operation
        self.signals = WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            result = self.operation()
        except Exception as exc:  # surfaced in the UI with its original message
            self.signals.error.emit(exc, traceback.format_exc())
        else:
            self.signals.result.emit(result)
        finally:
            self.signals.finished.emit()


class MC2000Window(QMainWindow):
    def __init__(self, controller: MC2000Controller | None = None) -> None:
        super().__init__()
        self.controller = controller or MC2000Controller()
        self.thread_pool = QThreadPool(self)
        self.thread_pool.setMaxThreadCount(1)
        self._workers: set[Worker] = set()
        self._pending_tasks = 0
        self._closing = False
        self._status_values: dict[str, QLabel] = {}

        self.setWindowTitle("MC2000 Chopper Control")
        self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.setMinimumSize(900, 650)
        self.resize(1050, 760)
        self._build_ui()
        self._apply_style()
        self.refresh_ports()
        self._set_connected(False)

    def _build_ui(self) -> None:
        central = QWidget()
        outer = QVBoxLayout(central)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(14)
        self.setCentralWidget(central)

        title_row = QHBoxLayout()
        title = QLabel("MC2000 Chopper Control")
        title.setObjectName("title")
        subtitle = QLabel("Thorlabs optical chopper")
        subtitle.setObjectName("subtitle")
        title_column = QVBoxLayout()
        title_column.setSpacing(0)
        title_column.addWidget(title)
        title_column.addWidget(subtitle)
        title_row.addLayout(title_column)
        title_row.addStretch()
        self.connection_badge = QLabel("●  Disconnected")
        self.connection_badge.setObjectName("connectionBadge")
        title_row.addWidget(self.connection_badge)
        outer.addLayout(title_row)

        outer.addWidget(self._build_connection_panel())

        self.main_tabs = QTabWidget()
        self.main_tabs.setObjectName("mainTabs")
        self.main_tabs.setDocumentMode(True)

        control_scroll = QScrollArea()
        control_scroll.setObjectName("controlScroll")
        control_scroll.setWidgetResizable(True)
        control_scroll.setFrameShape(QFrame.Shape.NoFrame)
        control_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        control_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        control_page = QWidget()
        control_page.setObjectName("controlPage")
        control_layout = QVBoxLayout(control_page)
        control_layout.setContentsMargins(0, 10, 0, 0)

        workspace = QSplitter(Qt.Orientation.Horizontal)
        workspace.setObjectName("controlWorkspace")
        workspace.setChildrenCollapsible(False)
        workspace.addWidget(self._build_controls_panel())
        workspace.addWidget(self._build_status_panel())
        workspace.setSizes([420, 570])
        workspace.setStretchFactor(0, 4)
        workspace.setStretchFactor(1, 5)
        control_layout.addWidget(workspace)
        control_page.setMinimumSize(820, 390)
        control_scroll.setWidget(control_page)
        self.main_tabs.addTab(control_scroll, "Control")

        console_page = QWidget()
        console_page.setObjectName("consolePage")
        console_layout = QVBoxLayout(console_page)
        console_layout.setContentsMargins(0, 10, 0, 0)
        console_layout.addWidget(self._build_console_panel())
        self.main_tabs.addTab(console_page, "Command log")
        outer.addWidget(self.main_tabs, 1)

        status_bar = QStatusBar()
        self.setStatusBar(status_bar)
        status_bar.showMessage("Ready")

    def _build_connection_panel(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("connectionPanel")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)

        layout.addWidget(QLabel("Serial port"))
        self.port_combo = QComboBox()
        self.port_combo.setEditable(True)
        self.port_combo.setMinimumWidth(180)
        self.port_combo.setMinimumContentsLength(12)
        self.port_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.port_combo.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.port_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.port_combo.setToolTip(
            "Select the MC2000 serial port or type a port such as COM2."
        )
        layout.addWidget(self.port_combo, 1)

        self.refresh_ports_button = QPushButton("Refresh")
        self.refresh_ports_button.setToolTip("Scan Windows for serial ports.")
        self.refresh_ports_button.clicked.connect(self.refresh_ports)
        layout.addWidget(self.refresh_ports_button)

        baud = QLabel("115200 baud · 8N1")
        baud.setObjectName("muted")
        layout.addWidget(baud)

        self.connect_button = QPushButton("Connect")
        self.connect_button.setObjectName("primaryButton")
        self.connect_button.setMinimumWidth(110)
        self.connect_button.clicked.connect(self.toggle_connection)
        layout.addWidget(self.connect_button)
        return frame

    def _build_controls_panel(self) -> QGroupBox:
        self.controls_group = QGroupBox("Configuration")
        self.controls_group.setMinimumWidth(375)
        layout = QVBoxLayout(self.controls_group)
        layout.setSpacing(12)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)

        self.blade_combo = QComboBox()
        for index, name in BLADE_MAP.items():
            self.blade_combo.addItem(f"{index}  —  {name}", index)
        self.blade_combo.setCurrentIndex(2)
        form.addRow("Blade type", self.blade_combo)

        self.frequency_spin = QSpinBox()
        self.frequency_spin.setRange(0, 999_999)
        self.frequency_spin.setValue(200)
        self.frequency_spin.setSuffix(" Hz")
        self.frequency_spin.setGroupSeparatorShown(True)
        form.addRow("Target frequency", self.frequency_spin)

        self.reference_combo = QComboBox()
        self.reference_combo.addItem("Internal", 0)
        self.reference_combo.addItem("External", 1)
        form.addRow("Reference", self.reference_combo)

        self.output_combo = QComboBox()
        self.output_combo.addItem("Target", 0)
        self.output_combo.addItem("Actual", 1)
        self.output_combo.setCurrentIndex(1)
        form.addRow("Reference output", self.output_combo)
        layout.addLayout(form)

        safety_note = QLabel(
            "Safety: applying a blade selection stops the motor. "
            "Start it again explicitly when the hardware is ready."
        )
        safety_note.setWordWrap(True)
        safety_note.setObjectName("notice")
        layout.addWidget(safety_note)

        self.apply_button = QPushButton("Apply settings")
        self.apply_button.setObjectName("primaryButton")
        self.apply_button.setToolTip(
            "Stop the motor, then apply and verify all four settings."
        )
        self.apply_button.clicked.connect(self.apply_settings)
        layout.addWidget(self.apply_button)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setObjectName("divider")
        layout.addWidget(divider)

        run_row = QHBoxLayout()
        self.start_button = QPushButton("▶  Start")
        self.start_button.setObjectName("startButton")
        self.start_button.setMinimumHeight(48)
        self.start_button.setToolTip("Enable the chopper motor.")
        self.start_button.clicked.connect(self.start_chopper)
        run_row.addWidget(self.start_button)

        self.stop_button = QPushButton("■  STOP")
        self.stop_button.setObjectName("stopButton")
        self.stop_button.setMinimumHeight(48)
        self.stop_button.setToolTip("Stop the chopper motor immediately.")
        self.stop_button.clicked.connect(self.stop_chopper)
        run_row.addWidget(self.stop_button)
        layout.addLayout(run_row)
        layout.addStretch()
        return self.controls_group

    def _build_status_panel(self) -> QGroupBox:
        self.status_group = QGroupBox("Device status")
        self.status_group.setMinimumWidth(420)
        outer = QVBoxLayout(self.status_group)

        self.identity_value = QLabel("—")
        self.identity_value.setWordWrap(True)
        self.identity_value.setObjectName("identity")
        outer.addWidget(self.identity_value)

        grid = QGridLayout()
        grid.setHorizontalSpacing(22)
        grid.setVerticalSpacing(10)
        fields = (
            ("frequency", "Frequency"),
            ("blade", "Blade"),
            ("run_state", "Motor"),
            ("reference", "Reference"),
            ("output", "Output"),
            ("locked", "Lock"),
            ("input_frequency", "Input reference"),
            ("phase", "Phase"),
            ("harmonics", "Harmonics (N / D)"),
            ("intensity", "Intensity"),
        )
        for row, (key, label_text) in enumerate(fields):
            label = QLabel(label_text)
            label.setObjectName("statusKey")
            value = QLabel("—")
            value.setObjectName("statusValue")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            grid.addWidget(label, row, 0)
            grid.addWidget(value, row, 1)
            self._status_values[key] = value
        grid.setColumnStretch(1, 1)
        outer.addLayout(grid)
        outer.addStretch()

        self.refresh_status_button = QPushButton("Refresh status")
        self.refresh_status_button.setToolTip(
            "Read all supported status values from the MC2000."
        )
        self.refresh_status_button.clicked.connect(self.refresh_status)
        outer.addWidget(self.refresh_status_button)
        return self.status_group

    def _build_console_panel(self) -> QGroupBox:
        self.console_group = QGroupBox("Command log")
        layout = QVBoxLayout(self.console_group)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(500)
        self.console.setMinimumHeight(120)
        self.console.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self.console.setPlaceholderText("Connection and command messages appear here.")
        layout.addWidget(self.console)

        command_row = QHBoxLayout()
        self.command_edit = QLineEdit()
        self.command_edit.setPlaceholderText(
            "Manual command, for example: freq? or enable=0"
        )
        self.command_edit.setToolTip(
            "Send an advanced MC2000 command. A carriage return is added automatically."
        )
        self.command_edit.returnPressed.connect(self.send_manual_command)
        command_row.addWidget(self.command_edit)
        self.send_button = QPushButton("Send")
        self.send_button.clicked.connect(self.send_manual_command)
        command_row.addWidget(self.send_button)
        layout.addLayout(command_row)
        return self.console_group

    def _apply_style(self) -> None:
        self.setStyleSheet(
            """
            QMainWindow, QWidget {
                background: #f4f6f8;
                color: #17212b;
                font-size: 13px;
            }
            QLabel#title {
                font-size: 24px;
                font-weight: 700;
                color: #152333;
            }
            QLabel#subtitle, QLabel#muted, QLabel#statusKey {
                color: #667788;
            }
            QLabel#connectionBadge {
                border-radius: 14px;
                padding: 7px 12px;
                background: #e7ebef;
                color: #596775;
                font-weight: 600;
            }
            QFrame#connectionPanel, QGroupBox {
                background: #ffffff;
                border: 1px solid #d9e0e6;
                border-radius: 8px;
            }
            QWidget#controlPage, QWidget#consolePage, QScrollArea#controlScroll {
                background: #f4f6f8;
            }
            QGroupBox {
                margin-top: 10px;
                padding: 15px 10px 10px 10px;
                font-weight: 700;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 5px;
                color: #344556;
            }
            QComboBox, QSpinBox, QLineEdit, QPlainTextEdit {
                background: #ffffff;
                border: 1px solid #cbd4dc;
                border-radius: 5px;
                padding: 7px;
                selection-background-color: #2574a9;
            }
            QComboBox:focus, QSpinBox:focus, QLineEdit:focus {
                border: 1px solid #2574a9;
            }
            QPushButton {
                background: #eef2f5;
                border: 1px solid #cbd4dc;
                border-radius: 5px;
                padding: 8px 14px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #e2e9ee;
            }
            QPushButton:pressed {
                background: #d4dfe7;
            }
            QPushButton:disabled {
                color: #9aa5af;
                background: #f1f3f5;
            }
            QPushButton#primaryButton {
                background: #246b96;
                border-color: #246b96;
                color: white;
            }
            QPushButton#primaryButton:hover {
                background: #1e5d83;
            }
            QPushButton#startButton {
                background: #e1f2e8;
                border-color: #87c6a0;
                color: #126b37;
            }
            QPushButton#stopButton {
                background: #b4232d;
                border-color: #9d1822;
                color: white;
            }
            QPushButton#stopButton:hover {
                background: #971b24;
            }
            QLabel#notice {
                background: #fff7df;
                border: 1px solid #ead79b;
                border-radius: 5px;
                color: #66541c;
                padding: 9px;
            }
            QLabel#identity {
                background: #edf5fa;
                border-radius: 5px;
                color: #1f5d82;
                padding: 10px;
                font-weight: 600;
            }
            QLabel#statusValue {
                font-weight: 600;
                color: #26394b;
            }
            QPlainTextEdit {
                background: #17212b;
                color: #dce6ee;
                border-color: #17212b;
                font-family: Consolas, monospace;
                font-size: 12px;
            }
            QSplitter::handle {
                background: transparent;
                width: 12px;
            }
            QTabWidget#mainTabs::pane {
                border: 0;
                background: #f4f6f8;
            }
            QTabBar::tab {
                background: #e5eaee;
                border: 1px solid #d3dbe2;
                border-bottom: 0;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                color: #5c6d7c;
                min-width: 120px;
                padding: 9px 18px;
                margin-right: 3px;
                font-weight: 600;
            }
            QTabBar::tab:selected {
                background: #ffffff;
                color: #1e5d83;
                border-color: #c6d1da;
            }
            QTabBar::tab:hover:!selected {
                background: #dce3e8;
            }
            """
        )

    @Slot()
    def refresh_ports(self) -> None:
        current = self.port_combo.currentText().strip() or "COM2"
        ports = sorted(list_ports.comports(), key=lambda item: item.device)
        self.port_combo.blockSignals(True)
        self.port_combo.clear()
        for info in ports:
            label = info.device
            if info.description and info.description != "n/a":
                label = f"{info.device} — {info.description}"
            self.port_combo.addItem(label, info.device)

        devices = [self.port_combo.itemData(i) for i in range(self.port_combo.count())]
        current_device = current.split(" — ", 1)[0]
        if current_device in devices:
            self.port_combo.setCurrentIndex(devices.index(current_device))
        else:
            self.port_combo.insertItem(0, current_device, current_device)
            self.port_combo.setCurrentIndex(0)
        self.port_combo.blockSignals(False)
        self._log(
            f"Found {len(ports)} serial port{'s' if len(ports) != 1 else ''}."
        )

    @Slot()
    def toggle_connection(self) -> None:
        if self.controller.is_connected:
            self.connect_button.setEnabled(False)
            self._start_task(
                "Disconnecting…",
                self.controller.disconnect,
                lambda _result: self._after_disconnect(),
            )
            return

        # Prefer the editor text so a manually typed COM port is not shadowed
        # by the data attached to the previously selected list item.
        port = self.port_combo.currentText().split(" — ", 1)[0].strip()
        if not port:
            QMessageBox.warning(self, "Serial port required", "Choose a serial port.")
            return

        self.connect_button.setEnabled(False)

        def connect_and_identify() -> str:
            try:
                self.controller.connect(str(port))
                return self.controller.identify()
            except Exception:
                self.controller.disconnect()
                raise

        self._start_task(
            f"Connecting to {port}…",
            connect_and_identify,
            lambda identity: self._after_connect(str(port), identity),
        )

    def _after_connect(self, port: str, identity: str) -> None:
        self.identity_value.setText(identity)
        self._set_connected(True)
        self._log(f"Connected to {port}: {identity}")
        self.refresh_status()

    def _after_disconnect(self) -> None:
        self._set_connected(False)
        self._clear_status()
        self._log("Serial port closed.")

    @Slot()
    def apply_settings(self) -> None:
        blade = int(self.blade_combo.currentData())
        frequency = self.frequency_spin.value()
        reference = int(self.reference_combo.currentData())
        output = int(self.output_combo.currentData())

        def operation() -> dict[str, int | str]:
            actual_blade, blade_name = self.controller.set_blade(blade)
            actual_frequency = self.controller.set_frequency(frequency)
            actual_reference = self.controller.set_reference(reference)
            actual_output = self.controller.set_output(output)
            return {
                "blade_index": actual_blade,
                "blade_type": blade_name,
                "freq_Hz": actual_frequency,
                "ref": actual_reference,
                "output": actual_output,
                "enable": 0,
            }

        self._start_task(
            "Applying settings…", operation, self._after_apply,
            on_error=self._apply_failed,
        )

    @Slot(object, str)
    def _apply_failed(self, error: Exception, trace: str) -> None:
        if self._closing:
            return
        # Earlier writes may have succeeded. Don't keep displaying the old
        # motor state or infer which settings were accepted.
        self._clear_status()
        if self.controller.is_connected:
            self.refresh_status()
        self._show_error(
            RuntimeError(
                f"{error}\n\nSettings may be partially applied. "
                "Check device status before continuing."
            ),
            trace,
        )

    def _after_apply(self, values: dict[str, int | str]) -> None:
        self._status_values["frequency"].setText(f"{values['freq_Hz']} Hz")
        self._status_values["blade"].setText(
            f"{values['blade_index']} — {values['blade_type']}"
        )
        self._status_values["reference"].setText(
            "Internal" if values["ref"] == 0 else "External"
        )
        self._status_values["output"].setText(
            "Target" if values["output"] == 0 else "Actual"
        )
        self._status_values["run_state"].setText("Stopped")
        self._log(
            f"Applied blade {values['blade_type']}, {values['freq_Hz']} Hz, "
            f"{self._status_values['reference'].text().lower()} reference, "
            f"{self._status_values['output'].text().lower()} output. Motor is stopped."
        )

    @Slot()
    def start_chopper(self) -> None:
        self._start_task(
            "Starting chopper…",
            self.controller.start,
            lambda _state: self._after_run_state(True),
        )

    @Slot()
    def stop_chopper(self) -> None:
        self._status_values["run_state"].setText("Stopping…")
        self._start_task(
            "Stopping chopper…",
            self.controller.stop,
            lambda _state: self._after_run_state(False),
            priority=100,
        )

    def _after_run_state(self, running: bool) -> None:
        state = "Running" if running else "Stopped"
        self._status_values["run_state"].setText(state)
        self._log(f"Motor {state.lower()}.")

    @Slot()
    def refresh_status(self) -> None:
        self._start_task(
            "Reading device status…",
            self.controller.read_status,
            self._update_status,
        )

    def _update_status(self, status: dict[str, Any]) -> None:
        self.identity_value.setText(str(status["id"]))
        self._status_values["frequency"].setText(f"{status['freq_Hz']} Hz")
        self._status_values["blade"].setText(
            f"{status['blade_index']} — {status['blade_type']}"
        )
        self._status_values["run_state"].setText(
            "Running" if status["enable"] == 1 else "Stopped"
        )
        self._status_values["reference"].setText(str(status["ref_mode"]))
        self._status_values["output"].setText(str(status["output_mode"]))
        locked = status.get("locked")
        self._status_values["locked"].setText(
            "Unsupported"
            if locked is None
            else "Locked"
            if locked == 1
            else "Unlocked"
        )
        input_frequency = status.get("input_ref_frequency_Hz")
        self._status_values["input_frequency"].setText(
            "Unsupported" if input_frequency is None else f"{input_frequency} Hz"
        )
        self._status_values["phase"].setText(str(status["phase"]))
        self._status_values["harmonics"].setText(
            f"{status['nharmonic']} / {status['dharmonic']}"
        )
        self._status_values["intensity"].setText(str(status["intensity"]))
        self._log("Device status refreshed.")

    @Slot()
    def send_manual_command(self) -> None:
        command = self.command_edit.text().strip()
        if not command:
            return
        self.command_edit.clear()
        self._log(f">>> {command}")
        self._start_task(
            f"Sending {command}…",
            lambda: self.controller.command(command),
            self._after_manual_command,
        )

    def _after_manual_command(self, lines: list[str]) -> None:
        if lines:
            for line in lines:
                self._log(line, timestamp=False)
        else:
            self._log("<no response body>", timestamp=False)

    def _start_task(
        self,
        description: str,
        operation: Callable[[], Any],
        on_success: Callable[[Any], None],
        *,
        priority: int = 0,
        on_error: Callable[[Exception, str], None] | None = None,
    ) -> None:
        if self._closing:
            return
        worker = Worker(operation)
        self._workers.add(worker)
        self._pending_tasks += 1
        self.statusBar().showMessage(description)
        worker.signals.result.connect(on_success)
        worker.signals.error.connect(on_error or self._show_error)
        worker.signals.finished.connect(lambda: self._task_finished(worker))
        self.thread_pool.start(worker, priority)

    @Slot(object, str)
    def _show_error(self, error: Exception, trace: str) -> None:
        if self._closing:
            return
        self._log(f"ERROR: {error}")
        print(trace, file=sys.stderr)
        QMessageBox.critical(self, "MC2000 error", str(error))
        self._set_connected(self.controller.is_connected)

    def _task_finished(self, worker: Worker) -> None:
        self._workers.discard(worker)
        self._pending_tasks = max(0, self._pending_tasks - 1)
        if self._pending_tasks == 0 and not self._closing:
            self.statusBar().showMessage("Ready")
            self.connect_button.setEnabled(True)

    def _set_connected(self, connected: bool) -> None:
        self.port_combo.setEnabled(not connected)
        self.refresh_ports_button.setEnabled(not connected)
        self.connect_button.setEnabled(True)
        self.connect_button.setText("Disconnect" if connected else "Connect")
        self.controls_group.setEnabled(connected)
        self.status_group.setEnabled(connected)
        self.console_group.setEnabled(connected)
        if connected:
            self.connection_badge.setText(f"●  Connected · {self.controller.port}")
            self.connection_badge.setStyleSheet(
                "background: #def2e6; color: #126b37;"
            )
        else:
            self.connection_badge.setText("●  Disconnected")
            self.connection_badge.setStyleSheet("")

    def _clear_status(self) -> None:
        self.identity_value.setText("—")
        for value in self._status_values.values():
            value.setText("—")

    def _log(self, message: str, *, timestamp: bool = True) -> None:
        prefix = f"[{datetime.now():%H:%M:%S}] " if timestamp else "           "
        self.console.appendPlainText(prefix + message)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt API)
        self._closing = True
        self.thread_pool.clear()
        try:
            self.controller.disconnect()
        finally:
            self.thread_pool.waitForDone(2500)
            event.accept()


def main() -> int:
    update = os.environ.get("MC2000_UPDATE_STATUS")
    shortcut_error = None
    if sys.platform == "win32":
        import ctypes

        # Match the launcher shortcut so Windows groups this app separately
        # from unrelated pythonw.exe instruments.
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        if update:
            try:
                from .windows import install_shortcut

                install_shortcut(APP_ID, ICON_PATH)
            except Exception as exc:
                shortcut_error = f"Could not update the Start menu shortcut: {exc}"
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ICON_PATH)))
    app.setApplicationName("MC2000 Chopper Control")
    app.setOrganizationName("MC2000")
    app.setStyle("Fusion")
    default_font = QFont()
    default_font.setPointSize(10)
    app.setFont(default_font)
    window = MC2000Window()
    if update:
        window._log(update)
        window.statusBar().showMessage(update.splitlines()[0], 15000)
    if shortcut_error:
        window._log(shortcut_error)
    window.show()
    return app.exec()
