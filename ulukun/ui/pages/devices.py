"""Advanced → Devices: one card per light (on/off, own effect, where it stands, color tuning), and Hue switches."""
from __future__ import annotations

import queue
import threading

from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QInputDialog, QLineEdit, QMenu, QMessageBox, QPushButton,
                               QScrollArea, QToolButton, QVBoxLayout, QWidget)

from ... import hotkeys, modes, secret
from ...devices import PlacedDevice
from ...effects import EFFECTS
from ...engine import LAYOUT_PARAMS, PLACE_PARAMS, TUNING_PARAMS
from .. import theme
from ..add_light import PlaceControls, icon_of_kind
from ..widgets import Card, InfoButton, ParamForm, ToggleSwitch, glyph, guard_wheel, label

HUE_BUTTONS = {1: ("on/off button", "toggle"), 2: ("brighter button", "brighter"), 3: ("dimmer button", "dimmer"), 4: ("Hue button", "next")}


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
        top.addWidget(glyph(icon_of_kind(dev.info.kind), 18))
        top.addWidget(label(dev.info.name, "h2"))
        self.state = label("", "muted")
        top.addWidget(self.state, 1)
        if self.engine.is_added(key):
            more = QToolButton()
            more.setObjectName("info")
            more.setText(theme.I_MORE)
            more.setFont(theme.icon_font(12))
            more.setToolTip("Rename, blink or remove this light")
            more.clicked.connect(lambda: self._menu().exec(more.mapToGlobal(more.rect().bottomLeft())))
            top.addWidget(more)
        self.enabled = ToggleSwitch(self.engine.device_enabled(key), app.accent)
        self.enabled.setToolTip("Turn this device on or off in Ulukun.")
        self.enabled.toggled.connect(self._toggle)
        top.addWidget(self.enabled)
        self.lay.addLayout(top)
        self.about = label("", "muted")
        self.lay.addWidget(self.about)
        self._about()

        row = QHBoxLayout()
        row.addWidget(label("Showing", "plain"))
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
        self.layout_btn.toggled.connect(self._layout)
        row.addWidget(self.layout_btn)
        self.tune_btn = QPushButton("Tune colors")
        self.tune_btn.setCheckable(True)
        self.tune_btn.toggled.connect(self._tune)
        row.addWidget(self.tune_btn)
        self.lay.addLayout(row)

        self.place: PlaceControls | None = None
        if isinstance(dev, PlacedDevice):
            h = QHBoxLayout()
            h.addWidget(label(PLACE_PARAMS[0].label, "plain"))
            h.addWidget(InfoButton(PLACE_PARAMS[0].label, f"{PLACE_PARAMS[0].help}\n\n{PLACE_PARAMS[1].help}"))
            self.place = PlaceControls(app, key, self._moved)
            h.addWidget(self.place)
            h.addStretch(1)
            self.lay.addLayout(h)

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
        self._offer_layout()

    # ------------------------------------------------------------------------------- strip round the screen --
    def _offer_layout(self) -> None:
        """Only a strip that goes round the screen has LED counts per side."""
        now = self.engine.layout(self.dev.info.key)
        self.layout_btn.setVisible(now is not None)
        if now is None:
            self.layout_btn.setChecked(False)
        elif not self.layout_form._show:
            self.layout_form.build(LAYOUT_PARAMS, now, self._set_layout)

    def _moved(self) -> None:
        self._offer_layout()
        self.app.home.refresh()

    def _about(self) -> None:
        i, n = self.dev.info, len(self.dev.leds)
        what = "one color" if n == 1 else f"{n} colors at once" if i.kind == "Lamp" else f"{n} lights"
        text = [f"{i.kind} · {i.location} · {what}.", i.notes]
        if i.experimental and self.engine.is_added(i.key):
            text.append("New in Ulukun: not tried with a real light of this kind yet.")
        self.about.setText(" ".join(filter(None, text)))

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

    # ------------------------------------------------------------------------------------------ added lights --
    def _menu(self) -> QMenu:
        m, key = QMenu(self), self.dev.info.key
        entry = next(e for e in self.engine.cfg["lights"] if e["id"] == key)
        m.addAction("Blink").triggered.connect(lambda: self.engine.blink(key))
        m.addAction("Rename…").triggered.connect(lambda: self._rename(entry))
        if entry["type"] == "govee":
            m.addAction("Color sections…").triggered.connect(lambda: self._sections(entry))
        if entry["type"] == "wiz":
            m.addAction("Enter the key of your WiZ home…").triggered.connect(lambda: self._wiz_key(entry))
        m.addSeparator()
        m.addAction("Remove…").triggered.connect(self._remove)
        return m

    def _again(self, entry: dict) -> None:
        """Use a light with changed basics: it has to be opened again."""
        self.engine.add_light(entry)
        self.app.lights_changed()

    def _rename(self, entry: dict) -> None:
        name, ok = QInputDialog.getText(self, "Rename", "Name of this light:", QLineEdit.Normal, entry["name"])
        if ok and name.strip():
            entry["name"] = self.dev.info.name = name.strip()[:60]
            self.engine.save()
            self.app.lights_changed()

    def _sections(self, entry: dict) -> None:
        n, ok = QInputDialog.getInt(self, "Color sections", "Many Govee strips and light bars can show several colors at once. How many "
                                    "sections does this one have in its app?\n(1 = the whole light has one color. If the light stays dark or "
                                    "wrong, go back to 1.)", int(entry.get("sections") or 1), 1, 100)
        if ok and n != entry.get("sections"):
            entry["sections"] = n
            self._again(entry)

    def _wiz_key(self, entry: dict) -> None:
        text, ok = QInputDialog.getText(self, "Key of your WiZ home", "Lamps with the newest firmware only listen to apps that know their home's key."
                                        "\nIn the WiZ app, export your home for local integration and paste the \"udp_signing_key\" from that file:",
                                        QLineEdit.Password)
        if ok:
            key = text.strip().lower()
            if key and (len(key) != 32 or set(key) - set("0123456789abcdef")):
                QMessageBox.warning(self, "Key of your WiZ home", "That isn't such a key: it has 32 digits and letters from a to f.")
                return
            entry["key"] = secret.hide(key) if key else ""
            self._again(entry)

    def _remove(self) -> None:
        name = self.dev.info.name
        if QMessageBox.question(self, "Remove light", f"Remove {name} from Ulukun?\n\nThe light goes back to how it was before. You can add it "
                                "again any time.") == QMessageBox.Yes:
            self.engine.remove_light(self.dev.info.key)
            self.app.lights_changed()

    # ---------------------------------------------------------------------------------------------- the rest --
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
        if self.place:
            self.place.refresh()
        self._offer_layout()
        layout = e.layout(key)
        if layout is not None:
            self.layout_form.set_values(layout)
            if self.layout_btn.isChecked() and key not in e.test_layout:      # the setup was finished elsewhere
                self.layout_btn.setChecked(False)
        self._about()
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
        text, color = (("● connecting …", theme.WARN) if d.connecting else (f"● {d.last_error}", theme.ERR) if d.last_error
                       else ("● connected", theme.OK))
        if self.state.text() != text:
            self.state.setText(text)
            self.state.setStyleSheet(f"color:{color}")
        cur = current_choice(self.engine, d.info.key)
        if self.effect.currentData() != cur:
            self.effect.blockSignals(True)
            self.effect.setCurrentIndex(max(0, self.effect.findData(cur)))
            self.effect.blockSignals(False)


