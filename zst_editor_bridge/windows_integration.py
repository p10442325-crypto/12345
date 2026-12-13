"""Windows Paint.NET launching and per-user .zst file association."""
from __future__ import annotations

import os
from pathlib import Path
import sys

PROG_ID = "ZSTEditorBridge.ZstandardFile"
EXTENSION_KEY = r"Software\Classes\.zst"
PROG_ID_KEY = rf"Software\Classes\{PROG_ID}"
BACKUP_KEY = r"Software\ZSTEditorBridge\FileAssociation"
BACKUP_VALUE = "PreviousDefault"
BACKUP_HAD_VALUE = "HadPreviousDefault"


def build_paintnet_uri(payload: Path) -> str:
    """Build the officially supported Paint.NET protocol URI."""
    return f'paintdotnet:"{Path(payload).resolve()}"'


def launch_paintnet(payload: Path) -> None:
    """Open a DDS file through Paint.NET's registered protocol handler."""
    if os.name != "nt":
        raise OSError("The Paint.NET double-click integration is Windows-only.")
    os.startfile(build_paintnet_uri(payload))  # type: ignore[attr-defined]


def _pythonw_executable() -> Path:
    """Prefer pythonw so Explorer double-clicks do not open a console window."""
    executable = Path(sys.executable)
    candidate = executable.with_name("pythonw.exe")
    return candidate if candidate.is_file() else executable


def _notify_shell() -> None:
    """Ask Explorer to refresh file associations."""
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


def install_zst_association() -> str:
    """Register this package as the current user's .zst open handler."""
    if os.name != "nt":
        raise OSError("File association installation is available only on Windows.")

    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, EXTENSION_KEY) as extension:
        try:
            previous_default, _ = winreg.QueryValueEx(extension, "")
            had_previous = True
        except FileNotFoundError:
            previous_default = ""
            had_previous = False

        # Preserve the old association once, so uninstall can restore it.
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, BACKUP_KEY) as backup:
            try:
                winreg.QueryValueEx(backup, BACKUP_HAD_VALUE)
                backup_exists = True
            except FileNotFoundError:
                backup_exists = False
            if not backup_exists:
                winreg.SetValueEx(
                    backup, BACKUP_HAD_VALUE, 0, winreg.REG_DWORD,
                    1 if had_previous else 0,
                )
                if had_previous:
                    winreg.SetValueEx(
                        backup, BACKUP_VALUE, 0, winreg.REG_SZ,
                        str(previous_default),
                    )

        winreg.SetValueEx(extension, "", 0, winreg.REG_SZ, PROG_ID)

    command = (
        f'"{_pythonw_executable()}" -m zst_editor_bridge.cli open "%1"'
    )
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, PROG_ID_KEY) as prog_id:
        winreg.SetValueEx(prog_id, "", 0, winreg.REG_SZ, "ZST Editor Bridge (Paint.NET)")
    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER, PROG_ID_KEY + r"\shell\open\command"
    ) as command_key:
        winreg.SetValueEx(command_key, "", 0, winreg.REG_SZ, command)

    _notify_shell()
    return command


def uninstall_zst_association() -> bool:
    """Remove our association and restore the user's previous default when possible."""
    if os.name != "nt":
        raise OSError("File association removal is available only on Windows.")

    import winreg

    restored = False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, BACKUP_KEY, 0, winreg.KEY_READ
        ) as backup:
            had_previous, _ = winreg.QueryValueEx(backup, BACKUP_HAD_VALUE)
            previous_default = ""
            if had_previous:
                previous_default, _ = winreg.QueryValueEx(backup, BACKUP_VALUE)
    except FileNotFoundError:
        had_previous = 0
        previous_default = ""

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, EXTENSION_KEY, 0, winreg.KEY_READ
        ) as extension:
            current_default, _ = winreg.QueryValueEx(extension, "")
        if current_default == PROG_ID:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, EXTENSION_KEY, 0, winreg.KEY_SET_VALUE
            ) as extension:
                if had_previous:
                    winreg.SetValueEx(
                        extension, "", 0, winreg.REG_SZ, previous_default
                    )
                    restored = True
                else:
                    try:
                        winreg.DeleteValue(extension, "")
                    except FileNotFoundError:
                        pass
    except FileNotFoundError:
        pass

    for key in (
        PROG_ID_KEY + r"\shell\open\command",
        PROG_ID_KEY + r"\shell\open",
        PROG_ID_KEY + r"\shell",
        PROG_ID_KEY,
        BACKUP_KEY,
    ):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except FileNotFoundError:
            pass

    _notify_shell()
    return restored
