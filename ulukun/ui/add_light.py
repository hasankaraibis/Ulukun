"""The "Add a light" window: find a light, connect it (some need a button pressed or a key), say where it stands."""
from __future__ import annotations

import os
import queue
import threading
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QProgressBar, QPushButton,
                               QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from ..devices import PlacedDevice, bluetooth, hass, hue, openrgb, pixels, usbleds, wled
from ..devices.family import Found, family
from ..devices.place import AROUND, places_for
from ..engine import PLACE_PARAMS
from ..finder import Finder
from . import theme
from .widgets import InfoButton, ToggleSwitch, glyph, guard_wheel, label

PATIENCE = 60                  # seconds to wait for a button to be pressed

STEPS = {
    "bridge": ("Connect your Hue Bridge",
               "Press the round button on top of your Hue Bridge now.\n\nUlukun connects by itself as soon as you do. Pressing it "
               "shows the bridge that you are at home and allow this."),
    "hold": ("Connect your light panels",
             "Hold the power button of your panels for 5 to 7 seconds, until the small light next to it blinks.\n\nUlukun connects by "
             "itself as soon as you do."),
    "pair": ("Connect this Hue lamp over Bluetooth",
             "Only connect a lamp that is yours: Bluetooth reaches into the neighbors' rooms, too.\n\n"
             "A new lamp can be connected right away. If it is already used with the Hue app, open the app on your phone first: "
             "Settings → Voice assistants → Google Home or Amazon Alexa → Make discoverable. Then click Connect here.\n\n"
             "With a Hue Bridge, add the bridge instead of the single lamps: it is much faster, which you can see with movies and games."),
    "try": ("Try out this light",
            "Ulukun doesn't know this light yet, but it may speak a language Ulukun knows. They are tried one after the other, like "
            "with a universal remote control.\n\nOnly do this with a light that is yours. Click Connect, then watch the light."),
}
TIPS = """\
<p><b>The light must be switched on</b> and, for Wi-Fi lights, in the same network as this PC.</p>
<p><b>Govee, Yeelight:</b> in the maker's app, open the light's settings and switch on <i>LAN Control</i>.<br>
<b>Philips Hue without a bridge:</b> in the Hue app, Settings → Voice assistants → Make discoverable.<br>
<b>Other Bluetooth lights:</b> close their app on your phone. Only one app can be connected at a time.</p>
<p><b>IKEA, Tuya / Smart Life, Tapo, Shelly, Zigbee and Matter lights</b> work through
<a href="https://www.home-assistant.io">Home Assistant</a>, a free program for smart homes.<br>
<b>PC parts, mice and other keyboards</b> work through <a href="https://openrgb.org">OpenRGB</a>: start it, open its
<i>SDK Server</i> tab and click <i>Start Server</i>.</p>"""
BLUETOOTH = {
    "off": "<b>Bluetooth is off on this PC.</b> Hue lamps without a bridge and other Bluetooth lights can't be found until "
           "it's on. Switch it on in Windows' settings: Ulukun searches again by itself as soon as it is.",
    "missing": "<b>This PC has no Bluetooth that can reach lamps</b>, or it is switched off in Device Manager. Wi-Fi lights "
               "and a Philips Hue Bridge work without it.",
}
RADIO_LOOK = 2.0               # while Bluetooth is off: how often to look whether it has been switched on

MANUAL = ["Philips Hue Bridge, by its address", "WLED, by its address", "Home Assistant", "LED controller in the network (DDP, sACN, Art-Net)",
          "LED strip on a USB board (Arduino, ESP32 …)", "OpenRGB on another PC"]


def icon_for(f: Found) -> str:
    if f.type in ("hue", "hass", "openrgb") and not f.entry.get("hub"):
        return theme.I_HUB
    usual = {"wled": "LED Strip", "twinkly": "LED Strip", "nanoleaf": "Light panels", "lamparray": "PC light"}.get(f.type, "Lamp")
    return icon_of_kind(f.entry.get("kind") or usual)


