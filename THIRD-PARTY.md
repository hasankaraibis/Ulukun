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
| [Bleak](https://github.com/hbldh/bleak) | talks to Bluetooth lights | MIT |
| [PyWinRT](https://github.com/pywinrt/pywinrt) | used by Bleak | MIT |
| [PyInstaller](https://pyinstaller.org) | makes the .exe | GPL-2.0 with an exception for packaged apps |

The commands for 4-zone laptop keyboards (`ulukun/devices/ite8291.py`) were learned from
[OpenRGB](https://openrgb.org) (GPL-2.0-or-later).

## Where the languages of the other lights were learned
Ulukun's drivers are its own code. How the lights want to be spoken to was learned from the makers' public documents and
from these projects, with thanks:

| Lights | Described by |
|---|---|
| LIFX | [LAN protocol](https://lan.developer.lifx.com) and [public-protocol](https://github.com/LIFX/public-protocol) |
| WLED | [WLED documentation](https://kno.wled.ge) |
| Philips Hue | [Bifrost](https://github.com/chrivers/bifrost) (bridge and live light), [HueBLE](https://github.com/flip-dots/HueBLE) and [these notes](https://gist.github.com/shinyquagsire23/f7907fdf6b470200702e75a30135caf3) (Bluetooth) |
| Nanoleaf, Govee | their OpenAPI and LAN guides, [OpenRGB](https://openrgb.org), [Govee notes](https://github.com/egold555/Govee-Reverse-Engineering) |
| WiZ | [pywizlight](https://github.com/sbidy/pywizlight) |
| Yeelight | Yeelight's Inter-Operation Specification |
| Twinkly | [xled-docs](https://github.com/scrool/xled-docs) |
| Magic Home | [flux_led](https://github.com/lightinglibs/flux_led) |
| Bluetooth strips | [elkbledom](https://github.com/dave-code-ruiz/elkbledom), [Lotus Lantern notes](https://github.com/Rxflex/LotusLantern), [saberlight](https://github.com/madhead/saberlight), [zengge_lednetwf](https://github.com/8none1/zengge_lednetwf) |
| OpenRGB, Home Assistant | [OpenRGB SDK](https://gitlab.com/CalcProgrammer1/OpenRGB), [REST API](https://developers.home-assistant.io/docs/api/rest/) |
| DDP, sACN, Art-Net | [DDP](http://www.3waylabs.com/ddp/), ANSI E1.31, [Art-Net](https://art-net.org.uk) |
| Dynamic Lighting | USB HID Usage Tables, page "Lighting and Illumination" |