class SwitchesCard(Card):
    """What the buttons of Hue switches (like the dimmer switch) do in Ulukun."""

    def __init__(self, app, hub: dict) -> None:
        super().__init__("Hue switches", icon=theme.I_HUB)
        self.app, self.engine, self.hub = app, app.engine, hub
        self._answers: queue.SimpleQueue = queue.SimpleQueue()
        self.on = ToggleSwitch(bool(hub.get("buttons")), app.accent)
        self.on.toggled.connect(self._toggle)
        self.header.insertWidget(2, InfoButton(
            "Hue switches", "A dimmer switch or another switch that is connected to your Hue Bridge can control Ulukun, too: all your "
            "lights together, also the strip and the keyboards.\n\nThe switch keeps doing what it does in the Hue app. If both "
            "happen at once, take its lights away from it there: Settings → Accessories."))
        self.header.addWidget(self.on)
        self.text = label("", "muted")
        self.lay.addWidget(self.text)
        self.rows = QVBoxLayout()
        self.lay.addLayout(self.rows)
        self._loaded = False
        self._show()

    def _show(self) -> None:
        on = bool(self.hub.get("buttons"))
        self.text.setText("Choose what each button does." if on else "Let the switches of your Hue Bridge control all your lights.")
        if on and not self._loaded:
            self._loaded = True
            self._load()

    def _load(self) -> None:
        def work() -> None:
            from ...devices import hue
            try:
                self._answers.put(hue.switches(self.hub))
            except (OSError, ValueError, KeyError) as e:
                self._answers.put(str(e))
        self.text.setText("Asking the bridge …")
        threading.Thread(target=work, daemon=True).start()

    def _toggle(self, on: bool) -> None:
        self._loaded = False
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.hub["buttons"] = self.hub.get("last_buttons") or {"-": ""} if on else {}
        self.engine.save()
        self._show()

    def tick(self) -> None:
        while not self._answers.empty():
            a = self._answers.get()
            if isinstance(a, str) or not a:
                self.text.setText(a or "The bridge has no switches. Add the switch in the Hue app first.")
            else:
                self._fill(a)

    def _fill(self, buttons: list[dict]) -> None:
        from ...devices import hue
        self.text.setText("Choose what each button does.")
        wanted = {b["id"]: self.hub["buttons"].get(b["id"], HUE_BUTTONS.get(b["number"], ("", ""))[1]) for b in buttons}
        for b in buttons:
            box = QComboBox()
            box.addItem("Nothing", "")
            for action, name in hotkeys.ACTIONS.items():
                box.addItem(name, action)
            box.setCurrentIndex(max(0, box.findData(wanted[b["id"]])))
            box.currentIndexChanged.connect(lambda _i, id_=b["id"], box=box: self._set(id_, box.currentData()))
            line = QWidget()
            h = QHBoxLayout(line)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(label(f"{b['device']}, {HUE_BUTTONS.get(b['number'], (f'button {b['number']}',))[0]}", "plain"))
            h.addStretch(1)
            h.addWidget(box)
            guard_wheel(line)
            self.rows.addWidget(line)
        self.hub["buttons"] = self.hub["last_buttons"] = wanted
        self.engine.save()
        hue.bridge(self.hub).listen()

    def _set(self, button: str, action: str) -> None:
        self.hub["buttons"][button] = action
        self.hub["last_buttons"] = dict(self.hub["buttons"])
        self.engine.save()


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
        rescan.setToolTip("Connect everything again, e.g. after plugging something in or closing another lighting app.")
        rescan.clicked.connect(lambda: app.rescan(forget=True))
        head.addWidget(rescan)
        add = QPushButton("Add a light")
        add.setObjectName("primary")
        add.setToolTip("Wi-Fi and Bluetooth lights, Philips Hue, Home Assistant, PC parts and more.")
        add.clicked.connect(app.add_light)
        head.addWidget(add)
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
        self.switches: list[SwitchesCard] = []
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
        self.switches = [SwitchesCard(self.app, h) for h in self.engine.cfg["hubs"].values() if h["type"] == "hue"]
        for c in self.cards + self.switches:
            guard_wheel(c)
            self.cards_lay.addWidget(c)
        self.cards_lay.addStretch(1)
        problems = list(self.engine.problems)
        self.banner_text.setText("\n".join(problems))
        self.banner.setVisible(bool(problems))
        self.tick()

    def tick(self) -> None:
        for c in self.cards:
            c.update_state()
        for c in self.switches:
            c.tick()

    def refresh(self) -> None:
        for c in self.cards:
            c.refresh()
