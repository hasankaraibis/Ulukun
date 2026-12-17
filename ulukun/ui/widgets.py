"""Reusable widgets: toggle switch, cards, mode tiles, (i) buttons and the auto-built settings form."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSizePolicy, QSlider,
                               QScrollArea, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from ..effects import Param, help_for
from . import theme


class _WheelGuard(QObject):
    """Scrolling the page must not change a setting that happens to be under the mouse. The wheel only
    works on a control you clicked first; otherwise it scrolls the page."""

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Wheel and not obj.hasFocus():
            e.ignore()               # handed on to the page
            return True
        return False


_GUARD = _WheelGuard()


def guard_wheel(root: QWidget) -> None:
    """Protect every slider, number box and list inside `root` (and `root` itself)."""
    kinds = (QSlider, QAbstractSpinBox, QComboBox)
    for w in [root] + [c for k in kinds for c in root.findChildren(k)]:
        if isinstance(w, kinds):
            w.setFocusPolicy(Qt.StrongFocus)      # the wheel alone doesn't focus it
            w.installEventFilter(_GUARD)


def label(text: str, kind: str = "") -> QLabel:
    lb = QLabel(text)
    if kind:
        lb.setObjectName(kind)
    lb.setWordWrap(kind in ("muted", ""))                        # "plain" = like "", on one line
    return lb


def glyph(ch: str, size: int = 14, color: str | None = None) -> QLabel:
    lb = QLabel(ch)
    lb.setFont(theme.icon_font(size))
    if color:
        lb.setStyleSheet(f"color:{color}")
    return lb


class Card(QFrame):
    def __init__(self, title: str = "", subtitle: str = "", icon: str = "") -> None:
        super().__init__()
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(18, 16, 18, 16)
        self.lay.setSpacing(10)
        if title:
            h = QHBoxLayout()
            if icon:
                h.addWidget(glyph(icon, 15))
            h.addWidget(label(title, "h2"))
            h.addStretch(1)
            self.header = h
            self.lay.addLayout(h)
        if subtitle:
            self.lay.addWidget(label(subtitle, "muted"))


class InfoButton(QToolButton):
    """The (i) next to a setting: hover for a tooltip, click for a dialog."""

    def __init__(self, title: str, text: str) -> None:
        super().__init__()
        self.setObjectName("info")
        self.setText(theme.I_INFO)
        self.setFont(theme.icon_font(12))
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"<p style='white-space:pre-wrap; max-width:360px'>{text}</p>")
        self.clicked.connect(lambda: QMessageBox.information(self.window(), title, text))


def labeled(text: str, help_text: str = "") -> QWidget:
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)
    h.addWidget(QLabel(text))
    if help_text:
        h.addWidget(InfoButton(text, help_text))
    h.addStretch(1)
    return box


class ToggleSwitch(QAbstractButton):
    def __init__(self, checked: bool = False, accent: str | None = None) -> None:
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.accent = accent or theme.ACCENT
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(46, 26)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        on = self.isChecked()
        p.setPen(Qt.NoPen if on else QPen(QColor(theme.BORDER), 1))
        p.setBrush(QColor(self.accent if on else theme.SURFACE3))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 8
        x = r.right() - d - 4 if on else r.left() + 4
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("white" if on else theme.MUTED))
        p.drawEllipse(QRectF(x, r.top() + 4, d, d))


class ModeButton(QAbstractButton):
    """Big Quick Mode tile: gradient, icon, name, description, shortcut."""

    def __init__(self, mid: str, mode: dict) -> None:
        super().__init__()
        self.mid, self.mode, self.shortcut = mid, mode, ""
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(170, 118)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._hover = False
        self.set_shortcut("")

    def set_shortcut(self, keys: str) -> None:
        self.shortcut = keys
        self.setToolTip(f"{self.mode['name']}: {self.mode['desc']}" + (f"\nShortcut: {keys}" if keys else ""))
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(200, 118)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        c1, c2 = self.mode["colors"]
        on = self.isChecked()
        path = QPainterPath()
        path.addRoundedRect(r, 16, 16)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        if on:
            g.setColorAt(0, QColor(c1))
            g.setColorAt(1, QColor(c2))
        else:
            a = 0.30 if self._hover else 0.18
            g.setColorAt(0, QColor(theme.mix(theme.SURFACE, c1, a)))
            g.setColorAt(1, QColor(theme.mix(theme.SURFACE, c2, a)))
        p.fillPath(path, g)
        p.setPen(QPen(QColor("white" if on else theme.BORDER), 2 if on else 1))
        p.drawPath(path)
        txt = QColor("white") if on else QColor(theme.TEXT)
        p.setPen(txt)
        p.setFont(theme.icon_font(20))
        p.drawText(QRectF(16, 12, 40, 34), Qt.AlignLeft | Qt.AlignVCenter, self.mode["icon"])
        p.setFont(theme.ui_font(12, 600))
        p.drawText(QRectF(16, 46, r.width() - 30, 24), Qt.AlignLeft | Qt.AlignVCenter, self.mode["name"])
        p.setFont(theme.ui_font(8))
        p.setPen(QColor(255, 255, 255, 215) if on else QColor(theme.MUTED))
        p.drawText(QRectF(16, 70, r.width() - 30, 40), Qt.AlignLeft | Qt.TextWordWrap, self.mode["desc"])
        p.setFont(theme.ui_font(7))
        p.drawText(QRectF(r.width() - 130, 14, 116, 18), Qt.AlignRight | Qt.AlignVCenter, self.shortcut)
        if on:
            p.setFont(theme.ui_font(7, 700))
            p.drawText(QRectF(r.width() - 110, 32, 96, 16), Qt.AlignRight | Qt.AlignVCenter, "ACTIVE")


class ParamForm(QWidget):
    """Builds a two-column form (label + (i), control) from Param definitions."""

    changed = Signal(str, object)

    def __init__(self) -> None:
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(1, 1)
        self._row = 0
        self._show: dict[str, object] = {}      # setting -> function that displays a value (sends nothing)

    def set_values(self, values: dict) -> None:
        """Show these values in the existing controls, e.g. after they were changed on another page.
        Only updates the display: nothing is sent back."""
        for k, show in self._show.items():
            if k in values:
                show(values[k])

    def clear(self) -> None:
        self._show = {}
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.hide()                 # gone right away, not only when Qt gets round to deleting it
                w.setParent(None)
                w.deleteLater()
        self._row = 0

    def add_widget(self, w: QWidget) -> None:
        self.grid.addWidget(w, self._row, 0, 1, 2)
        self._row += 1

    def add_row(self, left: QWidget, right: QWidget) -> None:
        self.grid.addWidget(left, self._row, 0)
        self.grid.addWidget(right, self._row, 1)
        self._row += 1

    def build(self, params: list[Param], values: dict, setter) -> None:
        for prm in params:
            w = self.control(prm, values.get(prm.key, prm.default), setter)
            guard_wheel(w)
            self.add_row(labeled(prm.label, help_for(prm)), w)

    def control(self, prm: Param, value, setter) -> QWidget:
        def emit(v, k=prm.key):
            setter(k, v)
            self.changed.emit(k, v)

        def quietly(fn, *widgets):
            """Run fn while these widgets don't report changes."""
            old = [x.blockSignals(True) for x in widgets]
            try:
                fn()
            finally:
                for x, o in zip(widgets, old):
                    x.blockSignals(o)

        if prm.kind == "bool":
            w = ToggleSwitch(bool(value))
            w.toggled.connect(lambda v: emit(bool(v)))

            def show(v):
                quietly(lambda: w.setChecked(bool(v)), w)
                w.update()
            self._show[prm.key] = show
            return w
        if prm.kind == "choice":
            w = QComboBox()
            w.addItems(prm.choices)
            w.setCurrentText(value)
            w.currentTextChanged.connect(emit)
            self._show[prm.key] = lambda v: quietly(lambda: w.setCurrentText(v), w)
            return w
        if prm.kind == "color":
            w = QPushButton(value)

            def style(c):
                txt = "#000" if QColor(c).lightness() > 140 else "#fff"
                w.setStyleSheet(f"background:{c};color:{txt};border-radius:8px;min-height:24px")
            style(value)

            def pick():
                c = QColorDialog.getColor(QColor(w.text()), self.window(), "Pick a color")
                if c.isValid():
                    w.setText(c.name())
                    style(c.name())
                    emit(c.name())
            w.clicked.connect(pick)

            def show(v):
                if v != w.text():
                    w.setText(v)
                    style(v)
            self._show[prm.key] = show
            return w
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        s = QSlider(Qt.Horizontal)
        if prm.kind == "int":
            s.setRange(int(prm.min), int(prm.max))
            s.setSingleStep(int(prm.step) or 1)
            s.setValue(int(value))
            sp = QSpinBox()
            sp.setRange(int(prm.min), int(prm.max))
            sp.setValue(int(value))
            s.valueChanged.connect(sp.setValue)
            sp.valueChanged.connect(s.setValue)
            sp.valueChanged.connect(lambda v: emit(int(v)))
            self._show[prm.key] = lambda v: quietly(lambda: (s.setValue(int(v)), sp.setValue(int(v))), s, sp)
        else:
            steps = max(1, round((prm.max - prm.min) / prm.step))
            s.setRange(0, steps)
            s.setValue(round((float(value) - prm.min) / prm.step))
            sp = QDoubleSpinBox()
            sp.setRange(prm.min, prm.max)
            sp.setSingleStep(prm.step)
            sp.setDecimals(2)
            sp.setValue(float(value))
            s.valueChanged.connect(lambda i: sp.setValue(prm.min + i * prm.step))

            def sync(v):
                s.blockSignals(True)
                s.setValue(round((v - prm.min) / prm.step))
                s.blockSignals(False)
            sp.valueChanged.connect(sync)
            sp.valueChanged.connect(lambda v: emit(float(v)))
            self._show[prm.key] = lambda v: quietly(
                lambda: (s.setValue(round((float(v) - prm.min) / prm.step)), sp.setValue(float(v))), s, sp)
        sp.setFixedWidth(78)
        sp.setAlignment(Qt.AlignRight)
        h.addWidget(s, 1)
        h.addWidget(sp)
        return box


