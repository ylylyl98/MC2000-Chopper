"""Serial protocol support for the Thorlabs MC2000 optical chopper."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

import serial


BLADE_MAP = {
    0: "MC1F2",
    1: "MC1F6",
    2: "MC1F10",
    3: "MC1F15",
    4: "MC1F30",
    5: "MC1F60",
    6: "MC1F100",
    7: "MC1F57",
}


class MC2000Error(RuntimeError):
    """Base exception for MC2000 communication errors."""


class MC2000NotConnectedError(MC2000Error):
    """Raised when a command is attempted without an open serial port."""


class MC2000TimeoutError(MC2000Error):
    """Raised when the controller does not return its prompt in time."""


class MC2000ProtocolError(MC2000Error):
    """Raised when a controller response cannot be interpreted."""


class MC2000Controller:
    """Thread-safe interface to the MC2000 carriage-return serial protocol."""

    def __init__(
        self,
        *,
        baudrate: int = 115200,
        serial_timeout: float = 0.2,
        command_timeout: float = 2.0,
        connect_delay: float = 0.5,
        write_delay: float = 0.05,
        poll_interval: float = 0.02,
        serial_factory: Callable[..., Any] | None = None,
    ) -> None:
        self.baudrate = baudrate
        self.serial_timeout = serial_timeout
        self.command_timeout = command_timeout
        self.connect_delay = connect_delay
        self.write_delay = write_delay
        self.poll_interval = poll_interval
        self._serial_factory = serial_factory or serial.Serial
        self._serial: Any | None = None
        self._port: str | None = None
        self._lock = threading.RLock()

    @property
    def port(self) -> str | None:
        return self._port

    @property
    def is_connected(self) -> bool:
        return bool(self._serial is not None and self._serial.is_open)

    def connect(self, port: str) -> None:
        """Open *port* using the settings verified by the source notebook."""
        port = port.strip()
        if not port:
            raise ValueError("A serial port is required.")

        with self._lock:
            self.disconnect()
            try:
                connection = self._serial_factory(
                    port=port,
                    baudrate=self.baudrate,
                    bytesize=serial.EIGHTBITS,
                    parity=serial.PARITY_NONE,
                    stopbits=serial.STOPBITS_ONE,
                    timeout=self.serial_timeout,
                    xonxoff=False,
                    rtscts=False,
                    dsrdtr=False,
                )
            except (OSError, serial.SerialException) as exc:
                raise MC2000Error(f"Could not open {port}: {exc}") from exc

            self._serial = connection
            self._port = port
            time.sleep(self.connect_delay)
            connection.reset_input_buffer()
            connection.reset_output_buffer()

    def disconnect(self) -> None:
        """Close the serial connection if one is open."""
        with self._lock:
            connection = self._serial
            self._serial = None
            self._port = None
            if connection is not None and connection.is_open:
                connection.close()

    def raw_command(self, command: str) -> str:
        """Send a command and return its raw ASCII response."""
        command = self._validate_command(command)

        with self._lock:
            connection = self._require_connection()
            self._drain_input(connection)

            try:
                connection.write(f"{command}\r".encode("ascii"))
            except (OSError, serial.SerialException) as exc:
                raise MC2000Error(f"Could not send {command!r}: {exc}") from exc

            time.sleep(self.write_delay)
            response = bytearray()
            deadline = time.monotonic() + self.command_timeout

            try:
                while time.monotonic() < deadline:
                    waiting = int(connection.in_waiting)
                    if waiting:
                        response.extend(connection.read(waiting))
                        if b">" in response:
                            break
                    time.sleep(self.poll_interval)
            except (OSError, serial.SerialException) as exc:
                raise MC2000Error(f"Communication failed for {command!r}: {exc}") from exc

            if b">" not in response:
                partial = response.decode("ascii", errors="replace").strip()
                detail = f" Partial response: {partial!r}" if partial else ""
                raise MC2000TimeoutError(
                    f"Timed out waiting for the MC2000 after {command!r}.{detail}"
                )

            return response.decode("ascii", errors="replace")

    @staticmethod
    def clean_response(response: str, command: str | None = None) -> list[str]:
        """Remove command echo, carriage returns, and the MC2000 prompt."""
        cleaned: list[str] = []
        for raw_line in response.replace("\r", "\n").splitlines():
            line = raw_line.strip()
            if not line or (command is not None and line == command) or line == ">":
                continue
            if line.endswith(">"):
                line = line[:-1].strip()
            if line:
                cleaned.append(line)
        return cleaned

    def command(self, command: str) -> list[str]:
        """Send a command and return cleaned response lines."""
        return self.clean_response(self.raw_command(command), command)

    def query_value(self, command: str) -> str:
        lines = self.command(command)
        if not lines:
            raise MC2000ProtocolError(f"The MC2000 returned no value for {command!r}.")
        return lines[0]

    def query_int(self, command: str) -> int:
        # A partial echo (e.g. "bl" for "blade?") can arrive instead of a
        # number. Retry only a read, never the write that triggered verification.
        with self._lock:
            try:
                return self._read_int_once(command)
            except MC2000ProtocolError:
                if not (command.endswith("?") and command[:-1].isalpha()):
                    raise
                time.sleep(0.1)
                return self._read_int_once(command)

    def _read_int_once(self, command: str) -> int:
        lines = self.command(command)
        if len(lines) == 1:
            try:
                return int(lines[0])
            except ValueError:
                pass
        raise MC2000ProtocolError(
            f"Expected one integer for {command!r}, received {lines!r}."
        )

    def identify(self) -> str:
        return self.query_value("id?")

    def stop(self) -> int:
        self.command("enable=0")
        return self._verify_int("enable?", 0, "run state")

    def start(self) -> int:
        self.command("enable=1")
        return self._verify_int("enable?", 1, "run state")

    def set_frequency(self, frequency_hz: int) -> int:
        if isinstance(frequency_hz, bool) or not isinstance(frequency_hz, int):
            raise ValueError("Frequency must be a whole number of hertz.")
        self.command(f"freq={frequency_hz}")
        return self._verify_int("freq?", frequency_hz, "frequency")

    def set_blade(self, blade_index: int) -> tuple[int, str]:
        if blade_index not in BLADE_MAP:
            raise ValueError(
                f"Invalid blade index {blade_index}; choose one of {sorted(BLADE_MAP)}."
            )

        # The source notebook explicitly stopped the motor before blade changes.
        self.stop()
        self.command(f"blade={blade_index}")
        actual = self._verify_int("blade?", blade_index, "blade")
        return actual, BLADE_MAP[actual]

    def set_reference(self, mode: str | int) -> int:
        value = self._mode_value(
            mode,
            {"internal": 0, "intern": 0, "int": 0, "external": 1, "extern": 1, "ext": 1},
            "reference",
        )
        self.command(f"ref={value}")
        return self._verify_int("ref?", value, "reference mode")

    def set_output(self, mode: str | int) -> int:
        value = self._mode_value(
            mode,
            {"target": 0, "actual": 1},
            "output",
        )
        self.command(f"output={value}")
        return self._verify_int("output?", value, "output mode")

    def read_status(self) -> dict[str, Any]:
        """Read the status fields exposed by the notebook."""
        status: dict[str, Any] = {
            "id": self.identify(),
            "freq_Hz": self.query_int("freq?"),
            "blade_index": self.query_int("blade?"),
            "nharmonic": self.query_int("nharmonic?"),
            "dharmonic": self.query_int("dharmonic?"),
            "phase": self.query_int("phase?"),
            "enable": self.query_int("enable?"),
            "ref": self.query_int("ref?"),
            "output": self.query_int("output?"),
            "intensity": self.query_int("intensity?"),
        }
        status["blade_type"] = BLADE_MAP.get(status["blade_index"], "Unknown")
        status["ref_mode"] = {0: "Internal", 1: "External"}.get(status["ref"], "Unknown")
        status["output_mode"] = {0: "Target", 1: "Actual"}.get(
            status["output"], "Unknown"
        )

        for key, command in (
            ("input_ref_frequency_Hz", "input?"),
            ("locked", "locked?"),
        ):
            try:
                status[key] = self.query_int(command)
            except MC2000Error:
                # Firmware revisions differ; these two queries are optional.
                status[key] = None

        return status

    def _verify_int(self, query: str, expected: int, label: str) -> int:
        actual = self.query_int(query)
        if actual != expected:
            raise MC2000ProtocolError(
                f"MC2000 {label} verification failed: requested {expected}, "
                f"read back {actual}."
            )
        return actual

    @staticmethod
    def _mode_value(mode: str | int, names: dict[str, int], label: str) -> int:
        if isinstance(mode, str):
            normalized = mode.strip().lower()
            if normalized in names:
                value = names[normalized]
            elif normalized in {"0", "1"}:
                value = int(normalized)
            else:
                raise ValueError(f"Unknown {label} mode {mode!r}.")
        else:
            value = int(mode)
        if value not in (0, 1):
            raise ValueError(f"{label.capitalize()} mode must be 0 or 1.")
        return value

    @staticmethod
    def _validate_command(command: str) -> str:
        command = command.strip()
        if not command:
            raise ValueError("Command cannot be empty.")
        if "\r" in command or "\n" in command:
            raise ValueError("Command cannot contain line breaks.")
        try:
            command.encode("ascii")
        except UnicodeEncodeError as exc:
            raise ValueError("MC2000 commands must contain only ASCII characters.") from exc
        return command

    def _require_connection(self) -> Any:
        if not self.is_connected:
            raise MC2000NotConnectedError("Connect to the MC2000 first.")
        return self._serial

    def _drain_input(self, connection: Any) -> None:
        while connection.in_waiting:
            connection.read(connection.in_waiting)
            time.sleep(self.poll_interval)

