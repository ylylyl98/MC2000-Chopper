from __future__ import annotations

import os
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from mc2000.controller import MC2000Controller  # noqa: E402
from mc2000.ui import MC2000Window  # noqa: E402
from tests.test_controller import FakeSerial  # noqa: E402


class UITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.device: FakeSerial | None = None

        def factory(**settings: object) -> FakeSerial:
            self.device = FakeSerial(**settings)
            return self.device

        controller = MC2000Controller(
            serial_factory=factory,
            connect_delay=0,
            write_delay=0,
            poll_interval=0,
            command_timeout=0.01,
        )
        self.window = MC2000Window(controller)

    def tearDown(self) -> None:
        self.window.close()
        self.app.processEvents()

    def wait_for_tasks(self) -> None:
        deadline = time.monotonic() + 2
        while self.window._pending_tasks and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.001)
        self.app.processEvents()
        self.assertEqual(self.window._pending_tasks, 0, "UI worker did not finish")

    def test_connect_configure_start_stop_and_disconnect(self) -> None:
        self.window.port_combo.setEditText("COM9")
        self.window.toggle_connection()
        self.wait_for_tasks()

        self.assertTrue(self.window.controller.is_connected)
        self.assertEqual(self.device.settings["port"], "COM9")  # type: ignore[union-attr]
        self.assertIn("Connected", self.window.connection_badge.text())

        self.window.frequency_spin.setValue(433)
        self.window.apply_settings()
        self.wait_for_tasks()
        self.assertEqual(self.device.state["freq"], "433")  # type: ignore[union-attr]
        self.assertEqual(self.device.state["enable"], "0")  # type: ignore[union-attr]

        self.window.start_chopper()
        self.wait_for_tasks()
        self.assertEqual(self.device.state["enable"], "1")  # type: ignore[union-attr]

        self.window.stop_chopper()
        self.wait_for_tasks()
        self.assertEqual(self.device.state["enable"], "0")  # type: ignore[union-attr]

        self.window.toggle_connection()
        self.wait_for_tasks()
        self.assertFalse(self.window.controller.is_connected)

    def test_failed_apply_refreshes_partial_state_without_replaying_writes(self) -> None:
        self.window.toggle_connection()
        self.wait_for_tasks()
        device = self.device
        assert device is not None
        device.state.update(enable="1", blade="6", freq="955")
        self.window.refresh_status()
        self.wait_for_tasks()
        self.window.blade_combo.setCurrentIndex(self.window.blade_combo.findData(2))
        device.commands.clear()
        original = device.write

        def bad_readback(data: bytes) -> int:
            if data == b"blade?\r" and device.commands.count("blade?") < 2:
                device.commands.append("blade?")
                device._input.extend(b"bl\r>")
                return len(data)
            return original(data)

        with patch.object(device, "write", bad_readback), patch.object(
            self.window, "_show_error"
        ) as show_error:
            self.window.apply_settings()
            self.wait_for_tasks()
            show_error.assert_called_once()
            self.assertIn("partially applied", str(show_error.call_args.args[0]))

        self.assertEqual([c for c in device.commands if "=" in c], ["enable=0", "blade=2"])
        values = self.window._status_values
        self.assertEqual(values["run_state"].text(), "Stopped")
        self.assertIn("MC1F10", values["blade"].text())
        self.assertEqual(values["frequency"].text(), "955 Hz")

    def test_window_icon_has_multiple_sizes(self) -> None:
        icon = self.window.windowIcon()
        sizes = {s.width() for s in icon.availableSizes()}
        self.assertTrue({16, 24, 32, 48, 256}.issubset(sizes), sizes)
        self.assertFalse(icon.pixmap(24, 24).isNull())

    def test_minimum_window_size_keeps_operating_controls_visible(self) -> None:
        self.window.resize(self.window.minimumSize())
        self.window.show()
        self.app.processEvents()

        for widget in (
            self.window.blade_combo,
            self.window.frequency_spin,
            self.window.reference_combo,
            self.window.output_combo,
            self.window.apply_button,
            self.window.start_button,
            self.window.stop_button,
            self.window.refresh_status_button,
        ):
            self.assertFalse(
                widget.visibleRegion().isEmpty(),
                f"{widget.objectName() or type(widget).__name__} is clipped",
            )

        self.window.main_tabs.setCurrentIndex(1)
        self.app.processEvents()
        for widget in (
            self.window.console,
            self.window.command_edit,
            self.window.send_button,
        ):
            self.assertFalse(
                widget.visibleRegion().isEmpty(),
                f"{widget.objectName() or type(widget).__name__} is clipped",
            )


if __name__ == "__main__":
    unittest.main()