class Segmented(QWidget):
    """Two-option segmented control (e.g. Basic | Advanced)."""

    changed = Signal(str)

    def __init__(self, options: list[str], current: str) -> None:
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.buttons = {}
        for i, opt in enumerate(options):
            b = QPushButton(opt)
            b.setObjectName("segL" if i == 0 else "segR" if i == len(options) - 1 else "seg")
            b.setCheckable(True)
            b.setChecked(opt == current)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, o=opt: self.select(o, emit=True))
            h.addWidget(b)
            self.buttons[opt] = b

    def select(self, opt: str, emit: bool = False) -> None:
        for o, b in self.buttons.items():
            b.setChecked(o == opt)
        if emit:
            self.changed.emit(opt)


def check(text: str, checked: bool, on_toggle, help_text: str = "") -> QWidget:
    box = QWidget()
    h = QHBoxLayout(box)
    h.setContentsMargins(0, 0, 0, 0)
    cb = QCheckBox(text)
    cb.setChecked(checked)
    cb.toggled.connect(on_toggle)
    h.addWidget(cb)
    if help_text:
        h.addWidget(InfoButton(text, help_text))
    h.addStretch(1)
    return box


class EffectTile(QAbstractButton):
    """Small tile for the quick-effects slider: live-rendered thumbnail + name."""

    def __init__(self, name: str, title: str, pixmap, tooltip: str = "") -> None:
        super().__init__()
        self.name, self.title, self.pm = name, title, pixmap
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(146, 92)
        self.setToolTip(tooltip)
        self.accent = "#7c5cff"
        self._hover = False

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        on = self.isChecked()
        p.setBrush(QColor(theme.SURFACE2 if (self._hover or on) else theme.SURFACE))
        p.setPen(QPen(QColor(self.accent if on else theme.BORDER), 2 if on else 1))
        p.drawRoundedRect(r, 12, 12)
        path = QPainterPath()
        img = QRectF(8, 8, r.width() - 14, 44)
        path.addRoundedRect(img, 8, 8)
        p.setClipPath(path)
        p.drawPixmap(img.toRect(), self.pm)
        p.setClipping(False)
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.ui_font(9, 600 if on else 400))
        p.drawText(QRectF(8, 56, r.width() - 14, 30), Qt.AlignLeft | Qt.AlignVCenter, self.title)


