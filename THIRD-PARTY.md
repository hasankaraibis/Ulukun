# Open source parts used by Ulukun

The installer contains these unmodified components. Their full license texts are in the `licenses` folder of the
installed app.

| Component | What it does | License |
|---|---|---|
| [Python](https://www.python.org) | runs the app | PSF-2.0 |
| [PySide6 / Qt](https://www.qt.io/qt-for-python) | window and tray icon | LGPL-3.0 / GPL-3.0 |
| [NumPy](https://numpy.org) | color math | BSD-3-Clause |
| [OpenCV](https://opencv.org) | image conversion | Apache-2.0 |
| [dxcam](https://github.com/ra1nty/DXcam) | screen capture | MIT |
| [comtypes](https://github.com/enthought/comtypes) | used by dxcam | MIT |
| [PyAudioWPatch](https://github.com/s0d3s/PyAudioWPatch) | listens to what the PC plays | Apache-2.0 |
| [pySerial](https://github.com/pyserial/pyserial) | talks to USB LED strips | BSD-3-Clause |
| [hidapi](https://github.com/trezor/cython-hidapi) | talks to keyboards | BSD-3-Clause |
| [PyInstaller](https://pyinstaller.org) | makes the .exe | GPL-2.0 with an exception for packaged apps |

The commands for 4-zone laptop keyboards (`ulukun/devices/ite8291.py`) were learned from
[OpenRGB](https://openrgb.org) (GPL-2.0-or-later).
