"""Windows entry point shared by the batch file and taskbar shortcut."""

import ctypes
import os
from pathlib import Path
import subprocess
import traceback


ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv"
PYTHON = VENV / "Scripts" / "python.exe"
PYTHONW = VENV / "Scripts" / "pythonw.exe"
LOG = VENV / "launcher.log"


def git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=root, capture_output=True, text=True, errors="replace",
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "Never"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=20,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip() or "Git failed")
    return result.stdout.strip()


def update(root: Path) -> str:
    if not (root / ".git").exists():
        return "Local copy only. Use a Git clone for automatic updates."
    try:
        if git(root, "branch", "--show-current") != "main":
            return "Update skipped: this checkout is not on main."
        if git(root, "status", "--porcelain"):
            return "Update skipped: local changes are present."
        git(root, "fetch", "--no-tags", "origin", "refs/heads/main:refs/remotes/origin/main")
        target = git(root, "rev-parse", "origin/main")
        if git(root, "rev-parse", "HEAD") != target:
            git(root, "merge", "--ff-only", target)
            if git(root, "rev-parse", "HEAD") != target:
                return "Local commits retained. This checkout is ahead of origin/main."
        return f"Up to date with origin/main ({target[:8]})."
    except (OSError, subprocess.TimeoutExpired, RuntimeError) as error:
        return f"Update skipped. Using local version. {error}"


def notify(message: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, message, "MC2000 Chopper Control", 0x40)


def launch() -> int:
    import msvcrt

    # Hold the lock until the UI exits. Never update files underneath an
    # active controller, or open a second connection on a repeated click.
    with (VENV / "controller.lock").open("a+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            notify("MC2000 is already open or starting. Use its taskbar icon.")
            return 0
        status = update(ROOT)
        with LOG.open("w", encoding="utf-8") as log:
            print(status, file=log, flush=True)
            requirements = ROOT / "requirements.txt"
            installed = VENV / "installed-requirements.txt"
            if not installed.exists() or installed.read_bytes() != requirements.read_bytes():
                subprocess.run(
                    [str(PYTHON), "-m", "pip", "install", "--disable-pip-version-check",
                     "-r", str(requirements)],
                    cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                installed.write_bytes(requirements.read_bytes())
            subprocess.run(
                [str(PYTHONW), "-m", "mc2000"], cwd=ROOT, check=True,
                stdout=log, stderr=subprocess.STDOUT,
                env={**os.environ, "MC2000_UPDATE_STATUS": status},
            )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(launch())
    except Exception:
        with LOG.open("a", encoding="utf-8") as stream:
            traceback.print_exc(file=stream)
        notify(f"MC2000 could not run. See the log for details:\n{LOG}")
        raise SystemExit(1)