def icon_of_kind(kind: str) -> str:
    return {"LED Strip": theme.I_STRIP, "Keyboard": theme.I_KEYBOARD, "Lamp": theme.I_LAMP, "Light panels": theme.I_PANELS,
            "Mouse": theme.I_MOUSE}.get(kind, theme.I_PC)


class Row(QFrame):
    """One light in a list: icon, name, a line below, and something to click on the right."""

    def __init__(self, icon: str, name: str, below: str, *right: QWidget) -> None:
        super().__init__()
        self.setObjectName("row")
        h = QHBoxLayout(self)
        h.setContentsMargins(14, 9, 12, 9)
        h.setSpacing(12)
        h.addWidget(glyph(icon, 16))
        v = QVBoxLayout()
        v.setSpacing(1)
        self.name, self.below = label(name, "h3"), label(below, "muted")
        v.addWidget(self.name)
        v.addWidget(self.below)
        h.addLayout(v, 1)
        for w in right:
            h.addWidget(w)


class PlaceControls(QWidget):
    """Where does it stand, and which way does it go? Used here and on the Devices page."""

    def __init__(self, app, key: str, changed=None) -> None:
        super().__init__()
        self.app, self.engine, self.key, self.changed = app, app.engine, key, changed
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        self.boxes: dict[str, QComboBox] = {}
        for p in PLACE_PARAMS:
            box = QComboBox()
            box.setToolTip(p.help)
            box.currentIndexChanged.connect(lambda _i, k=p.key: self._set(k))
            self.boxes[p.key] = box
            h.addWidget(box)
        guard_wheel(self)
        self.refresh()

    def refresh(self) -> None:
        d = self.engine.device(self.key)
        if not isinstance(d, PlacedDevice):
            return
        now = d.placement
        for p in PLACE_PARAMS:
            box = self.boxes[p.key]
            box.blockSignals(True)
            options = places_for(d.shape, d.count) if p.key == "place" else p.choices
            if [box.itemText(i) for i in range(box.count())] != list(options):
                box.clear()
                box.addItems(options)
            box.setCurrentText(now[p.key])
            box.blockSignals(False)
        self.boxes["runs"].setVisible(d.shape == "line" and now["place"] != AROUND)

    def _set(self, name: str) -> None:
        self.engine.set_place(self.key, **{name: self.boxes[name].currentText()})
        self.refresh()
        if self.changed:
            self.changed()


