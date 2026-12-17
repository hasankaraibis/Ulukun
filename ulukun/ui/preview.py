"""Live preview of all devices, the on-screen capture-area overlay, and the app icon."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ..devices import PlacedDevice, place
from ..engine import Engine
from ..modes import SCREEN_SYNC
from . import theme


def app_icon(on: bool = True) -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    for i, c in enumerate(["#ff4d6d", "#ffb703", "#3ddc84", "#3d8bff"] if on else ["#555"] * 4):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c))
        p.drawRoundedRect(6 + i * 13, 10, 10, 44, 4, 4)
    p.end()
    return QIcon(pm)


def _qc(c, alpha: int = 255) -> QColor:
    q = QColor(*[min(255, max(0, int(v * 255))) for v in c])
    q.setAlpha(alpha)
    return q


def capture_regions(engine: Engine, dev):
    """Normalised screen rectangles each LED of `dev` reads (None if capture isn't running)."""
    if not engine.screen.running or engine.effect_name_for(dev.info.key) != SCREEN_SYNC:
        return None, None
    v = engine.device_effect(dev.info.key).v
    return engine.screen.regions(dev.leds, v["depth"], v["spread"])


class Preview(QWidget):
    """Your screen with the strip and the lamps around it, plus a line for every other light."""

    STEP = 34              # pixels between two lamps on the same side

    def __init__(self, engine: Engine, min_h: int = 200) -> None:
        super().__init__()
        self.engine = engine
        self.setMinimumHeight(min_h)
        self._seen = None

    def refresh(self) -> None:
        """Draw again if it would look different now."""
        e, c = self.engine, self.engine.screen.crop
        now = [e.screen.running, c.top, c.left, e.screen._shape]
        for d in e.devices:
            k = d.info.key
            name = e.effect_name_for(k)
            v = e.device_effect(k).v if name == SCREEN_SYNC else {}
            now.append((k, d.info.name, name, id(d.leds), v.get("depth"), v.get("spread"), (self._colors(d) * 255).astype(np.uint8).tobytes()))
        if now != self._seen:
            self._seen = now
            self.update()

    def _sorted(self) -> tuple[list, dict[str, list], list]:
        """(strips round the screen, lamps by the side they stand on, everything else)"""
        strips, sides, others = [], {s: [] for s in ("left", "right", "top", "bottom")}, []
        for d in self.engine.devices:
            side = place.SIDE_OF.get(d.placement["place"]) if isinstance(d, PlacedDevice) else None
            if self.engine.layout(d.info.key) is not None or (side is None and d.info.kind == "LED Strip" and not isinstance(d, PlacedDevice)):
                strips.append(d)
            elif side and d.info.kind != "Keyboard":
                sides[side].append(d)
            else:
                others.append(d)
        return strips, sides, others

    def _colors(self, d) -> np.ndarray:
        cols = self.engine.last_colors.get(d.info.key)
        return np.clip(cols, 0, 1) if cols is not None and len(cols) == len(d.leds) else np.zeros((len(d.leds), 3))

    @staticmethod
    def _glow(p, x: float, y: float, c, size: float = 26) -> None:
        if max(c) >= 0.08:
            p.setPen(Qt.NoPen)
            p.setBrush(_qc(c, 38))
            p.drawEllipse(QRectF(x - size, y - size, 2 * size, 2 * size))

    def _lamp(self, p, d, x: float, y: float, long: float, upright: bool) -> None:
        """A lamp at x, y: a dot, or a bar with its colors in a row."""
        cols, n = self._colors(d), len(d.leds)
        self._glow(p, x, y, cols.mean(axis=0), 30)
        p.setPen(QPen(QColor(theme.BORDER), 1))
        if n == 1:
            p.setBrush(_qc(cols[0]))
            p.drawEllipse(QRectF(x - 9, y - 9, 18, 18))
            return
        for led, c in zip(d.leds, cols.tolist()):
            at = (led.y if upright else led.x) - 0.5
            size = long / max(4, min(n, 12)) + 1
            p.setPen(Qt.NoPen)
            p.setBrush(_qc(c))
            if d.shape == "map":                                 # panels: each at its own position
                p.drawRoundedRect(QRectF(x + (led.x - 0.5) * 44 - 3, y + (led.y - 0.5) * 44 - 3, 6, 6), 2, 2)
            elif upright:
                p.drawRoundedRect(QRectF(x - 5, y + at * long - size / 2, 10, size), 3, 3)
            else:
                p.drawRoundedRect(QRectF(x + at * long - size / 2, y - 5, size, 10), 3, 3)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        if not self.engine.devices:
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, "No lights yet")
            return
        strips, sides, others = self._sorted()
        side_w = min(260, W * 0.34) if others else 0
        first = 42 if strips else 26                             # the nearest lamp, outside the strip's glow
        left, right = (first + self.STEP * len(sides[s]) - (0 if sides[s] else first - 26) for s in ("left", "right"))
        above, below = (first + self.STEP * len(sides[s]) - (0 if sides[s] else first - 22) for s in ("top", "bottom"))
        avail_w = W - side_w - left - right - 18
        sh = max(30.0, min(H - above - below, avail_w * 9 / 16))
        sw = sh * 16 / 9
        sx, sy = left + (avail_w - sw) / 2, above + (H - above - below - sh) / 2
        # wall glow: blurred-ish halo from the strip colors
        for d in strips:
            for led, c in zip(d.leds, self._colors(d).tolist()):
                self._glow(p, sx + led.sx * sw, sy + led.sy * sh, c)
        # the screen
        p.setPen(QPen(QColor(theme.BORDER), 1))
        p.setBrush(QColor("#0b0c0f"))
        p.drawRoundedRect(QRectF(sx, sy, sw, sh), 8, 8)
        crop = self.engine.screen.crop if self.engine.screen.running else None
        if crop and (crop.top or crop.left):
            h, w = self.engine.screen._shape
            if h and w:
                p.setPen(QColor(theme.MUTED))
                p.drawText(QRectF(sx, sy, sw, sh), Qt.AlignCenter, "black bars detected")
        for d in strips:
            cols = self._colors(d).tolist()
            if self.engine.effect_name_for(d.info.key) == SCREEN_SYNC:
                rects, _pic = capture_regions(self.engine, d)
                if rects is not None:   # faint boxes: the screen area each LED copies
                    for (x0, y0, x1, y1), c in zip(rects, cols):
                        p.setBrush(_qc(c, 70))
                        p.setPen(Qt.NoPen)
                        p.drawRect(QRectF(sx + x0 * sw, sy + y0 * sh, (x1 - x0) * sw, (y1 - y0) * sh))
            for led, c in zip(d.leds, cols):
                x = sx + led.sx * sw + (-10 if led.side == "left" else 10 if led.side == "right" else 0)
                y = sy + led.sy * sh + (-9 if led.side == "top" else 9 if led.side == "bottom" else 0)
                p.setPen(Qt.NoPen)
                p.setBrush(_qc(c))
                p.drawEllipse(QRectF(x - 3.5, y - 3.5, 7, 7))
        for side, lamps in sides.items():
            for i, d in enumerate(lamps):
                out = first + self.STEP * i
                upright = d.shape == "line" and d.placement["runs"] in (place.UP, place.DOWN)
                x, y = {"left": (sx - out, sy + sh / 2), "right": (sx + sw + out, sy + sh / 2),
                        "top": (sx + sw / 2, sy - out), "bottom": (sx + sw / 2, sy + sh + out)}[side]
                self._lamp(p, d, x, y, (sh if upright else min(sw, 120)) * 0.7, upright)
        # keyboards, lamps somewhere in the room, PC parts ...
        ox, oy = W - side_w - 10, 22.0
        row = max(26.0, min(64.0, (H - 30) / max(1, len(others))))
        for d in others:
            cols = self._colors(d)
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.ui_font(8))
            name = p.fontMetrics().elidedText(d.info.name, Qt.ElideRight, int(side_w) - 28)
            if len(d.leds) == 1:
                self._glow(p, ox + 9, oy + 9, cols[0], 16)
                p.setPen(QPen(QColor(theme.BORDER), 1))
                p.setBrush(_qc(cols[0]))
                p.drawEllipse(QRectF(ox + 2, oy + 2, 14, 14))
                p.setPen(QColor(theme.MUTED))
                p.drawText(QRectF(ox + 24, oy, side_w - 24, 18), Qt.AlignLeft | Qt.AlignVCenter, name)
                oy += min(row, 28)
                continue
            p.drawText(QRectF(ox, oy, side_w, 16), Qt.AlignLeft, name)
            bh = max(8.0, min(34.0, row - 24))
            p.setPen(QPen(QColor(theme.BORDER), 1))
            p.setBrush(QColor(theme.SURFACE2))
            p.drawRoundedRect(QRectF(ox, oy + 18, side_w, bh), 6, 6)
            n = min(len(cols), 48)                               # enough to see the colors of hundreds of keys
            some = cols[np.linspace(0, len(cols) - 1, n).round().astype(int)]
            gap = 4 if n <= 8 else 0
            zw = (side_w - 8 - gap * (n - 1)) / n
            p.setPen(Qt.NoPen)
            for i, c in enumerate(some.tolist()):
                p.setBrush(_qc(c))
                p.drawRoundedRect(QRectF(ox + 4 + i * (zw + gap), oy + 22, zw + (0 if gap else 0.6), bh - 8), *((4, 4) if gap else (0, 0)))
            oy += bh + 30


