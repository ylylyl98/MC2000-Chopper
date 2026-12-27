from __future__ import annotations

import unittest

from mc2000.controller import (
    MC2000Controller,
    MC2000ProtocolError,
    MC2000TimeoutError,
)


class FakeSerial:
    def __init__(self, **settings: object) -> None:
        self.settings = settings
        self.is_open = True
        self.commands: list[str] = []
        self._input = bytearray()
        self.state = {
            "freq": "200",
            "blade": "2",
            "nharmonic": "1",
            "dharmonic": "1",
            "phase": "0",
            "enable": "0",
            "ref": "0",
            "output": "1",
            "intensity": "75",
            "input": "200",
            "locked": "1",
        }

    @property
    def in_waiting(self) -> int:
        return len(self._input)

    def write(self, data: bytes) -> int:
        text = data.decode("ascii")
        if not text.endswith("\r"):
            raise AssertionError("MC2000 command did not end in a carriage return")
        command = text[:-1]
        self.commands.append(command)

        value = ""
        if command == "id?":
            value = "THORLABS MC2000 Optical Chopper vers 4.15"
        elif command.endswith("?"):
            value = self.state[command[:-1]]
        elif "=" in command:
            key, value_to_set = command.split("=", 1)
            self.state[key] = value_to_set

        response = f"{command}\r"
        if value:
            response += f"{value}\r"
        response += ">"
        self._input.extend(response.encode("ascii"))
        return len(data)

    def read(self, size: int) -> bytes:
        data = bytes(self._input[:size])
        del self._input[:size]
        return data

    def reset_input_buffer(self) -> None:
        self._input.clear()

    def reset_output_buffer(self) -> None:
        pass

    def close(self) -> None:
        self.is_open = False


class NoPromptSerial(FakeSerial):
    def write(self, data: bytes) -> int:
        self.commands.append(data.decode("ascii").rstrip("\r"))
        self._input.extend(b"incomplete")
        return len(data)


def build_controller(serial_type: type[FakeSerial] = FakeSerial) -> tuple[
    MC2000Controller, FakeSerial
]:
    instance: FakeSerial | None = None

    def factory(**settings: object) -> FakeSerial:
        nonlocal instance
        instance = serial_type(**settings)
        return instance

    controller = MC2000Controller(
        serial_factory=factory,
        connect_delay=0,
        write_delay=0,
        poll_interval=0,
        command_timeout=0.01,
    )
    controller.connect("COM2")
    assert instance is not None
    return controller, instance


class ControllerTests(unittest.TestCase):
    def test_connect_uses_notebook_serial_settings(self) -> None:
        controller, device = build_controller()

        self.assertEqual(device.settings["port"], "COM2")
        self.assertEqual(device.settings["baudrate"], 115200)
        self.assertFalse(device.settings["xonxoff"])
        self.assertFalse(device.settings["rtscts"])
        self.assertFalse(device.settings["dsrdtr"])
        self.assertEqual(controller.identify(), "THORLABS MC2000 Optical Chopper vers 4.15")

    def test_clean_response_removes_echo_and_prompt(self) -> None:
        response = "freq?\r200\r>"
        self.assertEqual(
            MC2000Controller.clean_response(response, "freq?"),
            ["200"],
        )

    def test_blade_change_stops_motor_and_verifies_result(self) -> None:
        controller, device = build_controller()
        device.state["enable"] = "1"

        actual = controller.set_blade(5)

        self.assertEqual(actual, (5, "MC1F60"))
        self.assertEqual(
            device.commands,
            ["enable=0", "enable?", "blade=5", "blade?"],
        )
        self.assertEqual(device.state["enable"], "0")

    def test_partial_blade_echo_retries_only_the_query(self) -> None:
        class PartialEcho(FakeSerial):
            def write(self, data: bytes) -> int:
                if data == b"blade?\r" and "blade?" not in self.commands:
                    self.commands.append("blade?")
                    self._input.extend(b"bl\r>")
                    return len(data)
                return super().write(data)

        controller, device = build_controller(PartialEcho)
        self.assertEqual(controller.set_blade(2), (2, "MC1F10"))
        self.assertEqual(
            device.commands, ["enable=0", "enable?", "blade=2", "blade?", "blade?"]
        )

    def test_valid_mismatch_is_not_retried(self) -> None:
        controller, device = build_controller()
        with self.assertRaisesRegex(MC2000ProtocolError, "read back 2"):
            controller._verify_int("blade?", 6, "blade")
        self.assertEqual(device.commands, ["blade?"])

    def test_write_is_not_repeated_on_empty_reply(self) -> None:
        controller, device = build_controller()
        with self.assertRaises(MC2000ProtocolError):
            controller.query_int("enable=0")
        self.assertEqual(device.commands, ["enable=0"])

    def test_settings_and_full_status(self) -> None:
        controller, _device = build_controller()
        controller.set_frequency(433)
        controller.set_reference("external")
        controller.set_output("target")
        controller.start()

        status = controller.read_status()

        self.assertEqual(status["freq_Hz"], 433)
        self.assertEqual(status["blade_type"], "MC1F10")
        self.assertEqual(status["ref_mode"], "External")
        self.assertEqual(status["output_mode"], "Target")
        self.assertEqual(status["enable"], 1)
        self.assertEqual(status["locked"], 1)

    def test_verification_mismatch_is_reported(self) -> None:
        controller, device = build_controller()
        original_write = device.write

        def ignore_frequency_write(data: bytes) -> int:
            if data.startswith(b"freq="):
                command = data.decode("ascii").rstrip("\r")
                device.commands.append(command)
                device._input.extend(f"{command}\r>".encode("ascii"))
                return len(data)
            return original_write(data)

        device.write = ignore_frequency_write  # type: ignore[method-assign]

        with self.assertRaises(MC2000ProtocolError):
            controller.set_frequency(999)

    def test_missing_prompt_times_out(self) -> None:
        controller, _device = build_controller(NoPromptSerial)

        with self.assertRaises(MC2000TimeoutError):
            controller.identify()


if __name__ == "__main__":
    unittest.main()

