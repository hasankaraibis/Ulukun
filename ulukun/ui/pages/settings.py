"""Advanced → Settings: window behaviour, startup, shortcuts, look, performance, about."""
from __future__ import annotations

import os
import subprocess

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from ... import __version__, autostart, claude
from ... import config as cfgmod
from .. import theme
from ...devices import ADDED, PLUG_IN
from ..shortcuts import ShortcutList
from ..widgets import Card, InfoButton, ToggleSwitch, label

LAMPS = [("restore", "Go back to how they were"), ("dark", "Switch off"), ("keep", "Stay as they are")]
CLOSE = [("tray", "Hide next to the clock (tray)"), ("minimize", "Minimize to the taskbar"),
         ("quit", "Quit Ulukun (lights turn off)")]


def _row(card: Card, text: str, help_text: str, widget) -> None:
    h = QHBoxLayout()
    name = label(text, "")
    name.setWordWrap(False)
    h.addWidget(name)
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

        # lamps
        c = Card("Lamps", icon=theme.I_LAMP)
        self.lamps = QComboBox()
        for k, t in LAMPS:
            self.lamps.addItem(t, k)
        self.lamps.setCurrentIndex(max(0, self.lamps.findData(cfg["lamps_on_quit"])))
        self.lamps.currentIndexChanged.connect(lambda _i: self._set("lamps_on_quit", self.lamps.currentData()))
        _row(c, "When Ulukun closes, lamps", "What Wi-Fi, Bluetooth and Hue lights do when you quit Ulukun or shut down the PC. 'Go back "
             "to how they were' means: the light they had before Ulukun started.\n\nIf you have switched the lights off in Ulukun, they "
             "stay off. USB strips and keyboards always go dark.", self.lamps)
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
        _row(c, "Enable shortcuts", "These work anywhere in Windows, even when Ulukun is hidden, and always switch "
             "all your lights.\n\nClick the keys of a shortcut to change them. With 'Add shortcut' any mode or effect "
             "can have its own, for example Ctrl+Alt+R for Rain.", self.hk)
        self.shortcuts = ShortcutList(app)
        c.lay.addWidget(self.shortcuts)
        v.addWidget(c)

        # AI apps
        c = Card("Claude and other AI apps", icon=theme.I_AI)
        self.ai = ToggleSwitch(cfg["ai_control"], app.accent)
        self.ai.toggled.connect(app.set_ai_control)
        _row(c, "Let AI apps control Ulukun", "When this is on, an AI app you connected, or the 'ulukun' command in a "
             "terminal, can do what the buttons here do: change lights, modes, shortcuts and settings, and help you set "
             "up an LED strip.\n\nIt only works on this PC and only for your Windows account. They can't see your "
             "screen. What you ask an AI app, and Ulukun's answers (like which lights you have), go through that app as "
             "usual.", self.ai)
        self.claude_btn = QPushButton("")
        self.claude_btn.clicked.connect(self._claude)
        _row(c, "Claude", "Adds Ulukun to the tools Claude can use, in the Claude app and in Claude Code. The Claude "
             "app looks for new tools only when it starts, so quit it completely afterwards and open it again. Then just "
             "ask: 'Make my lights rain, but dimmer' or 'Help me set up my LED strip'.\n\nOnly Ulukun's own entry in Claude's settings is added or removed.",
             self.claude_btn)
        self.claude_text = label("", "muted")
        c.lay.addWidget(self.claude_text)
        self.copy_btn = QPushButton("Copy settings")
        self.copy_btn.clicked.connect(self._copy)
        _row(c, "Another AI app", "For apps that can use MCP servers: copies the few lines they need, ready to paste into "
             "their MCP settings.", self.copy_btn)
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
                              "anywhere.\n\nWorks with:\n" + "\n".join(f"• {x}" for x in PLUG_IN + ADDED), "muted"))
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

    def _claude(self) -> None:
        """Connect or disconnect. Connecting also allows it: that is what the user wants then."""
        try:
            if claude.connected():
                self.app.control.stop_watching_claude()          # first, or it would be put back
                claude.disconnect()
            else:
                claude.connect()
                self.app.control.watch_claude()
                self.app.set_ai_control(True)
        except claude.ClaudeError as e:
            QMessageBox.warning(self.window(), "Claude", str(e))
        self.refresh_values()

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(claude.snippet())
        self.copy_btn.setText("Copied")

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

    def refresh(self) -> None:
        self.refresh_values()
        self.refresh_shortcuts()

    def refresh_values(self) -> None:
        """Show what was changed from outside this page (except the shortcuts). Sends nothing."""
        cfg = self.engine.cfg
        for w, show, value in ((self.ai, self.ai.setChecked, cfg["ai_control"]),
                               (self.autostart, self.autostart.setChecked, autostart.is_enabled()),
                               (self.minimized, self.minimized.setChecked, cfg["start_minimized"]),
                               (self.close_box, self.close_box.setCurrentIndex,
                                max(0, self.close_box.findData(cfg["close_behavior"]))),
                               (self.lamps, self.lamps.setCurrentIndex, max(0, self.lamps.findData(cfg["lamps_on_quit"]))),
                               (self.fps, self.fps.setCurrentIndex, max(0, self.fps.findData(cfg["fps"])))):
            w.blockSignals(True)
            show(value)
            w.blockSignals(False)
            w.update()
        self._mark_accent()
        self.copy_btn.setText("Copy settings")
        if self.app.stack.currentWidget() is self:        # reads Claude's files, so only when it is on screen
            self._show_claude()

    def _show_claude(self) -> None:
        here = claude.connected()
        self.claude_btn.setText("Disconnect Claude" if here else "Connect to Claude")
        waiting = [n for n in here if n in self.engine.cfg["claude_waiting"]]
        ready = [n for n in here if n not in waiting]
        text = [f"Ready: {' and '.join(ready)}. Just ask in a new chat."] if ready else []
        if claude.CODE in waiting:
            text.append("Claude Code: one step left. Start a new session.")
        if claude.APP in waiting:
            text.append("Claude app: one step left. Quit it completely and open it again. Closing its window isn't enough: "
                        "right-click its icon next to the clock and choose Quit.")
        if here and not self.engine.cfg["ai_control"]:
            text = ["Connected, but Claude can't do anything while the switch above is off."]
        self.claude_text.setText("\n".join(text) or "Not connected.")

    def refresh_shortcuts(self) -> None:
        self.hk.blockSignals(True)
        self.hk.setChecked(self.engine.cfg["hotkeys_enabled"])
        self.hk.blockSignals(False)
        self.hk.update()
        self.shortcuts.refresh()