class HScroll(QScrollArea):
    def wheelEvent(self, e):          # mouse wheel scrolls sideways
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - e.angleDelta().y())


class Carousel(QWidget):
    """Horizontal slider of tiles with ‹ › buttons."""

    def __init__(self) -> None:
        super().__init__()
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        self.prev = QPushButton("‹")
        self.next = QPushButton("›")
        for b in (self.prev, self.next):
            b.setFixedSize(30, 92)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("font-size:18pt; padding:0;")
        self.area = HScroll()
        self.area.setWidgetResizable(True)
        self.area.setFixedHeight(104)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self.row = QHBoxLayout(inner)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(10)
        self.row.addStretch(1)
        self.area.setWidget(inner)
        self.prev.clicked.connect(lambda: self._step(-1))
        self.next.clicked.connect(lambda: self._step(1))
        h.addWidget(self.prev)
        h.addWidget(self.area, 1)
        h.addWidget(self.next)

    def add(self, w: QWidget) -> None:
        self.row.insertWidget(self.row.count() - 1, w)

    def _step(self, d: int) -> None:
        bar = self.area.horizontalScrollBar()
        bar.setValue(bar.value() + d * 312)


class BigEffectTile(QAbstractButton):
    """Effect tile the same size as a Quick Mode tile: live thumbnail band, name, short description."""

    def __init__(self, name: str, title: str, desc: str, pixmap) -> None:
        super().__init__()
        self.name, self.title, self.desc, self.pm, self.shortcut = name, title, desc, pixmap, ""
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumSize(170, 118)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._hover = False
        self.set_shortcut("")

    def set_shortcut(self, keys: str) -> None:
        self.shortcut = keys
        self.setToolTip(f"{self.title}: {self.desc}" + (f"\nShortcut: {keys}" if keys else ""))
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(200, 118)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        on = self.isChecked()
        p.setBrush(QColor(theme.SURFACE2 if (self._hover or on) else theme.SURFACE))
        p.setPen(QPen(QColor("white" if on else theme.BORDER), 2 if on else 1))
        p.drawRoundedRect(r, 16, 16)
        band = QRectF(14, 14, r.width() - 26, 30)
        path = QPainterPath()
        path.addRoundedRect(band, 8, 8)
        p.setClipPath(path)
        p.drawPixmap(band.toRect(), self.pm)
        p.setClipping(False)
        if self.shortcut:                                    # on a dark label, readable on any picture
            p.setFont(theme.ui_font(7))
            w = p.fontMetrics().horizontalAdvance(self.shortcut) + 14
            tag = QRectF(band.right() - w - 6, band.top() + 6, w, 18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(tag, 9, 9)
            p.setPen(QColor("white"))
            p.drawText(tag, Qt.AlignCenter, self.shortcut)
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.ui_font(12, 600))
        p.drawText(QRectF(16, 50, r.width() - 30, 24), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        p.setFont(theme.ui_font(8))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(16, 74, r.width() - 30, 38), Qt.AlignLeft | Qt.TextWordWrap, self.desc)
        if on:
            p.setPen(QColor(theme.TEXT))
            p.setFont(theme.ui_font(7, 700))
            p.drawText(QRectF(r.width() - 80, 50, 66, 24), Qt.AlignRight | Qt.AlignVCenter, "ACTIVE")


