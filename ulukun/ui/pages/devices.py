"""Advanced → Devices: one card per device (on/off, own effect, color tuning, white test)."""
from __future__ import annotations

from PySide6.QtWidgets import QComboBox, QFrame, QHBoxLayout, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ... import modes
from ...effects import EFFECTS
from ...devices.serial_strip import SerialStrip
from ...engine import LAYOUT_PARAMS, TUNING_PARAMS
from .. import theme
from ..widgets import Card, InfoButton, ParamForm, ToggleSwitch, glyph, guard_wheel, label


def choices() -> list[tuple[str, str]]:
    """(label, value) for the per-device picker: modes first, then every effect."""
    return ([(f"{modes.DEFAULT_MODES[m]['name']} mode", f"mode:{m}") for m in modes.ORDER]
            + [(e.name, f"effect:{e.name}") for e in EFFECTS])


def current_choice(engine, key: str) -> str:
    mid = engine.mode_for(key)
    return f"mode:{mid}" if mid in modes.DEFAULT_MODES else f"effect:{engine.effect_name_for(key)}"


class DeviceCard(Card):
    def __init__(self, app, dev) -> None:
        super().__init__()
        self.app, self.engine, self.dev = app, app.engine, dev
        key = dev.info.key
        top = QHBoxLayout()
        top.addWidget(glyph(theme.I_STRIP if dev.info.kind == "LED Strip" else theme.I_KEYBOARD, 18))
        top.addWidget(label(dev.info.name, "h2"))
        self.state = label("", "muted")
        top.addWidget(self.state)
        top.addStretch(1)
        self.enabled = ToggleSwitch(self.engine.device_enabled(key), app.accent)
        self.enabled.setToolTip("Turn this device on or off in Ulukun.")
        self.enabled.toggled.connect(self._toggle)
        top.addWidget(self.enabled)
        self.lay.addLayout(top)
        self.about = label("", "muted")
        self.lay.addWidget(self.about)
        self._about()

        row = QHBoxLayout()
        row.addWidget(label("Showing", ""))
        row.addWidget(InfoButton("Showing", "The mode or effect this device shows. Picking something here gives "
                                 "this device its own setup and switches Devices to 'Separate' on the Home "
                                 "screen."))
        self.effect = QComboBox()
        for text, val in choices():
            self.effect.addItem(text, val)
        self.effect.setCurrentIndex(max(0, self.effect.findData(current_choice(self.engine, key))))
        self.effect.currentIndexChanged.connect(lambda _i: self._effect(self.effect.currentData()))
        row.addWidget(self.effect, 1)
        self.layout_btn = QPushButton("LED layout")
        self.layout_btn.setCheckable(True)
        self.layout_btn.setToolTip("Tell Ulukun how many LEDs are on each side of your monitor.")
        self.layout_btn.setVisible(isinstance(dev, SerialStrip))
        self.layout_btn.toggled.connect(self._layout)
        row.addWidget(self.layout_btn)
        self.tune_btn = QPushButton("Tune colors")
        self.tune_btn.setCheckable(True)
        self.tune_btn.toggled.connect(self._tune)
        row.addWidget(self.tune_btn)
        self.lay.addLayout(row)

        self.tune = QWidget()
        tl = QVBoxLayout(self.tune)
        tl.setContentsMargins(0, 6, 0, 0)
        tl.addWidget(label("Fixes color differences between devices. Applies with every effect and mode.", "muted"))
        self.form = ParamForm()
        tl.addWidget(self.form)
        btns = QHBoxLayout()
        white = QPushButton("Show white on this device")
        white.setCheckable(True)
        white.setChecked(key in self.engine.test_white)
        white.setToolTip("Lights this device plain white while you adjust Warmth and the color levels. Judge with "
                         "your eyes, not a phone camera: cameras make LED light look bluer.")
        white.toggled.connect(lambda on: self.engine.test_white.add(key) if on else self.engine.test_white.discard(key))
        self.white = white
        btns.addWidget(white)
        reset = QPushButton("Reset tuning")
        reset.clicked.connect(self._reset_tuning)
        btns.addWidget(reset)
        btns.addStretch(1)
        tl.addLayout(btns)
        self.tune.hide()
        self.lay.addWidget(self.tune)
        self._build_tuning()

        self.layout_box = QWidget()
        ll = QVBoxLayout(self.layout_box)
        ll.setContentsMargins(0, 6, 0, 0)
        ll.addWidget(label("Your strip now shows a test picture: left side red, top green, right blue, bottom yellow, and "
                           "the very first LED white. Change the numbers until every color sits exactly on its own "
                           "side, seen from the front. If the colors are on the wrong sides, change the corner or the "
                           "direction first.", "muted"))
        self.layout_form = ParamForm()
        ll.addWidget(self.layout_form)
        fin = QPushButton("Done, this is right")
        fin.setObjectName("primary")
        fin.clicked.connect(self._layout_done)
        lb = QHBoxLayout()
        lb.addWidget(fin)
        lb.addStretch(1)
        ll.addLayout(lb)
        self.layout_box.hide()
        self.lay.addWidget(self.layout_box)
        if isinstance(dev, SerialStrip):
            self.layout_form.build(LAYOUT_PARAMS, dev.layout, self._set_layout)

    def _about(self) -> None:
        i = self.dev.info
        self.about.setText(f"{i.kind} · {i.location} · {len(self.dev.leds)} lights. {i.notes}")

    def _set_layout(self, name, value) -> None:
        now = self.engine.set_strip_layout(self.dev.info.key, **{name: value})
        self.layout_form.set_values(now)         # e.g. all sides set to 0: one LED stays
        self._about()

    def _layout(self, on: bool) -> None:
        self.layout_box.setVisible(on)
        if on:
            self.tune_btn.setChecked(False)
            self.engine.test_layout.add(self.dev.info.key)
        else:
            self.engine.test_layout.discard(self.dev.info.key)

    def _layout_done(self) -> None:
        self.engine.set_strip_layout(self.dev.info.key)      # stored even if the guess was already right
        self.layout_btn.setChecked(False)
        self.app.refresh_all()

    def _build_tuning(self) -> None:
        self.form.clear()
        key = self.dev.info.key

        def setter(k, v):
            self.engine.set_tuning(key, k, v)
            self.engine.save()
        self.form.build(TUNING_PARAMS, self.engine.tuning(key), setter)

    def refresh(self) -> None:
        """Show what was changed from outside this page. Sends nothing."""
        e, key = self.engine, self.dev.info.key
        for w, on in ((self.enabled, e.device_enabled(key)), (self.white, key in e.test_white)):
            w.blockSignals(True)
            w.setChecked(on)
            w.blockSignals(False)
            w.update()
        self.form.set_values(e.tuning(key))
        if isinstance(self.dev, SerialStrip):
            self.layout_form.set_values(self.dev.layout)
            self._about()
            if self.layout_btn.isChecked() and key not in e.test_layout:      # the setup was finished elsewhere
                self.layout_btn.setChecked(False)
        self.update_state()

    def _toggle(self, on: bool) -> None:
        self.engine.cfg["device_enabled"][self.dev.info.key] = bool(on)
        self.engine.save()

    def _effect(self, value: str) -> None:
        kind, ident = value.split(":", 1)
        if kind == "mode":
            self.app.apply_mode(ident, [self.dev.info.key])
        else:
            self.app.apply_effect(ident, [self.dev.info.key])

    def _tune(self, on: bool) -> None:
        self.tune.setVisible(on)
        if on:
            self.layout_btn.setChecked(False)
        else:
            self.white.setChecked(False)

    def end_tests(self) -> None:
        """Test pictures ignore every mode, so they must end when their button is no longer in sight."""
        self.white.setChecked(False)
        self.layout_btn.setChecked(False)
        self.engine.test_white.discard(self.dev.info.key)
        self.engine.test_layout.discard(self.dev.info.key)

    def _reset_tuning(self) -> None:
        self.engine.cfg["device_tuning"].pop(self.dev.info.key, None)
        self.engine.save()
        self._build_tuning()

    def update_state(self) -> None:
        d = self.dev
        if d.last_error:
            self.state.setText(f"● {d.last_error}")
            self.state.setStyleSheet(f"color:{theme.ERR}")
        else:
            self.state.setText("● connected")
            self.state.setStyleSheet(f"color:{theme.OK}")
        cur = current_choice(self.engine, d.info.key)
        if self.effect.currentData() != cur:
            self.effect.blockSignals(True)
            self.effect.setCurrentIndex(max(0, self.effect.findData(cur)))
            self.effect.blockSignals(False)


