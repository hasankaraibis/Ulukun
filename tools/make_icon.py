"""Draws assets/ulukun.ico. Run:  python tools/make_icon.py"""
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QLinearGradient, QPainter, QPixmap

ICON = Path(__file__).resolve().parent.parent / "assets" / "ulukun.ico"


def main() -> None:
    _app = QGuiApplication.instance() or QGuiApplication(sys.argv)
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
    ICON.parent.mkdir(exist_ok=True)
    if not pm.save(str(ICON), "ICO"):
        raise SystemExit("could not write the icon")


if __name__ == "__main__":
    main()
