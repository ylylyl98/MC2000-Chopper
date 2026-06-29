# MC2000 Chopper Control

A PySide6 desktop controller for the legacy Thorlabs MC2000 optical chopper. It
uses the serial settings confirmed with the device:

- 115200 baud, 8 data bits, no parity, 1 stop bit
- no flow control
- carriage-return (`\r`) command terminator
- `>` response prompt

The application supports blade selection, frequency, internal/external
reference, target/actual reference output, motor start/stop, full status reads,
and manual MC2000 commands.

## Set up on Windows

Python 3.10 or newer is recommended.

For a one-click launch, double-click **Launch MC2000.bat**. On its first run,
the launcher creates the virtual environment and installs the dependencies
automatically. Later launches open the UI directly without a console window.

The equivalent PowerShell commands are:

```powershell
.\setup.ps1
.\run.ps1
```

`setup.ps1` creates `.venv` and installs PySide6 and pyserial. The environment
is ignored by Git, so it will not be included when the project is pushed.

If PowerShell's execution policy blocks local scripts, use:

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
powershell -ExecutionPolicy Bypass -File .\run.ps1
```

## Use

1. Close the Thorlabs utility, PuTTY, LabVIEW, NI MAX, and anything else that
   may have the controller's COM port open.
2. Turn on the MC2000, choose its port (the original notebook used `COM2`), and
   select **Connect**.
3. Choose a blade, frequency, reference, and output mode, then select
   **Apply settings**.
4. Select **Start** only when the hardware is ready. Use the red **STOP** button
   to stop the motor.

Changing or applying the blade selection always stops the motor first and
leaves it stopped. The program also verifies every setting against the device's
readback.

The optional `input?` and `locked?` fields are shown as unsupported if the
connected firmware does not implement them.

## Test without hardware

The controller tests use a simulated serial device:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
```

The serial protocol lives in `mc2000/controller.py`; the PySide6 interface lives
in `mc2000/ui.py`.
