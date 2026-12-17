"""Renders the README screenshots into docs/, with pretend lights and temporary settings.

Run:  python tools/make_screenshots.py     (the windows stay invisible)
"""
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QIcon  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ulukun import config, hotkeys  # noqa: E402
from ulukun.audio import BANDS  # noqa: E402
from ulukun.devices.base import Led  # noqa: E402
from ulukun.devices.g213 import G213Keyboard  # noqa: E402
from ulukun.devices.ite8291 import FourZoneKeyboard  # noqa: E402
from ulukun.devices.serial_strip import DEFAULT_LAYOUT, SerialStrip  # noqa: E402

config.PATH = Path(tempfile.mkdtemp()) / "config.json"
hotkeys.register = lambda hwnd, active: []


def picture() -> np.ndarray:
    """A made-up sunset, so the preview has something to copy."""
    y, x = np.mgrid[0:1080, 0:1920].astype(np.float32)
    y, x = y / 1080, x / 1920
    sun = np.exp(-(((x - 0.7) * 1.8) ** 2 + (y - 0.55) ** 2) * 9)
    img = np.stack([40 + 190 * (1 - abs(y - 0.5)) * x + 120 * sun, 40 + 70 * x * (1 - y) + 110 * sun,
                    150 * (1 - x) + 60 * y], axis=-1)
    return np.clip(img, 0, 255).astype(np.uint8)


def main() -> None:
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ROOT / "assets" / "ulukun.ico")))
    from ulukun.engine import Engine
    from ulukun.ui import MainWindow
    eng = Engine()
    eng.devices = [SerialStrip("COM3", "SK0127", "0", DEFAULT_LAYOUT), G213Keyboard(b""), FourZoneKeyboard(b"")]
    for d in eng.devices:
        d._write = lambda c: None
        assert isinstance(d.leds[0], Led)
    eng.geo = {d.info.key: eng._make_geo(d) for d in eng.devices}
    eng.cfg["strip_layouts"]["0"] = dict(DEFAULT_LAYOUT)
    eng._sync_sources = lambda active: None
    eng.audio.bands = np.linspace(0.9, 0.4, BANDS).astype(np.float32)
    eng.screen._process(picture())
    w = MainWindow(eng)
    w.timer.stop()
    w.setWindowOpacity(0)
    w.resize(1200, 880)
    w.show()

    def shot(name: str) -> None:
        for i in range(40):
            eng.render_once(5 + i / 30, 1 / 30)
        w.tick()
        app.processEvents()
        w.tick()
        app.processEvents()
        w.grab().save(str(ROOT / "docs" / f"{name}.png"))
        print("docs/" + name + ".png")

    w.apply_mode("cinema")
    shot("home")
    w.home.pager.go(1, animate=False)
    w.apply_effect("Rainbow River")
    shot("effects-slider")
    w.home.pager.go(0, animate=False)
    w.set_view("Advanced")
    w.go(1)
    shot("effects")
    w.open_strip_setup(eng.devices[0].info.key)
    shot("strip-setup")
    if "--all" in sys.argv:                     # more views, for checking the layout
        w.go(4)
        shot("x-settings")
        w.set_view("Basic")
        eng.cfg["strip_layouts"].clear()
        w.refresh_all()
        shot("x-not-set-up")
        eng.devices, eng.geo = [], {}
        w.rescan = lambda *a, **k: None
        w.devices.rebuild()
        w.home.rebuild_chips()
        w.refresh_all()
        shot("x-no-lights")
    w.tray.hide()


if __name__ == "__main__":
    main()