class Pager(QWidget):
    """Pages of tiles you slide through sideways: ‹ › buttons, dots, mouse wheel / touchpad."""

    pageChanged = Signal(int)

    def __init__(self, height: int) -> None:
        super().__init__()
        from PySide6.QtCore import QEasingCurve, QPropertyAnimation
        self.pages: list[QWidget] = []
        self.idx = 0
        self._wheel = 0
        self.area = QScrollArea()
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.area.setWidgetResizable(False)
        self.area.setFixedHeight(height)
        self.inner = QWidget()
        self.row = QHBoxLayout(self.inner)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(0)
        self.area.setWidget(self.inner)
        self.area.viewport().installEventFilter(self)
        self.anim = QPropertyAnimation(self.area.horizontalScrollBar(), b"value", self)
        self.anim.setDuration(320)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.area)

    def add_page(self, w: QWidget) -> None:
        self.pages.append(w)
        self.row.addWidget(w)
        self._layout()

    def _layout(self) -> None:
        w = max(1, self.area.viewport().width())
        h = self.area.height()
        for p in self.pages:
            p.setFixedSize(w, h)
        self.inner.setFixedSize(w * max(1, len(self.pages)), h)
        self.area.horizontalScrollBar().setValue(self.idx * w)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout()

    def showEvent(self, e):
        super().showEvent(e)
        self._layout()

    def go(self, i: int, animate: bool = True) -> None:
        i = max(0, min(len(self.pages) - 1, i))
        self.idx = i
        target = i * self.area.viewport().width()
        bar = self.area.horizontalScrollBar()
        self.anim.stop()
        if animate:
            self.anim.setStartValue(bar.value())
            self.anim.setEndValue(target)
            self.anim.start()
        else:
            bar.setValue(target)
        self.pageChanged.emit(i)

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.Wheel:
            d = e.angleDelta()
            self._wheel += d.x() if abs(d.x()) > abs(d.y()) else d.y()
            if abs(self._wheel) >= 120:
                self.go(self.idx + (1 if self._wheel < 0 else -1))
                self._wheel = 0
            return True
        return super().eventFilter(obj, e)


class Dots(QWidget):
    """Page indicator: one dot per page, the current one wide and colored. Clickable."""

    clicked = Signal(int)

    def __init__(self, n: int, accent: str) -> None:
        super().__init__()
        self.n, self.cur, self.accent = n, 0, accent
        self.setFixedSize(n * 16 + 14, 16)
        self.setCursor(Qt.PointingHandCursor)

    def set_current(self, i: int) -> None:
        self.cur = i
        self.update()

    def mousePressEvent(self, e):
        x = e.position().x()
        pos = 0
        for i in range(self.n):
            w = 22 if i == self.cur else 8
            if x < pos + w + 4:
                self.clicked.emit(i)
                return
            pos += w + 8

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        x = 0
        for i in range(self.n):
            w = 22 if i == self.cur else 8
            p.setBrush(QColor(self.accent if i == self.cur else theme.SURFACE3))
            p.drawRoundedRect(QRectF(x, 4, w, 8), 4, 4)
            x += w + 8
