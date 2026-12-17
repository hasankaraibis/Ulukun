# Ulukun

Lights that follow your screen, your music or your mood. Ulukun is a free Windows app for the LED strip behind your
monitor and your RGB keyboards.

![Ulukun's home screen in Cinema mode](docs/home.png)

## What it does
- **Cinema and Gaming modes** copy the colors at the edges of your screen onto the wall. Black bars in movies are
  detected and skipped, dark scenes stay dark, and scene cuts are followed at once.
- **Six quick modes:** Cinema, Day, Rest, Gaming, Music and Focus. Adjust any of them and your changes are kept.
- **23 effects**, from a single color to rainbows, rain, thunderstorms and music.
- **One setup for everything, or one per device:** for example Cinema on the strip and a calm color on the keyboard.
- **Shortcuts that work anywhere:** Ctrl+Alt+1 to 6 for the modes, Ctrl+Alt+L for on/off, Ctrl+Alt+↑/↓ for
  brightness. Change any of them, and give your favorite effects their own.
- **Optional automation:** Cinema when a video goes fullscreen, lights off when the PC locks or sleeps, a calmer mode
  in the evening.
- **Every setting has an ⓘ** that explains it in plain words.
- No account, no ads, and nothing is sent anywhere.

| | |
|---|---|
| ![Quick effects](docs/effects-slider.png) | ![All effects](docs/effects.png) |

## Supported lights
This is an early version. It has been tested with exactly these:

| Light | Tested with |
|---|---|
| USB LED strips for monitors with a model number starting with **SK** | Skydimo SK0127 (65 LEDs) |
| **G213** gaming keyboard, 5 light zones (USB `046D:C336`) | Logitech G213 |
| Laptop keyboards with an **ITE 8291** light controller, revision 2, 4 zones (USB `048D:CE00`) | one laptop |

Other SK strips should work after you enter their LED counts, but nobody has tried yet. If you do, please open an
issue and tell how it went. Support for more lights is planned.

Ulukun is an independent project. It is not affiliated with or endorsed by Skydimo, Logitech or any other brand named
here; the names only say what it was tested with.

## Install
1. Download `Ulukun-Setup-….exe` from the [latest release](../../releases).
2. Run it. It needs 64-bit Windows 10 (version 2004 or newer) or Windows 11, and no administrator rights.
3. Windows may say **"Windows protected your PC"**. That appears for every new app without a paid signature. If you
   downloaded it from this page, click *More info*, then *Run anyway*. If you'd rather not, you can
   [build it yourself](#build-it-yourself).
4. With an LED strip, click **Set up LED strip** on the home screen and enter how many LEDs are on each side. The strip
   shows a test picture while you do it.

![Strip setup with a test picture](docs/strip-setup.png)

Closing the window hides Ulukun next to the clock; right-click its icon to quit. To remove it, use Windows Settings →
Apps. Your settings are in `%USERPROFILE%\.ulukun`.

## If something doesn't work
- **The LED strip isn't found:** close other lighting apps, because only one app can use a strip at a time. Then press
  *Rescan devices* on the Devices page.
- **A keyboard doesn't follow:** close its maker's own app, or turn off lighting in it.
- **Anything else:** open an issue and attach `%USERPROFILE%\.ulukun\ulukun.log`. It lists your lights and any errors.
  Have a look at it first; it can contain folder names from your PC.

Ulukun looks for strips only on USB serial devices with a CH340 or CP210x chip. Other things use these chips too, so
each one is asked once who it is and then left alone, unless you press *Rescan devices*.

## Build it yourself
You need [Python 3.13](https://www.python.org) and, for the installer, [Inno Setup 6](https://jrsoftware.org/isinfo.php).

Run from source:
```powershell
python -m pip install -r requirements.txt
python run_ulukun.pyw
```
Run the tests (they use pretend lights and temporary settings):
```powershell
python tests/test_effects.py
python tests/test_devices.py
python tests/test_ui.py
```
Make the installer (it ends up in `dist`):
```powershell
powershell -ExecutionPolicy Bypass -File build\build.ps1
```

| Folder | Contents |
|---|---|
| `ulukun/` | effects, modes, screen capture, sound, automation |
| `ulukun/devices/` | one file per kind of light; start here to add another |
| `ulukun/ui/` | the window |
| `build/`, `tools/` | installer, icon and screenshots |

## License
Ulukun is free software under the [GNU General Public License v3.0](LICENSE) or later: use it, change it and share it,
as long as versions you share stay open under the same license. It comes without any warranty.

The commands for the laptop keyboard were learned from the [OpenRGB](https://openrgb.org) project. The other open
source parts are listed in [THIRD-PARTY.md](THIRD-PARTY.md).
