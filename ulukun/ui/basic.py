"""Home screen (the whole Basic view): power, brightness, Linked/Separate devices, Quick Modes,
Quick effects slider, 'Adjust' panel and live preview."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout, QWidget

import numpy as np

from .. import modes
from ..effects import BY_NAME, Param
from . import theme
from .preview import Preview
from .swatch import swatch_pixmap
from .widgets import (BigEffectTile, Card, Dots, HScroll, InfoButton, ModeButton, Pager, ParamForm, Segmented, ToggleSwitch,
                      glyph, label)

# (effect, tile title, short description) — shown after the Quick Modes in the same slider
QUICK = [("Screen Sync", "Screen Sync", "Lights copy the edges of your screen."),
         ("Solid Color", "Solid Color", "One steady color. Pick it under Adjust."),
         ("Calm Breath", "Calm Breath", "One color slowly fading in and out."),
         ("Two-Color Fade", "Two-Color Fade", "Gently fades between two colors."),
         ("Color Drift", "Color Drift", "All lights slowly travel through every color."),
         ("Rainbow River", "Rainbow River", "A rainbow flowing around the screen and keys."),
         ("Color Carousel", "Color Carousel", "A rainbow spinning around a center."),
         ("Blend Wave", "Blend Wave", "Two colors blending in a moving wave."),
         ("Swell", "Swell", "Two colors rippling back and forth."),
         ("Shooting Star", "Shooting Star", "A bright light with a tail racing around."),
         ("Night Sky", "Night Sky", "Lights twinkle like stars."),
         ("Rain", "Rain", "Drops of light falling down."),
         ("Thunderstorm", "Thunderstorm", "Random lightning flashes."),
         ("Music Bars", "Music Bars", "Each part lights up with bass, mids or treble."),
         ("Music Pulse", "Music Pulse", "All lights pulse with the beat."),
         ("Off", "Off", "Lights off (on the selected devices).")]
PER_PAGE = 6

BRIGHT = Param("__brightness", "Brightness", "float", 1.0, 0.05, 1.0, 0.01,
               help="How bright this effect is on the selected device(s). "
                    "(The slider at the top dims everything at once.)")


def dot_icon(rgb) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(*[int(v * 255) for v in np.clip(rgb, 0, 1)]))
    p.drawEllipse(1, 1, 12, 12)
    p.end()
    return QIcon(pm)


class HomePage(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.engine = app.engine
        self.sel: str | None = None          # selected device in Separate mode
        self._shown = None
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 14, 24, 16)
        v.setSpacing(12)

        # --- power + overall brightness
        bar = Card()
        bl = QHBoxLayout()
        bar.lay.addLayout(bl)
        self.power = ToggleSwitch(self.engine.cfg["power"], app.accent)
        self.power.setFixedSize(58, 32)
        self.power.toggled.connect(app.set_power)
        bl.addWidget(self.power)
        self.power_lbl = label("", "h2")
        self.power_lbl.setMinimumWidth(110)
        bl.addWidget(self.power_lbl)
        bl.addSpacing(18)
        bl.addWidget(glyph(theme.I_SUN, 16, theme.MUTED))
        self.bright = QSlider(Qt.Horizontal)
        self.bright.setRange(5, 100)
        self.bright.valueChanged.connect(self._bright_changed)
        bl.addWidget(self.bright, 1)
        self.bright_lbl = QLabel()
        self.bright_lbl.setFixedWidth(44)
        bl.addWidget(self.bright_lbl)
        bl.addWidget(InfoButton("Overall brightness", "Dims or brightens all lights at once, whatever mode or effect "
                                "is on. Each mode also has its own brightness under 'Adjust'.\n\n"
                                "There are keyboard shortcuts for brighter and dimmer too: see Advanced → Settings."))
        bl.addSpacing(12)
        self.status = QLabel()
        self.status.setObjectName("chip")
        bl.addWidget(self.status)
        v.addWidget(bar)

        # --- notice: something needs the user's attention (no lights, port in use, strip not set up)
        self.notice = QFrame()
        self.notice.setObjectName("banner")
        nl = QHBoxLayout(self.notice)
        self.notice_text = label("", "")
        nl.addWidget(self.notice_text, 1)
        self.notice_btn = QPushButton("")
        self.notice_btn.clicked.connect(lambda: self._notice_action())
        nl.addWidget(self.notice_btn)
        self._notice_action = lambda: None
        v.addWidget(self.notice)

        # --- devices: linked / separate
        dev = QHBoxLayout()
        dev.addWidget(label("Devices", "h2"))
        dev.addWidget(InfoButton("Linked or separate devices",
                                 "Linked: every mode or effect you pick goes to all your lights together.\n\n"
                                 "Separate: pick a device first (the buttons that appear), then pick a mode or "
                                 "effect just for it. For example Cinema on the LED strip and Rest on the "
                                 "keyboards.\n\nShortcuts, the tray menu and automation always switch all devices."))
        dev.addSpacing(8)
        self.link = Segmented(["Linked", "Separate"], "Linked" if self.engine.cfg.get("linked", True) else "Separate")
        self.link.changed.connect(lambda v: app.set_linked(v == "Linked"))
        dev.addWidget(self.link)
        dev.addSpacing(10)
        inner = QWidget()
        self.chips_box = QHBoxLayout(inner)
        self.chips_box.setContentsMargins(0, 0, 0, 0)
        self.chips_box.setSpacing(8)
        self.chips_area = HScroll()                  # many lights: scroll sideways with the mouse wheel
        self.chips_area.setWidgetResizable(True)
        self.chips_area.setFixedHeight(38)
        self.chips_area.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chips_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chips_area.setWidget(inner)
        dev.addWidget(self.chips_area, 1)
        self.link_hint = label("", "muted")
        self.link_hint.setWordWrap(False)
        dev.addWidget(self.link_hint)
        add = QPushButton("Add a light")
        add.setToolTip("Wi-Fi and Bluetooth lights, Philips Hue, Home Assistant, PC parts and more.")
        add.clicked.connect(app.add_light)
        dev.addWidget(add)
        v.addLayout(dev)
        self.chips: dict[str, QPushButton] = {}
        self._chip_cols: dict[str, tuple] = {}

        # --- one slider: page 1 = Quick modes, next pages = Quick effects
        head = QHBoxLayout()
        self.section_title = label("Quick modes", "h2")
        head.addWidget(self.section_title)
        head.addWidget(InfoButton("Quick modes and effects",
                                  "Page 1: Quick modes. One click sets everything (effect, brightness, smoothness, "
                                  "keyboards).\n\n"
                                  "Slide to the next pages for Quick effects: a single color, breathing, rainbow, "
                                  "music and more.\n\nSlide with the ‹ › buttons, the dots, or the mouse wheel / "
                                  "touchpad over the tiles. Whatever you pick can be changed under 'Adjust'. There you can "
                                  "also give it a keyboard shortcut that works anywhere in Windows."))
        head.addStretch(1)
        self.page_hint = label("", "muted")
        self.page_hint.setWordWrap(False)
        head.addWidget(self.page_hint)
        head.addSpacing(8)
        self.prev_btn = QPushButton("‹")
        self.next_btn = QPushButton("›")
        n_pages = 1 + (len(QUICK) + PER_PAGE - 1) // PER_PAGE
        self.dots = Dots(n_pages, app.accent)
        for b in (self.prev_btn, self.next_btn):
            b.setFixedSize(34, 30)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet("font-size:15pt; padding:0 0 3px 0;")
        head.addWidget(self.prev_btn)
        head.addWidget(self.dots)
        head.addWidget(self.next_btn)
        v.addLayout(head)

        self.pager = Pager(250)
        self.tiles: dict[str, ModeButton] = {}
        page = QWidget()
        grid = QGridLayout(page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)
        for i, mid in enumerate(modes.ORDER):
            t = ModeButton(mid, modes.DEFAULT_MODES[mid])
            t.clicked.connect(lambda _=False, m=mid: app.apply_mode(m, self.keys()))
            grid.addWidget(t, i // 3, i % 3)
            self.tiles[mid] = t
        self.pager.add_page(page)
        self.effect_tiles: dict[str, BigEffectTile] = {}
        for start_i in range(0, len(QUICK), PER_PAGE):
            page = QWidget()
            grid = QGridLayout(page)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(12)
            for j, (name, title, desc) in enumerate(QUICK[start_i:start_i + PER_PAGE]):
                t = BigEffectTile(name, title, desc, swatch_pixmap(name, 300, 30))
                t.clicked.connect(lambda _=False, n=name: app.apply_effect(n, self.keys()))
                grid.addWidget(t, j // 3, j % 3)
                self.effect_tiles[name] = t
            for j in range(len(QUICK[start_i:start_i + PER_PAGE]), PER_PAGE):   # keep tile sizes equal
                grid.addWidget(QWidget(), j // 3, j % 3)
            grid.setRowStretch(2, 1)
            self.pager.add_page(page)
        self.prev_btn.clicked.connect(lambda: self.pager.go(self.pager.idx - 1))
        self.next_btn.clicked.connect(lambda: self.pager.go(self.pager.idx + 1))
        self.dots.clicked.connect(lambda i: self.pager.go(i))
        self.pager.pageChanged.connect(self._page_changed)
        v.addWidget(self.pager)
        self._page_changed(0)

        # --- adjust + preview
        row = QHBoxLayout()
        row.setSpacing(16)
        self.adjust = Card()
        self.adjust_title = label("", "h2")
        self.adjust_sub = label("", "muted")
        self.adjust.lay.addWidget(self.adjust_title)
        self.adjust.lay.addWidget(self.adjust_sub)
        self.form = ParamForm()
        self.adjust.lay.addWidget(self.form)
        self.reset_btn = QPushButton("Reset this mode")
        self.reset_btn.setToolTip("Put this mode back to its original settings.")
        self.reset_btn.clicked.connect(self._reset)
        self.key_btn = QPushButton("")
        self.key_btn.clicked.connect(lambda: app.edit_shortcut(self._action()))
        rl = QHBoxLayout()
        rl.addWidget(self.key_btn)
        rl.addStretch(1)
        rl.addWidget(self.reset_btn)
        self.adjust.lay.addLayout(rl)
        self.adjust.lay.addStretch(1)
        row.addWidget(self.adjust, 5)
        pv = Card("Live preview", icon=theme.I_EYE)
        self.preview = Preview(self.engine, 150)
        pv.lay.addWidget(self.preview, 1)
        row.addWidget(pv, 6)
        v.addLayout(row, 1)
        self.rebuild_chips()
        self.refresh()

    # ------------------------------------------------------------------------------- selection --
    def keys(self) -> list[str]:
        all_keys = self.engine.keys()
        if self.engine.cfg.get("linked", True) or not all_keys:
            return all_keys
        if self.sel not in all_keys:
            self.sel = all_keys[0]
        return [self.sel]

    def rebuild_chips(self) -> None:
        while self.chips_box.count():
            w = self.chips_box.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.chips = {}
        self._chip_cols = {}
        for d in self.engine.devices:
            b = QPushButton(d.info.name)
            b.setObjectName("chipbtn")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=d.info.key: self.select(k))
            self.chips_box.addWidget(b)
            self.chips[d.info.key] = b
        self.chips_box.addStretch(1)

    def select(self, key: str) -> None:
        self.sel = key
        self.refresh()

    def _page_changed(self, i: int) -> None:
        n = len(self.pager.pages)
        self.dots.set_current(i)
        self.section_title.setText("Quick modes" if i == 0 else "Quick effects")
        self.page_hint.setText("Slide for quick effects ›" if i == 0 else f"Page {i} of {n - 1}")
        self.prev_btn.setEnabled(i > 0)
        self.next_btn.setEnabled(i < n - 1)

    # --------------------------------------------------------------------------------- actions --
    def _bright_changed(self, v: int) -> None:
        self.bright_lbl.setText(f"{v}%")
        self.app.set_brightness(v / 100)

    def _reset(self) -> None:
        mid = modes.common_mode(self.engine, self.keys())
        if mid:
            modes.reset_mode(self.engine, mid)
            self._shown = None
            self.app.refresh_all()

    def _subject(self, keys):
        """What the Adjust panel edits for these devices: ("mode", id) / ("effect", name) / ("mixed", None)."""
        if not keys:
            return ("mixed", None)
        mid = modes.common_mode(self.engine, keys)
        if mid in modes.DEFAULT_MODES:
            return ("mode", mid)
        names = {self.engine.effect_name_for(k) for k in keys}
        if len(names) == 1 and not any(self.engine.mode_for(k) for k in keys):
            return ("effect", names.pop())
        return ("mixed", None)

    def _action(self) -> str | None:
        """What a shortcut for the thing in the Adjust panel would do, e.g. "effect:Rain"."""
        kind, ident = self._subject(self.keys())
        return None if kind == "mixed" else f"{kind}:{ident}"

    def refresh_shortcuts(self) -> None:
        for m, t in self.tiles.items():
            t.set_shortcut(self.app.shortcut_text(f"mode:{m}"))
        for n, t in self.effect_tiles.items():
            t.set_shortcut(self.app.shortcut_text(f"effect:{n}"))
        self.app.shortcut_button(self.key_btn, self._action())

    def _who(self, keys) -> str:
        if len(keys) == len(self.engine.devices):
            return "all devices"
        return ", ".join(self.engine.device(k).info.name for k in keys if self.engine.device(k))

    def _also(self, subject, keys) -> list[str]:
        """Other devices in the same mode: they change too when the mode is adjusted."""
        kind, ident = subject
        return [k for k in modes.devices_in(self.engine, ident) if k not in keys] if kind == "mode" else []

    def _values(self, subject, keys) -> dict:
        """The current value of every setting in the Adjust panel."""
        kind, ident = subject
        if kind == "mode":
            m = modes.get_mode(self.engine.cfg, ident)
            return {p.key: modes.get_value(m, p.key, p.default) for p in modes.adjustable(self.engine, ident)}
        if kind == "effect":
            return {**self.engine.device_effect(keys[0]).v,
                    "__brightness": self.engine.assignment(keys[0]).get("brightness", 1.0)}
        return {}

    def _build_adjust(self, subject, keys) -> None:
        self.form.clear()
        kind, ident = subject
        values = self._values(subject, keys)
        self.reset_btn.setVisible(kind == "mode")
        if kind == "mode":
            m = modes.get_mode(self.engine.cfg, ident)
            self.adjust_title.setText(f"Adjust {m['name']}")
            also = self._also(subject, keys)
            self.adjust_sub.setText(f"Showing on {self._who(keys)}. Changes are saved into this mode"
                                    + (f", so {self._who(also)} will change too." if also else "."))
            self.form.build(modes.adjustable(self.engine, ident), values, lambda path, val, mid=ident: modes.adjust(self.engine, mid, path, val))
        elif kind == "effect":
            eff = self.engine.device_effect(keys[0])
            self.adjust_title.setText(f"Adjust {ident}")
            self.adjust_sub.setText(f"Showing on {self._who(keys)}. {eff.description}")
            params = [BRIGHT] + [p for p in eff.params if p.key != "screen"]

            def setter(k, val, keys=tuple(keys)):
                for key in keys:
                    if k == "__brightness":
                        self.engine.set_device_brightness(key, val)
                    else:
                        self.engine.set_device_param(key, k, val)
                self.engine.save()
            self.form.build(params, values, setter)
        elif not keys:
            self.adjust_title.setText("No lights yet")
            self.adjust_sub.setText("Once a light is connected, its settings appear here.")
        else:
            self.adjust_title.setText("Mixed setup")
            self.adjust_sub.setText("Your devices are showing different things. Switch Devices to 'Separate' "
                                    "and pick a device to adjust it, or pick a mode to set them all at once.")

    def _refresh_notice(self) -> None:
        e = self.engine
        unset = e.strips_without_layout()
        text, btn, action = "", "", lambda: None
        if e.problems:
            text, btn, action = "\n".join(e.problems), "Rescan", lambda: self.app.rescan(forget=True)
        elif not e.devices:
            text = ("No lights yet. Click 'Add a light' for Wi-Fi and Bluetooth lights, Philips Hue and many others.\n"
                    "USB strips and keyboards that Ulukun knows appear by themselves when you plug them in.")
            btn, action = "Add a light", self.app.add_light
        elif unset:
            text = ("Your LED strip isn't set up yet, so its colors may not line up with the screen. "
                    "Tell Ulukun how many LEDs are on each side; it takes a minute.")
            btn, action = "Set up LED strip", lambda: self.app.open_strip_setup(unset[0])
        self.notice_text.setText(text)
        self.notice_btn.setText(btn)
        self._notice_action = action
        self.notice.setVisible(bool(text))

    def refresh(self) -> None:
        self._refresh_notice()
        cfg = self.engine.cfg
        on = cfg["power"]
        self.power.blockSignals(True)
        self.power.setChecked(on)
        self.power.blockSignals(False)
        self.power.update()
        self.power_lbl.setText("Lights on" if on else "Lights off")
        self.bright.blockSignals(True)
        self.bright.setValue(int(round(cfg["brightness"] * 100)))
        self.bright.blockSignals(False)
        self.bright_lbl.setText(f"{int(round(cfg['brightness'] * 100))}%")
        linked = cfg.get("linked", True)
        self.link.select("Linked" if linked else "Separate")
        keys = self.keys()
        for k, b in self.chips.items():
            b.setVisible(not linked)
            b.setChecked(not linked and k in keys)
        self.link_hint.setText("All lights change together." if linked else "Pick a device, then a mode or effect.")
        subject = self._subject(keys)
        for m, t in self.tiles.items():
            t.setChecked(subject == ("mode", m))
        for n, t in self.effect_tiles.items():
            t.setChecked(subject == ("effect", n))
        kinds = tuple(sorted({d.info.kind for d in self.engine.devices}))            # a first lamp brings its own slider
        sig = (subject, tuple(keys), tuple(self._also(subject, keys)), kinds)
        if sig != self._shown:
            self._shown = sig
            self._build_adjust(subject, keys)
        else:                                # same thing, but a value may have been changed on another page
            self.form.set_values(self._values(subject, keys))
        self.app.shortcut_button(self.key_btn, self._action())

    def tick(self) -> None:
        self.preview.refresh()
        e = self.engine
        for k, b in self.chips.items():             # chip dot = the device's current average color
            cols = e.last_colors.get(k)
            if cols is not None and len(cols):
                c = tuple(np.round(np.asarray(cols).mean(axis=0), 2))
                if self._chip_cols.get(k) != c:
                    self._chip_cols[k] = c
                    b.setIcon(dot_icon(c))
        n = len(e.devices)
        errs = [d for d in e.devices if d.last_error]
        if e.auto_off_reasons:
            txt = "Lights paused (" + ", ".join(sorted(e.auto_off_reasons)) + ")"
        elif not n:
            txt = "No devices found"
        elif errs:
            txt = f"{n - len(errs)} of {n} devices OK"
        elif any(d.connecting for d in e.devices):
            txt = "Connecting …"
        else:
            off = sum(not e.device_enabled(d.info.key) for d in e.devices)
            txt = f"{modes.label_for(e)} · {n} device{'s' if n != 1 else ''} connected" + (f", {off} switched off" if off else "")
        self.status.setText(txt)
