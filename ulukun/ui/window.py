"""Main window: header (Basic | Advanced), sidebar, pages, tray, close behaviour, hotkeys, system events."""
from __future__ import annotations

import logging
from ctypes import wintypes

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFrame, QHBoxLayout, QMainWindow, QMenu, QMessageBox,
                               QPushButton, QScrollArea, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget)

from .. import automation as auto
from .. import hotkeys, modes
from ..engine import Engine
from . import theme
from .basic import HomePage
from .pages.automation import AutomationPage
from .pages.devices import DevicesPage
from .pages.effects import EffectsPage
from .pages.settings import SettingsPage
from .preview import CaptureOverlay, app_icon
from .shortcuts import ShortcutDialog
from .widgets import Segmented, ToggleSwitch, glyph, guard_wheel, label

NAV = [("Home", theme.I_HOME), ("Effects", theme.I_EFFECTS), ("Devices", theme.I_DEVICES),
       ("Automation", theme.I_AUTO), ("Settings", theme.I_SETTINGS)]

IN_FRONT, IN_BACKGROUND = 40, 100         # milliseconds between two looks at the lights; slower while you use another window


class MainWindow(QMainWindow):
    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self.accent = engine.cfg.get("accent", "#7c5cff")
        self.hotkeys_failed: list[str] = []          # actions whose keys another app uses
        self._tray_hint_shown = False
        QApplication.instance().setStyleSheet(theme.stylesheet(self.accent))
        QApplication.instance().setFont(theme.ui_font(10))
        self.setWindowTitle("Ulukun")
        app_ico = QApplication.instance().windowIcon()      # assets/ulukun.ico, set in __main__
        self.setWindowIcon(app_ico if not app_ico.isNull() else app_icon())
        self.resize(1200, 880)
        self.setMinimumSize(900, 640)
        self.overlay = CaptureOverlay(engine)
        self.automation = auto.Automation(engine, self.refresh_all, self.rescan)

        root = QWidget()
        root.setObjectName("root")
        rv = QVBoxLayout(root)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)

        # header
        hdr = QFrame()
        hdr.setObjectName("sidebar")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(18, 10, 18, 10)
        logo = label("Ulukun", "h2")
        self.logo_icon = glyph(theme.I_LAMP, 16, self.accent)
        hl.addWidget(self.logo_icon)
        hl.addWidget(logo)
        hl.addSpacing(12)
        self.mode_chip = label("", "chip")
        hl.addWidget(self.mode_chip)
        hl.addStretch(1)
        self.view = Segmented(["Basic", "Advanced"], "Advanced" if engine.cfg["ui_view"] == "advanced" else "Basic")
        self.view.setToolTip("Basic: just the mode buttons. Advanced: every effect, device and setting.")
        self.view.changed.connect(self.set_view)
        hl.addWidget(self.view)
        rv.addWidget(hdr)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(190)
        sl = QVBoxLayout(self.sidebar)
        sl.setContentsMargins(10, 14, 10, 14)
        sl.setSpacing(4)
        self.nav_group = QButtonGroup(self)
        self.nav_buttons = []
        for i, (name, icon) in enumerate(NAV):
            b = QPushButton(f"  {name}")
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setIcon(self._glyph_icon(icon))
            b.clicked.connect(lambda _=False, i=i: self.go(i))
            self.nav_group.addButton(b)
            sl.addWidget(b)
            self.nav_buttons.append(b)
        sl.addStretch(1)
        self.side_power = ToggleSwitch(engine.cfg["power"], self.accent)
        self.side_power.toggled.connect(self.set_power)
        ph = QHBoxLayout()
        ph.addWidget(label("Lights", "muted"))
        ph.addStretch(1)
        ph.addWidget(self.side_power)
        sl.addLayout(ph)
        body.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.home = HomePage(self)
        home_scroll = QScrollArea()          # the home screen scrolls on small windows
        home_scroll.setWidgetResizable(True)
        home_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        home_scroll.setWidget(self.home)
        self.home_scroll = home_scroll
        self.effects = EffectsPage(self)
        self.devices = DevicesPage(self)
        self.auto_page = AutomationPage(self)
        self.settings = SettingsPage(self)
        for w in (home_scroll, self.effects, self.devices, self.auto_page, self.settings):
            self.stack.addWidget(w)
        body.addWidget(self.stack, 1)
        rv.addLayout(body, 1)
        self.setCentralWidget(root)
        guard_wheel(root)

        self.build_tray()
        self.set_view("Advanced" if engine.cfg["ui_view"] == "advanced" else "Basic")
        hwnd = int(self.winId())
        theme.dark_title_bar(hwnd)
        auto.register_system_events(hwnd)
        self.update_hotkeys()
        self.refresh_all()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(IN_BACKGROUND)

    # --------------------------------------------------------------------------------- helpers --
    def _glyph_icon(self, ch: str):
        from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
        pm = QPixmap(40, 40)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.icon_font(18))
        p.drawText(pm.rect(), Qt.AlignCenter, ch)
        p.end()
        return QIcon(pm)

    def go(self, i: int) -> None:
        self.stack.setCurrentIndex(i)
        self.nav_buttons[i].setChecked(True)
        # the page may have missed changes made on another page
        (self.home.refresh, self.effects.refresh, self.devices.tick, self.auto_page.tick,
         self.settings.refresh)[i]()

    def set_view(self, view: str) -> None:
        adv = view == "Advanced"
        self.engine.cfg["ui_view"] = "advanced" if adv else "basic"
        self.engine.save()
        self.sidebar.setVisible(adv)
        self.view.select(view)
        if not adv:
            self.go(0)
        elif not any(b.isChecked() for b in self.nav_buttons):
            self.go(0)

    def set_accent(self, col: str) -> None:
        self.accent = col
        QApplication.instance().setStyleSheet(theme.stylesheet(col))
        for sw in self.findChildren(ToggleSwitch):
            sw.accent = col
            sw.update()
        self.home.dots.accent = col
        self.home.dots.update()
        self.logo_icon.setStyleSheet(f"color:{col}")

    # --------------------------------------------------------------------------------- actions --
    def _not_all(self, keys) -> bool:
        return keys is not None and set(keys) != set(self.engine.keys())

    def _unlink_if_partial(self, keys) -> None:
        """Choosing something for only some devices means they're no longer linked."""
        if self._not_all(keys) and self.engine.cfg.get("linked", True):
            self.engine.cfg["linked"] = False

    def apply_mode(self, mid: str, keys: list[str] | None = None) -> None:
        self._unlink_if_partial(keys)
        modes.apply_mode(self.engine, mid, keys, fresh=True)      # picked by the user: start fresh
        self.refresh_all()

    def apply_effect(self, name: str, keys: list[str] | None = None) -> None:
        """Hand-picked effect (Quick effects / Advanced). It starts the way it was last used."""
        keys = keys or self.engine.keys()
        cfg = self.engine.cfg
        self._unlink_if_partial(keys)
        with self.engine._lock:
            for k in keys:
                self.engine.assign(k, name, cfg["effect_values"].get(name, {}),
                                   cfg["effect_brightness"].get(name, 1.0), None, fresh=True)
            self.engine.cfg["power"] = True
        self.engine.save()
        self.refresh_all()

    def set_linked(self, linked: bool) -> None:
        """Linking makes every device match the one that's selected (or the first one)."""
        cfg = self.engine.cfg
        cfg["linked"] = bool(linked)
        if linked and self.engine.devices:
            src = self.home.sel if self.home.sel in self.engine.keys() else self.engine.keys()[0]
            mid = self.engine.mode_for(src)
            if mid in modes.DEFAULT_MODES:
                modes.apply_mode(self.engine, mid, power_on=False)
            else:
                a = self.engine.assignment(src)
                for k in self.engine.keys():
                    self.engine.assign(k, a["effect"], a["values"], a["brightness"], None)
        self.engine.save()
        self.refresh_all()

    def set_power(self, on: bool) -> None:
        self.engine.cfg["power"] = bool(on)
        self.engine.save()
        self.refresh_all()

    def set_brightness(self, v: float) -> None:
        """Overall dimmer for everything."""
        self.engine.cfg["brightness"] = float(v)
        self.engine.save()

    def set_param(self, keys: list[str], name: str, pkey: str, value) -> None:
        """A setting changed in Advanced → Effects. Devices in a Quick Mode keep it in that mode."""
        done = set()
        for k in keys:
            if self.engine.effect_name_for(k) != name:
                continue
            mid = self.engine.mode_for(k)
            if mid in modes.DEFAULT_MODES and pkey not in modes.KEEP_KEYS:
                part = modes.part_name(modes.get_mode(self.engine.cfg, mid), self.engine.device(k).info.kind)
                if (mid, part) not in done:
                    modes.adjust(self.engine, mid, f"{part}.values.{pkey}", value)
                    done.add((mid, part))
            else:
                if pkey not in modes.KEEP_KEYS:
                    self._unlink_if_partial(keys)        # this device now has its own setting
                self.engine.set_device_param(k, pkey, value)
        self.engine.save()
        if pkey == "screen" and self.overlay.isVisible():
            self.overlay.start()                          # move the boxes to the other monitor

    def set_ai_control(self, on: bool) -> None:
        self.engine.cfg["ai_control"] = bool(on)
        self.engine.save()
        self.settings.refresh_values()

    def ask_ai_control(self, answered) -> None:
        """Someone ran `ulukun setup`: only the user can allow it, here in the window."""
        self.show_normal()
        box = QMessageBox(QMessageBox.Question, "Ulukun", "Let AI apps and the ulukun command control your lights?",
                          QMessageBox.Yes | QMessageBox.No, self)
        box.setInformativeText("They can change the lights, modes, shortcuts and settings of Ulukun on this PC. They "
                               "can't see your screen.\n\nYou can switch this off again in Advanced → Settings.")
        box.setDefaultButton(QMessageBox.No)
        box.setAttribute(Qt.WA_DeleteOnClose)
        box.finished.connect(lambda r: answered(r == QMessageBox.Yes))
        box.open()

    def save_into_mode(self, mid: str, keys: list[str] | None = None) -> None:
        modes.snapshot_into(self.engine, mid, keys)
        self.refresh_all()
        self.tray.showMessage("Ulukun", f"Saved into {modes.DEFAULT_MODES[mid]['name']} mode.",
                              QSystemTrayIcon.Information, 2000)

    def toggle_overlay(self, on: bool) -> None:
        self.overlay.start() if on else self.overlay.stop()
        self.effects.sync_overlay()

    def open_strip_setup(self, key: str) -> None:
        self.set_view("Advanced")
        self.go(2)
        for c in self.devices.cards:
            if c.dev.info.key == key:
                c.layout_btn.setChecked(True)

    def add_light(self, found=None) -> None:
        """The guide that finds, connects and places a light. found: go straight to this one."""
        from .add_light import AddLight
        self.add_window = AddLight(self, found)
        self.add_window.finished.connect(self.add_window.deleteLater)
        self.add_window.open()

    def lights_changed(self) -> None:
        """A light was added, removed, renamed or moved."""
        self.devices.rebuild()
        self.home.rebuild_chips()
        self.refresh_all()

    def rescan(self, forget: bool = False) -> None:
        """forget=True (the user pressed Rescan): also ask USB devices again that weren't a strip before."""
        if forget:
            self.engine.cfg["serial_ports"]["other"] = []
        self.engine.scan()
        self.lights_changed()

    def refresh_all(self) -> None:
        on = self.engine.cfg["power"]
        for sw in (self.side_power,):
            sw.blockSignals(True)
            sw.setChecked(on)
            sw.blockSignals(False)
            sw.update()
        self.home.refresh()
        if self.overlay.isVisible() and not (on and any(self.engine.effect_name_for(k) == modes.SCREEN_SYNC
                                                        for k in self.engine.keys())):
            self.toggle_overlay(False)        # nothing copies the screen any more
        if self.stack.currentWidget() is self.effects:
            self.effects.refresh()
        if self.stack.currentWidget() is self.devices:
            self.devices.tick()
        self.mode_chip.setText(f"{modes.label_for(self.engine)}{'' if on else ' · off'}")
        if hasattr(self, "tray"):
            self.tray.setIcon(app_icon(on))
            self.tray_power.blockSignals(True)
            self.tray_power.setChecked(on)
            self.tray_power.blockSignals(False)
            mid = modes.common_mode(self.engine)
            for m, a in self.tray_modes.items():
                a.setChecked(m == mid)

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.ActivationChange and hasattr(self, "timer"):
            self.timer.setInterval(IN_FRONT if self.isActiveWindow() else IN_BACKGROUND)

    def tick(self) -> None:
        for action in self.engine.presses():         # a Hue switch on the wall
            self._hotkey(action)
        page = self.stack.currentWidget()
        if page is self.home_scroll:
            page = self.home
        if self.isVisible() and not self.isMinimized() and hasattr(page, "tick"):
            page.tick()

    # ------------------------------------------------------------------------------------ tray --
    def build_tray(self) -> None:
        self.tray = QSystemTrayIcon(app_icon(), self)
        m = QMenu()
        a = QAction("Open Ulukun", self)
        a.triggered.connect(self.show_normal)
        m.addAction(a)
        self.tray_power = QAction("Lights on", self, checkable=True)
        self.tray_power.setChecked(self.engine.cfg["power"])
        self.tray_power.toggled.connect(self.set_power)
        m.addAction(self.tray_power)
        m.addSeparator()
        self.tray_modes = {}
        for mid in modes.ORDER:
            act = QAction(modes.DEFAULT_MODES[mid]["name"], self, checkable=True)
            act.triggered.connect(lambda _=False, mid=mid: self.apply_mode(mid))
            m.addAction(act)
            self.tray_modes[mid] = act
        m.addSeparator()
        q = QAction("Quit Ulukun", self)
        q.triggered.connect(self.quit)
        m.addAction(q)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: self.show_normal() if r == QSystemTrayIcon.Trigger else None)
        self.tray.setToolTip("Ulukun")
        self.tray.show()

    def show_normal(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, ev) -> None:
        behavior = self.engine.cfg.get("close_behavior", "tray")
        if behavior == "quit":
            ev.accept()
            self.quit()
            return
        ev.ignore()
        if behavior == "tray":
            self.toggle_overlay(False)        # its off button is in this window
            self.hide()
            if not self.engine.cfg.get("tray_hint_shown"):       # explain it once, not every time
                self.engine.cfg["tray_hint_shown"] = True
                self.engine.save()
                self.tray.showMessage("Ulukun", "Still running next to the clock. Right-click the icon to quit.",
                                      QSystemTrayIcon.Information, 2500)
        else:
            self.showMinimized()

    def quit(self) -> None:
        self.overlay.stop()
        self.timer.stop()
        hotkeys.unregister(int(self.winId()))
        self.engine.stop()
        self.tray.hide()
        QApplication.quit()

    # --------------------------------------------------------------------- hotkeys + system --
    def update_hotkeys(self) -> None:
        """Switch the shortcuts on as set now, and show them everywhere."""
        hwnd = int(self.winId())
        hotkeys.unregister(hwnd)
        self.hotkeys_failed = []
        if self.engine.cfg.get("hotkeys_enabled", True):
            self.hotkeys_failed = hotkeys.register(hwnd, hotkeys.bindings(self.engine.cfg))
        for mid, act in self.tray_modes.items():
            keys = self.shortcut_text(f"mode:{mid}")
            act.setText(modes.DEFAULT_MODES[mid]["name"] + (f"\t{keys}" if keys else ""))
        self.home.refresh_shortcuts()
        self.effects.refresh_shortcut()
        self.settings.refresh_shortcuts()

    def shortcut_text(self, action: str) -> str:
        """The keys that start this action, or "" if none work right now."""
        if not self.engine.cfg.get("hotkeys_enabled", True) or action in self.hotkeys_failed:
            return ""
        return hotkeys.text(hotkeys.bindings(self.engine.cfg).get(action))

    def shortcut_button(self, btn: QPushButton, action: str | None) -> None:
        """Make this button show (and change) the shortcut of `action`; hidden if it can't have one."""
        btn.setVisible(action in hotkeys.ACTIONS)
        keys = self.shortcut_text(action) if action else ""
        btn.setText(f"Shortcut: {keys}" if keys else "Add a shortcut…")
        btn.setToolTip("Change or remove this keyboard shortcut." if keys else
                       "Choose keys that switch all your lights to this, anywhere in Windows.")

    def shortcut_is_free(self, keys: hotkeys.Keys) -> bool:
        return hotkeys.is_free(int(self.winId()), keys)

    def edit_shortcut(self, action: str | None = None) -> None:
        """Ask for new keys. Meanwhile the shortcuts are off, so pressing one records it."""
        hotkeys.unregister(int(self.winId()))
        dlg = ShortcutDialog(self, action)
        try:
            saved = dlg.exec() == ShortcutDialog.Accepted
        finally:
            dlg.deleteLater()
            self.update_hotkeys()
        if saved:
            self.set_shortcut(dlg.action, dlg.keys)

    def set_shortcut(self, action: str, keys: hotkeys.Keys | None) -> None:
        hotkeys.set_binding(self.engine.cfg, action, keys)
        if keys:
            self.engine.cfg["hotkeys_enabled"] = True
        self.engine.save()
        self.update_hotkeys()

    def _hotkey(self, action: str | None) -> None:
        if not action:
            return
        if action.startswith("mode:"):
            self.apply_mode(action[5:])          # shortcuts switch all devices
        elif action.startswith("effect:"):
            self.apply_effect(action[7:])
        elif action == "next":
            mid = modes.common_mode(self.engine)
            self.apply_mode(modes.ORDER[(modes.ORDER.index(mid) + 1) % len(modes.ORDER)] if mid in modes.ORDER else modes.ORDER[0])
        elif action == "toggle":
            self.set_power(not self.engine.cfg["power"])
        elif action in ("brighter", "dimmer"):
            b = self.engine.cfg["brightness"] + (0.1 if action == "brighter" else -0.1)
            self.set_brightness(min(1.0, max(0.05, round(b, 2))))
            self.refresh_all()

    def nativeEvent(self, event_type, message):
        try:
            if bytes(event_type) == b"windows_generic_MSG":
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == hotkeys.WM_HOTKEY:
                    self._hotkey(hotkeys.action_for(self.engine.cfg, hotkeys.keys_from_message(int(msg.lParam))))
                    return True, 0
                if msg.message == auto.WM_WTSSESSION_CHANGE:
                    if msg.wParam in (auto.WTS_SESSION_LOCK, auto.WTS_SESSION_UNLOCK):
                        self.automation.on_lock(msg.wParam == auto.WTS_SESSION_LOCK)
                elif msg.message == auto.WM_POWERBROADCAST:
                    if msg.wParam == auto.PBT_APMSUSPEND:
                        self.automation.on_suspend()
                    elif msg.wParam == auto.PBT_APMRESUMEAUTOMATIC:
                        self.automation.on_resume()
                    elif msg.wParam == auto.PBT_POWERSETTINGCHANGE and msg.lParam:
                        s = auto.POWERBROADCAST_SETTING.from_address(int(msg.lParam))
                        if bytes(s.PowerSetting) == bytes(auto.GUID_CONSOLE_DISPLAY_STATE):
                            self.automation.on_display(s.Data != 0)
        except Exception:
            logging.getLogger("ulukun").exception("Windows event failed")
        return super().nativeEvent(event_type, message)

