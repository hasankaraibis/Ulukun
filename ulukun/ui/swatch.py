"""Small pictures of what an effect looks like, rendered by the effect itself."""
from __future__ import annotations

import math
from functools import lru_cache

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap

from ..audio import BANDS
from ..effects import BY_NAME, Geo
from . import theme


class _FakeAudio:
    def __init__(self):
        self.bands = (0.35 + 0.6 * np.abs(np.sin(np.linspace(0, 5, BANDS)))).astype(np.float32)
        self.level, self.bass, self.mid, self.treble, self.beat = 0.7, 0.8, 0.5, 0.4, 0.6


class _Ctx:
    def __init__(self, t):
        self.t, self.dt, self.screen, self.audio = t, 1 / 30, None, _FakeAudio()


@lru_cache(maxsize=64)
def swatch_pixmap(name: str, w: int = 132, h: int = 44) -> QPixmap:
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    n = 48
    u = (np.arange(n) + 0.5) / n
    xy = np.stack([u, np.full(n, 0.5)], axis=1).astype(np.float32)
    cols = None
    if name == "Screen Sync":
        g = QLinearGradient(0, 0, w, 0)
        for t, c in [(0, "#ff4d6d"), (0.35, "#ffb703"), (0.7, "#3d8bff"), (1, "#14c8b4")]:
            g.setColorAt(t, QColor(c))
        p.setBrush(g)
    elif name == "Off":
        p.setBrush(QColor("#0b0c0f"))
    else:
        try:
            eff = BY_NAME[name]()
            geo = Geo(xy=xy, u=u.astype(np.float32), leds=[], key="swatch")
            for k in range(40):                 # let particle effects populate
                cols = eff.render(_Ctx(2.0 + k / 30), geo)
            cols = np.clip(cols, 0, 1)
            peak = float(cols.max())
            if peak < 0.02:                     # nothing lit at this instant: show the effect's color
                q = QColor(BY_NAME[name]().v.get("color1", "#5a6070"))
                cols = np.tile([q.redF(), q.greenF(), q.blueF()], (n, 1)) * np.linspace(0.25, 1, n)[:, None]
            else:
                cols = cols / peak              # thumbnails show the colors, not the brightness
        except Exception:
            cols = np.full((n, 3), 0.3)
    p.setPen(Qt.NoPen)
    if cols is None:
        p.drawRoundedRect(0, 0, w, h, 8, 8)
    else:
        p.setBrush(QColor(theme.SURFACE2))
        p.drawRoundedRect(0, 0, w, h, 8, 8)
        seg = w / n
        for i in range(n):
            p.setBrush(QColor(*[int(v * 255) for v in cols[i]]))
            p.drawRect(int(i * seg), 0, math.ceil(seg) + 1, h)
    p.end()
    return pm
