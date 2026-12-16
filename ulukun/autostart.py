"""Start with Windows: a shortcut in the user's Startup folder (also listed in Task Manager > Startup apps)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STARTUP = Path(os.environ.get("APPDATA", Path.home())) / "Microsoft" / "Windows" / "Start Menu" / "Programs" \
    / "Startup" / "Ulukun.lnk"


def command() -> tuple[Path, str, Path]:
    """(program, arguments, folder) that start this copy of Ulukun without a console window."""
    if getattr(sys, "frozen", False):                        # the installed Ulukun.exe
        exe = Path(sys.executable)
        return exe, "", exe.parent
    pyw = Path(sys.executable).with_name("pythonw.exe")      # running from the source code
    return pyw, f'"{ROOT / "run_ulukun.pyw"}"', ROOT


def create_shortcut(lnk: Path, minimized: bool = False) -> None:
    target, args, folder = command()
    args = f"{args} --minimized".strip() if minimized else args
    icon = target if getattr(sys, "frozen", False) else ROOT / "assets" / "ulukun.ico"
    ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
          "$s.TargetPath = $env:TGT; $s.Arguments = $env:ARGS; $s.WorkingDirectory = $env:WD;"
          "$s.IconLocation = $env:ICO; $s.Description = 'Ulukun'; $s.Save()")
    env = dict(os.environ, LNK=str(lnk), TGT=str(target), ARGS=args, WD=str(folder), ICO=f"{icon},0")
    lnk.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, env=env, creationflags=0x08000000)


def is_enabled() -> bool:
    return STARTUP.exists()


def set_enabled(on: bool) -> None:
    if on:
        create_shortcut(STARTUP, minimized=True)
    else:
        STARTUP.unlink(missing_ok=True)
