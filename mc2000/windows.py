"""Windows taskbar identity and per-user Start menu shortcut."""

from pathlib import Path

import pythoncom
from win32com.propsys import propsys, pscon
from win32com.shell import shell, shellcon


def install_shortcut(app_id: str, icon: Path) -> Path:
    root = icon.parent.parent
    programs = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAMS, None, 0))
    path = programs / "MC2000 Chopper Control.lnk"
    target = root / ".venv" / "Scripts" / "pythonw.exe"
    args = f'"{root / "launcher.py"}"'
    link = pythoncom.CoCreateInstance(
        shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
    )
    file = link.QueryInterface(pythoncom.IID_IPersistFile)
    if path.exists():
        file.Load(str(path), 2)  # STGM_READWRITE to update the previous launcher.
        properties = link.QueryInterface(propsys.IID_IPropertyStore)
        if properties.GetValue(pscon.PKEY_AppUserModel_ID).GetValue() != app_id:
            raise FileExistsError(f"Unrelated shortcut already exists at {path}")
        if (Path(link.GetPath(0)[0]) == target and link.GetArguments() == args
                and Path(link.GetWorkingDirectory()) == root
                and Path(link.GetIconLocation()[0]) == icon):
            return path
    link.SetPath(str(target))
    link.SetArguments(args)
    link.SetWorkingDirectory(str(root))
    link.SetIconLocation(str(icon), 0)
    link.SetDescription("Update from main and launch MC2000 Chopper Control")
    properties = link.QueryInterface(propsys.IID_IPropertyStore)
    properties.SetValue(
        pscon.PKEY_AppUserModel_ID, propsys.PROPVARIANTType(app_id, pythoncom.VT_LPWSTR)
    )
    properties.Commit()
    file.Save(str(path), 1)
    return path
