"""Draws assets/ulukun.ico and the small arrow of drop-down lists. Run:  python tools/make_icon.py"""
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter, QPen, QPixmap

ASSETS = Path(__file__).resolve().parent.parent / "assets"


def save(pm: QPixmap, name: str, kind: str) -> None:
    ASSETS.mkdir(exist_ok=True)
    if not pm.save(str(ASSETS / name), kind):
        raise SystemExit(f"could not write {name}")


def icon() -> None:
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    bg = QLinearGradient(0, 0, 256, 256)
    bg.setColorAt(0, QColor("#1d212a"))
    bg.setColorAt(1, QColor("#0e1014"))
    p.setPen(Qt.NoPen)
    p.setBrush(bg)
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)
    for i, c in enumerate(["#ff4d6d", "#ffb703", "#3ddc84", "#3d8bff"]):
        p.setBrush(QColor(c))
        p.drawRoundedRect(QRectF(46 + i * 44, 52, 32, 152), 16, 16)
    p.end()
    save(pm, "ulukun.ico", "ICO")


def arrow() -> None:
    pm = QPixmap(44, 44)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#98a1b3"), 5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPolyline([QPointF(7, 14), QPointF(22, 29), QPointF(37, 14)])
    p.end()
    save(pm, "down.png", "PNG")


if __name__ == "__main__":
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    icon()
    arrow()
