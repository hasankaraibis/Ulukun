"""Live preview of all devices, the on-screen capture-area overlay, and the app icon."""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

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
    q = QColor(*[int(v * 255) for v in np.clip(c, 0, 1)])
    q.setAlpha(alpha)
    return q


def capture_regions(engine: Engine, dev):
    """Normalised screen rectangles each LED of `dev` reads (None if capture isn't running)."""
    if not engine.screen.running or engine.effect_name_for(dev.info.key) != SCREEN_SYNC:
        return None, None
    v = engine.device_effect(dev.info.key).v
    return engine.screen.regions(dev.leds, v["depth"], v["spread"])


class Preview(QWidget):
    """Your screen with the strip around it, plus a bar for every other device."""

    def __init__(self, engine: Engine, min_h: int = 200) -> None:
        super().__init__()
        self.engine = engine
        self.setMinimumHeight(min_h)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        devs = self.engine.devices
        W, H = self.width(), self.height()
        if not devs:
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.rect(), Qt.AlignCenter, "No lights found")
            return
        strips = [d for d in devs if d.info.kind == "LED Strip"]
        others = [d for d in devs if d.info.kind != "LED Strip"]
        side_w = min(260, W * 0.34) if others else 0
        avail_w = W - side_w - 60
        sh = min(H - 44, avail_w * 9 / 16)
        sw = sh * 16 / 9
        sx, sy = 26 + (avail_w - sw) / 2, 22
        # wall glow: blurred-ish halo from the strip colors
        for d in strips:
            cols = self.engine.last_colors.get(d.info.key)
            if cols is None:
                continue
            for i, led in enumerate(d.leds):
                x = sx + led.sx * sw
                y = sy + led.sy * sh
                if i >= len(cols) or float(np.max(cols[i])) < 0.08:
                    continue
                p.setPen(Qt.NoPen)
                p.setBrush(_qc(cols[i], 38))
                p.drawEllipse(QRectF(x - 26, y - 26, 52, 52))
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
            cols = self.engine.last_colors.get(d.info.key)
            if self.engine.effect_name_for(d.info.key) == SCREEN_SYNC:
                rects, _pic = capture_regions(self.engine, d)
                if rects is not None:   # faint boxes: the screen area each LED copies
                    for i, (x0, y0, x1, y1) in enumerate(rects):
                        c = cols[i] if cols is not None and i < len(cols) else np.zeros(3)
                        p.setBrush(_qc(c, 70))
                        p.setPen(Qt.NoPen)
                        p.drawRect(QRectF(sx + x0 * sw, sy + y0 * sh, (x1 - x0) * sw, (y1 - y0) * sh))
            for i, led in enumerate(d.leds):
                x = sx + led.sx * sw + (-10 if led.side == "left" else 10 if led.side == "right" else 0)
                y = sy + led.sy * sh + (-9 if led.side == "top" else 9 if led.side == "bottom" else 0)
                c = cols[i] if cols is not None and i < len(cols) else np.zeros(3)
                p.setPen(Qt.NoPen)
                p.setBrush(_qc(c))
                p.drawEllipse(QRectF(x - 3.5, y - 3.5, 7, 7))
        # keyboards etc.
        ox, oy = W - side_w - 10, 22
        for d in others:
            cols = self.engine.last_colors.get(d.info.key)
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.ui_font(8))
            p.drawText(QRectF(ox, oy, side_w, 16), Qt.AlignLeft, d.info.name)
            bh = 34
            p.setPen(QPen(QColor(theme.BORDER), 1))
            p.setBrush(QColor(theme.SURFACE2))
            p.drawRoundedRect(QRectF(ox, oy + 18, side_w, bh), 6, 6)
            if cols is not None:
                n = len(d.leds)
                gap = 4
                zw = (side_w - 8 - gap * (n - 1)) / max(1, n)
                for i in range(n):
                    p.setPen(Qt.NoPen)
                    p.setBrush(_qc(cols[i]))
                    p.drawRoundedRect(QRectF(ox + 4 + i * (zw + gap), oy + 22, zw, bh - 8), 4, 4)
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
        for d in [d for d in self.engine.devices if d.info.kind == "LED Strip"]:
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
                if i % 5 == 0 or i == len(rects) - 1:
                    p.setPen(QColor("white"))
                    p.drawText(r, Qt.AlignCenter, str(i + 1))