class CaptureOverlay(QWidget):
    """Transparent, click-through window over the captured monitor that outlines the area each
    strip LED copies. It is excluded from screen capture, so it doesn't change the colors."""

    def __init__(self, engine: Engine) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput)
        self.engine = engine
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)

    def start(self) -> None:
        screens = QApplication.screens()
        primary = QApplication.primaryScreen()
        label = self.engine.cfg.get("screen", "Main")
        target = primary if label.startswith("Main") else next((s for s in screens if s is not primary), primary)
        self.setGeometry(target.geometry())
        self.show()
        try:  # WDA_EXCLUDEFROMCAPTURE: invisible to DXGI capture, so it never tints the LEDs
            import ctypes
            ctypes.windll.user32.SetWindowDisplayAffinity(int(self.winId()), 0x11)
        except Exception:
            pass
        self.timer.start(100)

    def stop(self) -> None:
        self.timer.stop()
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        banner = QRectF(W / 2 - 330, H * 0.42, 660, 64)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(banner, 10, 10)
        p.setPen(QColor("white"))
        msg = ("Each box is the part of the screen one LED copies (filled with that LED's color).\n"
               "Click 'Show capture areas on my screen' again to hide.")
        if not self.engine.screen.running:
            msg = "Screen capture isn't running: choose Cinema, Gaming or the Screen Sync effect first."
        p.drawText(banner, Qt.AlignCenter, msg)
        for d in [d for d in self.engine.devices if d.info.kind != "Keyboard" and d.leds[0].side != "whole"]:
            rects, picture = capture_regions(self.engine, d)
            if rects is None:
                continue
            cols = self.engine.last_colors.get(d.info.key)
            px0, py0, px1, py1 = picture
            if (px0, py0, px1, py1) != (0, 0, 1, 1):
                p.setPen(QPen(QColor(255, 210, 0, 230), 3, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(QRectF(px0 * W, py0 * H, (px1 - px0) * W, (py1 - py0) * H))
                p.drawText(QRectF(px0 * W, py0 * H + 6, (px1 - px0) * W, 20), Qt.AlignHCenter,
                           "black bars detected: only the picture inside the yellow line is used")
            for i, (x0, y0, x1, y1) in enumerate(rects):
                c = cols[i] if cols is not None and i < len(cols) else np.zeros(3)
                p.setBrush(_qc(c, 110))
                p.setPen(QPen(QColor(255, 255, 255, 150), 1))
                r = QRectF(x0 * W, y0 * H, (x1 - x0) * W, (y1 - y0) * H)
                p.drawRect(r)
                if len(rects) == 1 or i % 5 == 0 or i == len(rects) - 1:
                    p.setPen(QColor("white"))
                    p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, d.info.name if len(rects) == 1 else str(i + 1))