class DevicesPage(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app, self.engine = app, app.engine
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 16, 24, 20)
        v.setSpacing(12)
        head = QHBoxLayout()
        head.addWidget(label("Devices", "h1"))
        head.addStretch(1)
        rescan = QPushButton("Rescan devices")
        rescan.setToolTip("Search again, e.g. after plugging something in or closing another lighting app.")
        rescan.clicked.connect(lambda: app.rescan(forget=True))
        head.addWidget(rescan)
        v.addLayout(head)

        self.banner = QFrame()
        self.banner.setObjectName("banner")
        bl = QHBoxLayout(self.banner)
        self.banner_text = label("", "")
        bl.addWidget(self.banner_text, 1)
        v.addWidget(self.banner)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        self.holder = QWidget()
        self.cards_lay = QVBoxLayout(self.holder)
        self.cards_lay.setContentsMargins(0, 0, 8, 0)
        self.cards_lay.setSpacing(12)
        sc.setWidget(self.holder)
        v.addWidget(sc, 1)
        self.cards: list[DeviceCard] = []
        self.rebuild()

    def hideEvent(self, e) -> None:
        super().hideEvent(e)
        if not e.spontaneous():              # another page or the tray, not just minimized
            for c in self.cards:
                c.end_tests()

    def rebuild(self) -> None:
        for c in self.cards:
            c.end_tests()
        while self.cards_lay.count():
            w = self.cards_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.cards = [DeviceCard(self.app, d) for d in self.engine.devices]
        for c in self.cards:
            guard_wheel(c)
            self.cards_lay.addWidget(c)
        self.cards_lay.addStretch(1)
        problems = list(self.engine.problems)
        self.banner_text.setText("\n".join(problems))
        self.banner.setVisible(bool(problems))

    def tick(self) -> None:
        for c in self.cards:
            c.update_state()

    def refresh(self) -> None:
        for c in self.cards:
            c.refresh()
