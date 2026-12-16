"""Advanced → Settings: window behaviour, startup, shortcuts, look, performance, about."""
from __future__ import annotations

import os
import subprocess

from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ... import __version__, autostart
from ... import config as cfgmod
from ...hotkeys import HOTKEYS
from .. import theme
from ...devices import SUPPORTED
from ..widgets import Card, InfoButton, ToggleSwitch, label

CLOSE = [("tray", "Hide next to the clock (tray)"), ("minimize", "Minimize to the taskbar"),
         ("quit", "Quit Ulukun (lights turn off)")]


def _row(card: Card, text: str, help_text: str, widget) -> None:
    h = QHBoxLayout()
    h.addWidget(label(text, ""))
    if help_text:
        h.addWidget(InfoButton(text, help_text))
    h.addStretch(1)
    h.addWidget(widget)
    card.lay.addLayout(h)


class SettingsPage(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app, self.engine = app, app.engine
        cfg = self.engine.cfg
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 16, 24, 20)
        outer.addWidget(label("Settings", "h1"))
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        holder = QWidget()
        v = QVBoxLayout(holder)
        v.setContentsMargins(0, 8, 8, 0)
        v.setSpacing(12)
        sc.setWidget(holder)
        outer.addWidget(sc, 1)

        # window
        c = Card("Window", icon=theme.I_HOME)
        self.close_box = QComboBox()
        for k, t in CLOSE:
            self.close_box.addItem(t, k)
        self.close_box.setCurrentIndex(max(0, self.close_box.findData(cfg["close_behavior"])))
        self.close_box.currentIndexChanged.connect(self._close_changed)
        _row(c, "When I close the window", "What the X button does. 'Hide next to the clock' keeps the lights running "
             "and puts Ulukun away: click its icon next to the clock (the ^ arrow) to open it again. "
             "'Minimize' keeps it in the taskbar instead. Quitting turns the lights off.", self.close_box)
        v.addWidget(c)

        # startup
        c = Card("Startup", icon="")
        self.autostart = ToggleSwitch(autostart.is_enabled(), app.accent)
        self.autostart.toggled.connect(self._autostart)
        _row(c, "Start with Windows", "Ulukun starts when you log in, with your last mode.", self.autostart)
        self.minimized = ToggleSwitch(cfg["start_minimized"], app.accent)
        self.minimized.toggled.connect(lambda on: self._set("start_minimized", bool(on)))
        _row(c, "Start minimized", "When started with Windows, don't open the window: the lights just come on.",
             self.minimized)
        v.addWidget(c)

        # shortcuts
        c = Card("Keyboard shortcuts", icon=theme.I_KEYBOARD)
        self.hk = ToggleSwitch(cfg["hotkeys_enabled"], app.accent)
        self.hk.toggled.connect(self._hotkeys)
        _row(c, "Enable shortcuts", "These work anywhere in Windows, even when Ulukun is minimized.", self.hk)
        names = {"toggle": "Lights on / off", "brighter": "Brighter", "dimmer": "Dimmer"}
        from ...modes import DEFAULT_MODES
        lines = []
        for _hid, action, _vk, lbl in HOTKEYS:
            what = DEFAULT_MODES[action[5:]]["name"] + " mode" if action.startswith("mode:") else names[action]
            lines.append(f"<tr><td style='padding-right:24px'>{lbl}</td><td>{what}</td></tr>")
        c.lay.addWidget(label("<table>" + "".join(lines) + "</table>", "muted"))
        self.hk_warn = label("", "muted")
        self.hk_warn.hide()
        c.lay.addWidget(self.hk_warn)
        v.addWidget(c)

        # appearance
        c = Card("Appearance", icon=theme.I_EFFECTS)
        h = QHBoxLayout()
        h.addWidget(label("Accent color", ""))
        h.addStretch(1)
        self.accent_btns = {}
        for name, col in theme.ACCENTS.items():
            b = QPushButton()
            b.setFixedSize(28, 28)
            b.setToolTip(name)
            b.clicked.connect(lambda _=False, col=col: self._accent(col))
            h.addWidget(b)
            self.accent_btns[col] = b
        self._mark_accent()
        c.lay.addLayout(h)
        v.addWidget(c)

        # performance
        c = Card("Performance", icon="")
        self.fps = QComboBox()
        for f in (30, 45, 60):
            self.fps.addItem(f"{f} updates per second", f)
        self.fps.setCurrentIndex(max(0, self.fps.findData(cfg["fps"])))
        self.fps.currentIndexChanged.connect(lambda _i: self._set("fps", self.fps.currentData()))
        _row(c, "Light update rate", "How often the lights are updated. 60 is smoothest; 30 uses less CPU. "
             "The LED strip itself can show about 55 updates per second.", self.fps)
        v.addWidget(c)

        # about
        c = Card("About", icon=theme.I_INFO)
        c.lay.addWidget(label(f"Ulukun {__version__}. Free and open source (GPL-3.0). No account, and nothing is sent "
                              "anywhere.\n\nWorks with:\n" + "\n".join(f"• {x}" for x in SUPPORTED), "muted"))
        b = QPushButton("Open settings folder")
        b.clicked.connect(lambda: os.startfile(cfgmod.PATH.parent))
        hh = QHBoxLayout()
        hh.addWidget(b)
        hh.addStretch(1)
        c.lay.addLayout(hh)
        v.addWidget(c)
        v.addStretch(1)

    def _set(self, key, value) -> None:
        self.engine.cfg[key] = value
        self.engine.save()

    def _close_changed(self, _i) -> None:
        self._set("close_behavior", self.close_box.currentData())

    def _hotkeys(self, on: bool) -> None:
        self._set("hotkeys_enabled", bool(on))
        self.app.update_hotkeys()

    def _accent(self, col: str) -> None:
        self._set("accent", col)
        self.app.set_accent(col)
        self._mark_accent()

    def _mark_accent(self) -> None:
        """White ring around the color in use."""
        for col, b in self.accent_btns.items():
            b.setStyleSheet(f"background:{col}; border-radius:14px; border:2px solid "
                            f"{'white' if col == self.engine.cfg['accent'] else col};")

    def _autostart(self, on: bool) -> None:
        try:
            autostart.set_enabled(on)
        except (OSError, subprocess.SubprocessError) as e:
            self.autostart.blockSignals(True)            # it didn't work: show what is really set
            self.autostart.setChecked(autostart.is_enabled())
            self.autostart.blockSignals(False)
            self.autostart.update()
            QMessageBox.warning(self.window(), "Start with Windows", f"Couldn't change the startup setting: {e}")
            return
    def tick(self) -> None:
        failed = self.app.hotkeys_failed
        txt = ("⚠ Already used by another app, so unavailable: " + ", ".join(failed)) \
            if failed and self.engine.cfg["hotkeys_enabled"] else ""
        self.hk_warn.setText(txt)
        self.hk_warn.setVisible(bool(txt))
