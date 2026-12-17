# PyInstaller recipe. Use build/build.ps1, which also makes the installer.
import importlib.metadata
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                 VarStruct, VSVersionInfo)

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'__version__ = "([\d.]+)"', (ROOT / "ulukun" / "__init__.py").read_text("utf-8"))[1]
nums = tuple(int(x) for x in (VERSION + ".0.0.0").split(".")[:4])


def info(description):
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=nums, prodvers=nums),
        kids=[StringFileInfo([StringTable("040904B0", [StringStruct("ProductName", "Ulukun"),
                                                       StringStruct("FileDescription", description),
                                                       StringStruct("FileVersion", VERSION),
                                                       StringStruct("ProductVersion", VERSION)])]),
              VarFileInfo([VarStruct("Translation", [1033, 1200])])])


# the license texts of everything that gets packaged
licenses = [(str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/Python")]
for name in ("PySide6_Essentials", "shiboken6", "numpy", "opencv-python-headless", "dxcam", "comtypes", "PyAudioWPatch",
             "pyserial", "hidapi", "bleak", "winrt-runtime"):
    dist = importlib.metadata.distribution(name)
    for f in dist.files or []:
        if re.search(r"dist-info.*(LICEN[SC]E|COPYING|METADATA)", str(f), re.I):
            licenses.append((str(dist.locate_file(f)), str(Path("licenses") / name / Path(*f.parts[1:]).parent)))

a = Analysis(
    [str(ROOT / "run_ulukun.pyw")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "assets" / "ulukun.ico"), "assets"), (str(ROOT / "assets" / "down.png"), "assets"), (str(ROOT / "LICENSE"), "."),
           (str(ROOT / "THIRD-PARTY.md"), "."), *licenses],
    # dxcam loads cv2 by name, and Ulukun its drivers; bleak picks its Windows part while running
    hiddenimports=["cv2", *collect_submodules("dxcam"), *collect_submodules("ulukun"), *collect_submodules("bleak.backends.winrt"),
                   *collect_submodules("winrt")],
    excludes=["tkinter", "unittest", "pydoc", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL", "PySide6.QtSvg",
              "PySide6.QtPdf", "PySide6.QtTest"],
)
# parts of Qt and OpenCV that Ulukun doesn't use
DROP = re.compile(r"opengl32sw|opencv_videoio_ffmpeg|Qt6(Quick|Qml|Pdf|Svg|VirtualKeyboard|OpenGL)|translations[\\/]", re.I)
a.binaries = [b for b in a.binaries if not DROP.search(b[0])]
a.datas = [d for d in a.datas if not DROP.search(d[0])]
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name="Ulukun", console=False, upx=False,
          icon=str(ROOT / "assets" / "ulukun.ico"), version=info("Ulukun"))

# the `ulukun` command and AI connection: a small console program next to it, without Qt and numpy
c = Analysis([str(ROOT / "run_cli.py")], pathex=[str(ROOT)], hiddenimports=["ulukun.mcp"],
             excludes=["tkinter", "unittest", "pydoc", "PySide6", "numpy", "cv2"])
cli = EXE(PYZ(c.pure), c.scripts, exclude_binaries=True, name="ulukun-cli", console=True, upx=False,
          icon=str(ROOT / "assets" / "ulukun.ico"), version=info("Ulukun command"))
COLLECT(exe, cli, a.binaries, a.datas, c.binaries, c.datas, upx=False, name="Ulukun")
