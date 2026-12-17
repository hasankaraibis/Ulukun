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
from ulukun.devices import place  # noqa: E402
from ulukun.devices.family import Found, open_light  # noqa: E402
from ulukun.devices.serial_strip import DEFAULT_LAYOUT, SerialStrip  # noqa: E402
from ulukun.ui import add_light  # noqa: E402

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


HUB = {"type": "hue", "id": "hue:1", "name": "Philips Hue Bridge", "address": "192.168.1.20"}


def lamp(n: str, name: str, count: int = 1) -> dict:
    return {"type": "hue", "id": f"hue:1:{n}", "name": name, "hub": "hue:1", "light": n, "live": n, "count": count,
            "points": 5 if count > 1 else 0, "color": True, "kind": "Lamp"}


class PretendFinder:
    """Takes the place of the real search."""

    problems, running, progress = [], True, 0.7

    def __init__(self) -> None:
        def light(type_: str, name: str, where: str, **more) -> Found:
            entry = {"type": type_, "id": f"{type_}:{name}", "name": name, "address": "", "language": "elk"}
            return Found(type_, entry["id"], name, where, entry, **more)
        self.hits = [light("wled", "Shelf", "Wi-Fi 192.168.1.31", note="144 LEDs"), light("hue", "Philips Hue Bridge", "network 192.168.1.20", step="bridge"),
                     light("nanoleaf", "Shapes 4F2A", "Wi-Fi 192.168.1.44", step="hold"), light("govee", "Govee H618A", "Wi-Fi 192.168.1.52"),
                     light("bluetooth", "ELK-BLEDOM", "Bluetooth", strength=-52)]

    def start(self) -> "PretendFinder":
        return self

    def stop(self) -> None: ...

    def news(self) -> list[Found]:
        out, self.hits = self.hits, []
        return out


def main() -> None:
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ROOT / "assets" / "ulukun.ico")))
    from ulukun.engine import Engine
    from ulukun.ui import MainWindow
    eng = Engine()
    eng.cfg["hubs"]["hue:1"] = HUB
    eng.cfg["lights"] = [lamp("a", "Floor lamp", 5), lamp("b", "Light bar left"), lamp("c", "Light bar right"), lamp("d", "Ceiling lamp")]
    eng.devices = [SerialStrip("COM3", "SK0127", "0", DEFAULT_LAYOUT), G213Keyboard(b""), FourZoneKeyboard(b""),
                   *(open_light(e, eng.cfg) for e in eng.cfg["lights"])]
    for d in eng.devices:
        d._write = lambda c: None
        assert isinstance(d.leds[0], Led)
    eng.geo = {d.info.key: eng._make_geo(d) for d in eng.devices}
    eng.cfg["strip_layouts"]["0"] = dict(DEFAULT_LAYOUT)
    for n, where in (("a", place.LEFT), ("b", place.LEFT), ("c", place.RIGHT)):
        eng.set_place(f"hue:1:{n}", place=where)
    eng._sync_sources = lambda active: None
    eng.audio.bands = np.linspace(0.9, 0.4, BANDS).astype(np.float32)
    eng.screen._process(picture())
    w = MainWindow(eng)
    w.timer.stop()
    w.setWindowOpacity(0)
    w.resize(1200, 880)
    w.show()

    def shot(name: str, what=None) -> None:
        for i in range(40):
            eng.render_once(5 + i / 30, 1 / 30)
        w.tick()
        app.processEvents()
        w.tick()
        app.processEvents()
        (what or w).grab().save(str(ROOT / "docs" / f"{name}.png"))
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
    add_light.Finder = PretendFinder
    w.add_light()
    w.add_window.setWindowOpacity(0)
    w.add_window._tick()
    shot("add-light", w.add_window)
    w.add_window.close()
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