class AddLight(QDialog):
    def __init__(self, app, found: Found | None = None) -> None:
        super().__init__(app)
        self.app, self.engine = app, app.engine
        self.setObjectName("add")
        self.setWindowTitle("Add a light")
        self.resize(680, 620)
        self.setMinimumSize(560, 460)
        self.added: list[str] = []                               # keys of the lights added in this window
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        self._token = 0                                          # answers of jobs started before the last page change are dropped
        self.finder: Finder | None = None
        self.trial: bluetooth.Trial | None = None
        self.bt_state = "unknown"                                # this PC's Bluetooth: on, off, missing, unknown
        self._radio_busy = False
        self._radio_next = 0.0
        self._bt_step = False
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 16)
        v.setSpacing(12)
        self.title = label("", "h1")
        v.addWidget(self.title)
        self.pages = QStackedWidget()
        v.addWidget(self.pages, 1)
        self.foot = QHBoxLayout()
        self.foot.setSpacing(8)
        v.addLayout(self.foot)
        self._build_search()
        self._build_step()
        self._build_list()
        self._build_manual()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(100)
        if found:
            self._picked(found)
        else:
            self.show_search()

    # ------------------------------------------------------------------------------------- helpers --
    def _later(self, fn, done, failed=None) -> None:
        """Run fn in the background, then done(result) or failed(text) here in the window."""
        token = self._token

        def work() -> None:
            try:
                out = (token, done, fn())
            except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
                out = (token, failed or self._failed, str(e) or type(e).__name__)
            self._jobs.put(out)
        threading.Thread(target=work, daemon=True).start()

    def _failed(self, text: str) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(f"color:{theme.ERR}")
        self.step_bt.setVisible(text.startswith("Bluetooth is switched off"))

    def _say(self, text: str) -> None:
        self.status.setText(text)
        self.status.setStyleSheet("")
        self.step_bt.hide()

    # ------------------------------------------------------------------------------------- Bluetooth on? --
    def _check_radio(self) -> None:
        """Ask Windows (in the background) whether Bluetooth is on. Contacts no light."""
        if self._radio_busy:
            return
        self._radio_busy = True
        self._radio_next = time.monotonic() + RADIO_LOOK

        def work() -> None:
            self._jobs.put((None, self._radio_answer, bluetooth.radio_state()))
        threading.Thread(target=work, daemon=True).start()

    def _radio_answer(self, state: str) -> None:
        self._radio_busy = False
        was, self.bt_state = self.bt_state, state
        self.bt_text.setText(BLUETOOTH.get(state, ""))
        self.bt_banner.setVisible(state in BLUETOOTH)
        if was == "off" and state == "on":
            if self.pages.currentIndex() == 0:
                self.search()                                    # switched on: look again by itself
            elif self.step_bt.isVisible():
                self._say("Bluetooth is on now. Click Connect.")
        elif state == "off" and self.pages.currentIndex() == 1 and self._bt_step:
            self._failed("Bluetooth is switched off on this PC. Switch it on, then click Connect.")

    @staticmethod
    def open_bluetooth_settings() -> None:
        try:
            os.startfile(bluetooth.SETTINGS_URL)
        except OSError:
            pass

    def _tick(self) -> None:
        while not self._jobs.empty():
            token, fn, value = self._jobs.get()
            if token is None or token == self._token:            # None: answers that belong to no page
                fn(value)
        if self.bt_state == "off" and time.monotonic() >= self._radio_next:
            self._check_radio()
        if self.finder and self.pages.currentIndex() == 0:
            for f in self.finder.news():
                self._show_found(f)
            busy = self.finder.running
            self.bar.setValue(int(self.finder.progress * 1000) if busy else 1000)
            self.bar.setVisible(busy)
            if not busy and self._searching:
                self._searching = False
                self.again.setEnabled(True)
                self._say_result()

    def _page(self, i: int, title: str, *buttons) -> None:
        """Show page i. buttons: widgets for the bottom row; None = space."""
        self._token += 1
        self.title.setText(title)
        self.pages.setCurrentIndex(i)
        while self.foot.count():
            w = self.foot.takeAt(0).widget()
            if w:
                w.setParent(None)
        for b in buttons:
            if b is None:
                self.foot.addStretch(1)
            else:
                self.foot.addWidget(b)
                b.show()

    @staticmethod
    def _button(text: str, click, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setAutoDefault(False)
        if primary:
            b.setObjectName("primary")
        b.clicked.connect(lambda: click())
        return b

    @staticmethod
    def _scroll(inner: QWidget) -> QScrollArea:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setWidget(inner)
        return sc

    @staticmethod
    def _empty(lay) -> None:
        while lay.count():
            w = lay.takeAt(0).widget()
            if w:
                w.hide()
                w.deleteLater()

    def done(self, result: int) -> None:
        self.timer.stop()
        self._token += 1
        if self.finder:
            self.finder.stop()
        self._end_trial()
        super().done(result)

    # -------------------------------------------------------------------------------------- searching --
    def _build_search(self) -> None:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        self.bt_banner = QFrame()
        self.bt_banner.setObjectName("banner")
        bl = QHBoxLayout(self.bt_banner)
        bl.setContentsMargins(14, 10, 12, 10)
        bl.setSpacing(12)
        self.bt_text = label("", "")
        self.bt_text.setWordWrap(True)
        bl.addWidget(self.bt_text, 1)
        bl.addWidget(self._button("Open Bluetooth settings", self.open_bluetooth_settings, True))
        self.bt_banner.hide()
        v.addWidget(self.bt_banner)
        self.search_text = label("", "muted")
        v.addWidget(self.search_text)
        self.problem_text = label("", "")                        # what stood in the way of the search, easy to see
        self.problem_text.setWordWrap(True)
        self.problem_text.setStyleSheet(f"color:{theme.WARN}")
        self.problem_text.hide()
        v.addWidget(self.problem_text)
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        v.addWidget(self.bar)
        inner = QWidget()
        self.rows = QVBoxLayout(inner)
        self.rows.setContentsMargins(0, 0, 8, 0)
        self.rows.setSpacing(8)
        self.rows.addStretch(1)
        v.addWidget(self._scroll(inner), 1)
        self.far = self._button("", self._show_far)              # lights that are probably a neighbor's stay hidden
        self.far.hide()
        v.addWidget(self.far)
        self.pages.addWidget(page)
        self.hits: dict[str, tuple[Found, Row, QPushButton]] = {}
        self.again = self._button("Search again", self.search)
        self.other = self._button("My light isn't in the list", self.show_manual)
        self.close_btn = self._button("Close", self.accept)
        self._searching = False

    def show_search(self) -> None:
        self._page(0, "Add a light", self.again, self.other, None, self.close_btn)
        self.close_btn.setText("Done" if self.added else "Close")
        for f, _row, b in self.hits.values():
            self._set_button(f, b)
        if self.finder is None:
            self.search()

    def search(self) -> None:
        if self.finder:
            self.finder.stop()
        self._empty(self.rows)
        self.rows.addStretch(1)
        self.hits = {}
        self.show_far = False
        self.far.hide()
        self.again.setEnabled(False)
        self.problem_text.hide()
        self._searching = True
        self.search_text.setText("Looking for lights in your home network, over Bluetooth, on USB and in OpenRGB …")
        self.finder = Finder().start()
        self._check_radio()

    def _say_result(self) -> None:
        n = sum(not f.far_away for f, _r, _b in self.hits.values())
        text = ("No lights found. Is the light switched on and, for Wi-Fi, in the same network as this PC? A Hue lamp without a "
                "bridge only shows up while no phone is connected to it: in the Hue app, Settings → Voice assistants → Make "
                "discoverable. \"My light isn't in the list\" below says what else some brands need." if not n else
                "That's all that answered. Anything missing? Click \"My light isn't in the list\".")
        self.search_text.setText(text)
        problems = [p for p in dict.fromkeys(self.finder.problems)
                    if not (self.bt_banner.isVisible() and p.startswith("Bluetooth is switched off"))]   # the notice says it
        self.problem_text.setText("\n".join(problems))
        self.problem_text.setVisible(bool(problems))

    def _show_found(self, f: Found) -> None:
        below = " · ".join(x for x in (family(f.type).TITLE if f.type not in ("hass", "openrgb", "bluetooth", "hue") else "", f.where, f.note) if x)
        if f.far_away:
            below += " · far away: in another room, or a neighbor's"
        old = self.hits.get(f.id)
        if old:                                                  # now with its real name
            old[1].name.setText(f.name)
            old[1].below.setText(below)
            return
        b = self._button("", lambda: self._picked(f), True)
        row = Row(icon_for(f), f.name, below, b)
        self._set_button(f, b)
        near = sum(not x.far_away for x, _r, _b in self.hits.values())
        self.rows.insertWidget(self.rows.count() - 1 if f.far_away else 0 if f.step in ("bridge", "token", "list") else near, row)
        self.hits[f.id] = (f, row, b)
        if f.far_away:
            row.setVisible(self.show_far)
            n = len(self.hits) - near
            self.far.setText(f"{n} Bluetooth light{'s are' if n > 1 else ' is'} far away and probably a neighbor's. Show anyway")
            self.far.setVisible(not self.show_far)

    def _show_far(self) -> None:
        self.show_far = True
        self.far.hide()
        for f, row, _b in self.hits.values():
            row.setVisible(True)

    def _set_button(self, f: Found, b: QPushButton) -> None:
        have = self.engine.is_added(f.id)
        hub = f.id in self.engine.cfg["hubs"]
        b.setText("Added" if have else "Choose lights" if hub or f.step == "list" else "Add" if not f.step else "Connect")
        b.setEnabled(not have)

    def _picked(self, f: Found) -> None:
        hub = self.engine.cfg["hubs"].get(f.id)
        if hub:
            hub["address"] = f.entry["address"]
            self._load_lights(hub, f)
        elif f.step == "list":
            self._load_lights(f.entry)
        elif f.step == "token":
            self._ask_token(f)
        elif f.step:
            self.show_step(f)
        else:
            self._add([f])

    # ------------------------------------------------------------------------------------- connecting --
    def _build_step(self) -> None:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 8, 0, 0)
        v.setSpacing(14)
        self.step_text = label("", "")
        v.addWidget(self.step_text)
        self.status = label("", "h3")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        self.step_bt = self._button("Open Bluetooth settings", self.open_bluetooth_settings, True)
        self.step_bt.hide()
        v.addWidget(self.step_bt, 0, Qt.AlignLeft)
        v.addStretch(1)
        self.pages.addWidget(page)

    def _back(self) -> QPushButton:
        return self._button("Back", self._to_search)

    def _to_search(self) -> None:
        self._end_trial()
        self.show_search()

    def show_step(self, f: Found) -> None:
        title, text = STEPS[f.step]
        self._bt_step = f.step in ("pair", "try")                # needs this PC's Bluetooth
        self.step_text.setText(text)
        self._say("")
        if f.step in ("bridge", "hold"):
            self._page(1, title, self._back(), None)
            self._say("Waiting for the button …")
            self._wait_for_button(f, PATIENCE)
        else:
            self._check_radio()                                  # Bluetooth off? say so before Connect is clicked
            go = self._button("Connect", lambda: None, True)
            go.clicked.connect(lambda: (go.setEnabled(False), self._say("Connecting … this can take up to half a minute."),
                                        self._connect(f, go)))
            self._page(1, f"{title}: {f.name}" if f.step == "try" else title, self._back(), None, go)

    def _wait_for_button(self, f: Found, left: int) -> None:
        def answered(yes: bool) -> None:
            if yes:
                self._say("Connected.")
                if getattr(family(f.type), "HUB", False):
                    if f.id in self.engine.cfg["hubs"]:
                        self.engine.save()                       # connected again: the lamps go on by themselves
                    self._load_lights(f.entry)
                else:
                    self._add([f])
            elif left <= 0:
                self._failed("The button wasn't pressed within a minute. Go back and try again.")
            else:
                token = self._token
                QTimer.singleShot(1000, self, lambda: token == self._token and self._wait_for_button(f, left - 1))
        self._later(lambda: family(f.type).pair(f.entry), answered)

    def _connect(self, f: Found, go: QPushButton) -> None:
        def failed(text: str) -> None:
            go.setEnabled(True)
            self._failed(text)
        if f.step == "try":
            self.trial = bluetooth.Trial(f.entry["address"])
            self._later(self.trial.connect, lambda langs: self._try_next(f, langs, 0), failed)
            return

        def once() -> None:
            d = family(f.type).open(f.entry, self.engine.cfg)    # pairs, reads its state and lets go of it again
            d._open()
            d._close()
            f.entry.pop("before", None)
        self._later(once, lambda _x: self._add([f]), failed)

    def _try_next(self, f: Found, langs: list[str], i: int) -> None:
        if i >= len(langs):
            self._end_trial()
            self._page(1, "Try out this light", self._back(), None)
            self.step_text.setText("")
            self._failed("Ulukun doesn't speak this light's language yet. Please open an issue on GitHub with the name of the light.")
            return
        lang = langs[i]
        yes = self._button("Yes, that's right", lambda: self._found_language(f, lang), True)
        no = self._button("No, try the next one", lambda: self._try_next(f, langs, i + 1))
        again = self._button("Show it again", lambda: self._try_next(f, langs, i))
        self._page(1, f"Attempt {i + 1} of {len(langs)}", self._back(), None, again, no, yes)
        self.step_text.setText("Watch the light: it should turn red, then green, then blue.")
        self._say("Did it?")
        for b in (yes, no, again):
            b.setEnabled(False)

        def shown(_x=None) -> None:
            for b in (yes, no, again):
                b.setEnabled(True)
        self._later(lambda: self.trial.show(lang), shown, lambda text: (shown(), self._say("Did it? (The light didn't confirm it.)")))

    def _found_language(self, f: Found, lang: str) -> None:
        self._end_trial()
        f.entry["language"], f.step = lang, ""
        self._add([f])

    def _end_trial(self) -> None:
        if self.trial:
            t, self.trial = self.trial, None
            threading.Thread(target=t.close, daemon=True).start()

    # -------------------------------------------------------------------- lists: choose lights, say where they are --
    def _build_list(self) -> None:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        self.list_text = label("", "muted")
        v.addWidget(self.list_text)
        inner = QWidget()
        self.list_rows = QVBoxLayout(inner)
        self.list_rows.setContentsMargins(0, 0, 8, 0)
        self.list_rows.setSpacing(8)
        v.addWidget(self._scroll(inner), 1)
        self.pages.addWidget(page)

    def _ask_token(self, f: Found) -> None:
        self.show_manual(MANUAL.index("Home Assistant"), f.entry["url"])
        self._hub_id = f.id

    def _load_lights(self, hub: dict, again: Found | None = None) -> None:
        """again: this hub was connected before. If it has forgotten us (a reset), offer to connect it once more."""
        self._page(1, "Reading the lights …", self._back(), None)
        self.step_text.setText("")
        self._say("One moment …")

        def failed(text: str) -> None:
            self._failed(text)
            if again and again.step in ("bridge", "token"):
                self.foot.addWidget(self._button("Connect it again", lambda: self._ask_token(again) if again.step == "token" else
                                                 self.show_step(Found(hub["type"], hub["id"], hub["name"], "", hub, step="bridge")), True))
        self._later(lambda: family(hub["type"]).lights(hub), lambda rows: self._choose(hub, rows), failed)

    def _choose(self, hub: dict, rows: list[Found]) -> None:
        self.checks: list[tuple[ToggleSwitch, Found]] = []
        go = self._button("Next", lambda: self._add([f for c, f in self.checks if c.isChecked() and c.isEnabled()], hub), True)
        self._page(2, "Which lights may Ulukun use?", self._back(), None, go)
        self.list_text.setText("Switch on the lights near your PC. Ulukun leaves all others alone, and you can change this any time."
                               if rows else "There are no lights yet.")
        self._empty(self.list_rows)

        def count() -> None:
            n = sum(c.isChecked() and c.isEnabled() for c, _f in self.checks)
            go.setEnabled(n > 0)
            go.setText(f"Add {n} light{'s' if n != 1 else ''}" if n else "Add")
        for f in rows:
            c = ToggleSwitch(False, self.app.accent)
            if self.engine.is_added(f.id):
                c.setChecked(True)
                c.setEnabled(False)
            c.toggled.connect(count)
            self.checks.append((c, f))
            self.list_rows.addWidget(Row(icon_for(f), f.name, " · ".join(x for x in (f.where, f.note) if x), c))
        self.list_rows.addStretch(1)
        count()

    def _add(self, lights: list[Found], hub: dict | None = None) -> None:
        if hub is not None:                                      # a hub that is known already may have a new key or address
            self.engine.cfg["hubs"].setdefault(hub["id"], hub).update(hub)
        new = [self.engine.add_light(f.entry).info.key for f in lights]
        self.added += new
        self.app.lights_changed()
        self.show_places(new)

    def show_places(self, keys: list[str]) -> None:
        more = self._button("Add another light", self.show_search)
        self._page(2, "Where is it?" if len(keys) == 1 else "Where are they?", more, None, self._button("Done", self.accept, True))
        self.list_text.setText("Seen from the front of your monitor. In Cinema and Gaming, each light copies the part of the picture next "
                               "to it. Not sure which light is which? Let it blink.")
        self._empty(self.list_rows)
        for k in keys:
            d = self.engine.device(k)
            if d is None:
                continue
            blink = self._button("Blink", lambda k=k: self.engine.blink(k))
            blink.setToolTip("Flashes this light for a few seconds.")
            if isinstance(d, PlacedDevice):
                row = Row(icon_of_kind(d.info.kind), d.info.name, d.info.location, PlaceControls(self.app, k, self.app.lights_changed), blink)
            else:
                row = Row(icon_of_kind(d.info.kind), d.info.name, d.info.location, blink)
            self.list_rows.addWidget(row)
        self.list_rows.addStretch(1)

    # -------------------------------------------------------------------------------------------- by hand --
    def _build_manual(self) -> None:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(12)
        tips = label(TIPS, "")
        tips.setTextFormat(Qt.RichText)
        tips.setOpenExternalLinks(True)
        v.addWidget(tips)
        v.addWidget(label("Or enter it yourself", "h2"))
        self.kind = QComboBox()
        self.kind.addItems(MANUAL)
        self.kind.currentIndexChanged.connect(self._manual_form)
        v.addWidget(self.kind)
        self.form_box = QWidget()
        self.form = QFormLayout(self.form_box)
        self.form.setContentsMargins(0, 0, 0, 0)
        self.form.setVerticalSpacing(9)
        v.addWidget(self.form_box)
        self.manual_status = label("", "")
        v.addWidget(self.manual_status)
        v.addStretch(1)
        guard_wheel(page)
        self.pages.addWidget(self._scroll(page))
        self.fields: dict[str, QWidget] = {}
        self._manual_form()

    def show_manual(self, kind: int | None = None, address: str = "") -> None:
        self._hub_id = ""
        self.add_btn = self._button("Connect", self._manual_go, True)
        self._page(3, "My light isn't in the list" if kind is None else MANUAL[kind], self._back(), None, self.add_btn)
        if kind is not None:
            self.kind.setCurrentIndex(kind)
            self._manual_form()
            self.fields["address"].setText(address)
        self.manual_status.setText("")

    def _manual_form(self, _i: int = 0) -> None:
        while self.form.rowCount():
            self.form.removeRow(0)
        self.fields = {}
        i = self.kind.currentIndex()

        def text(key: str, name: str, hint: str = "", secret: bool = False, help_text: str = "") -> None:
            w = QLineEdit()
            w.setPlaceholderText(hint)
            if secret:
                w.setEchoMode(QLineEdit.Password)
            put(key, name, w, help_text)

        def number(key: str, name: str, value: int, low: int, high: int, help_text: str = "") -> None:
            w = QSpinBox()
            w.setRange(low, high)
            w.setValue(value)
            put(key, name, w, help_text)

        def pick(key: str, name: str, options: list, help_text: str = "") -> None:
            w = QComboBox()
            for o in options:
                w.addItem(*(o[::-1] if isinstance(o, tuple) else (o, o)))
            put(key, name, w, help_text)

        def put(key, name, w, help_text) -> None:
            self.fields[key] = w
            if help_text:
                box = QWidget()
                h = QHBoxLayout(box)
                h.setContentsMargins(0, 0, 0, 0)
                h.addWidget(w, 1)
                h.addWidget(InfoButton(name, help_text))
                w = box
            self.form.addRow(label(name, "plain"), w)
        order = ("Colors in this order", pixels.ORDERS, "If red and green are swapped, try GRB.")
        if i == 0:
            text("address", "Address", "192.168.1.20", help_text="In the Hue app, open Settings and tap your bridge: its IP address is shown there.")
        elif i == 1:
            text("address", "Address", "192.168.1.30", help_text="The address you open your WLED's page with.")
        elif i == 2:
            text("address", "Address", "http://homeassistant.local:8123", help_text="The address you open Home Assistant with in a browser.")
            text("token", "Access token", "paste it here", True,
                 "In Home Assistant, click your name at the bottom left → Security → Long-lived access tokens → Create token. Copy it and "
                 "paste it here.\n\nThe token opens your whole Home Assistant, so never give it to anyone. Ulukun stores it encrypted on "
                 "this PC and sends it only to the address above.")
        elif i == 3:
            pick("protocol", "Protocol", pixels.PROTOCOLS, "What your controller understands. WLED, Pixelblaze and Falcon know DDP; stage "
                                                           "equipment usually Art-Net or sACN. Its manual or web page says it.")
            text("address", "Address", "192.168.1.40")
            number("count", "LEDs", 60, 1, 4000)
            pick("order", *order)
            number("universe", "First universe", 1, 0, 32000, "Only for sACN and Art-Net: the number your controller listens to. Each universe "
                                                              "holds 170 LEDs; longer strips use the following ones, too.")
        elif i == 4:
            ports = usbleds.ports()
            pick("port", "USB device", ports or [("", "No USB serial device is plugged in")],
                 "The board's connection. If there are several, unplug the board, come back here and see which one is missing.")
            pick("protocol", "Language", usbleds.PROTOCOLS, "Most sketches and WLED use Adalight.")
            number("count", "LEDs", 60, 1, 2000)
            pick("speed", "Speed", usbleds.SPEEDS, "Must be the same as in the program on your board. 115200 is the most common.")
            pick("order", *order)
        else:
            text("address", "Address", "192.168.1.10", help_text="The other PC's address. OpenRGB's SDK Server must be started there.")
            number("port", "Port", openrgb.PORT, 1, 65535)
        guard_wheel(self.form_box)

    def _value(self, key: str):
        w = self.fields[key]
        return w.text().strip() if isinstance(w, QLineEdit) else w.value() if isinstance(w, QSpinBox) else w.currentData()

    def _manual_go(self) -> None:
        i, v = self.kind.currentIndex(), {k: self._value(k) for k in self.fields}
        if not v.get("address", "x") or not v.get("port", "x") or not v.get("token", "x"):
            return self._manual_failed("Please fill in every field.")
        self.add_btn.setEnabled(False)
        self.manual_status.setStyleSheet("")
        self.manual_status.setText("Connecting …")
        try:
            if i == 0:
                self._later(lambda: hue.find_at(v["address"]), self.show_step, self._manual_failed)
            elif i == 1:
                self._later(lambda: wled.look(v["address"]), self._add_entry, self._manual_failed)
            elif i == 2:
                from ..secret import hide
                hub = {**hass.hub_at(v["address"]), "key": hide(v["token"])}
                hub["id"] = self._hub_id or hub["id"]            # found in the network: keep the name it has there
                self.fields["token"].clear()
                self._later(lambda: hass.pair(hub), lambda _ok: self._load_lights(hub), self._manual_failed)
            elif i == 3:
                self._add_entry(pixels.entry_for(v["protocol"], v["address"], v["count"], v["order"], v["universe"]))
            elif i == 4:
                self._add_entry(usbleds.entry_for(v["port"], v["protocol"], v["count"], int(v["speed"]), v["order"]))
            else:
                hub = openrgb.hub_at(v["address"], v["port"])
                self._later(lambda: openrgb.pair(hub), lambda _ok: self._load_lights(hub), self._manual_failed)
        except ValueError as e:
            self._manual_failed(str(e))

    def _add_entry(self, entry: dict) -> None:
        self._add([Found(entry["type"], entry["id"], entry["name"], "", entry)])

    def _manual_failed(self, text: str) -> None:
        self.add_btn.setEnabled(True)
        self.manual_status.setText(text)
        self.manual_status.setStyleSheet(f"color:{theme.ERR}")
