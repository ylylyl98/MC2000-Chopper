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

Install Python 3.10+ and Git for Windows. For automatic updates, clone the repo
with Git (a downloaded ZIP can only run locally).

1. Double-click **Launch MC2000.bat**. It creates a local Python environment,
   checks for updates, installs dependencies and opens the controller.
2. In Start, search for **MC2000 Chopper Control**, right-click it and choose
   **Pin to taskbar**. The shortcut uses the chopper wheel icon.
3. Click the pinned icon for subsequent launches. An open window stays on its
   current version until you exit and launch again.

Both launchers fetch `origin/main` and fast-forward a clean `main` checkout.
They never reset local work or switch branches. If Git is unavailable, the
network fails or the checkout has local changes, the app uses local code.
Check **Command log** for the update result or `.venv/launcher.log` for startup
errors. Keep the clone in place so the shortcut can find it.

To run the local code without automatic updates, use PowerShell:

```powershell
.\setup.ps1
.\run.ps1
```

`setup.ps1` creates `.venv` and installs PySide6, pyserial and pywin32. The environment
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
