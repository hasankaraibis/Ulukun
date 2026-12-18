"""Automated checks for the window: what it shows must always match what the lights do.

Run:  python tests/test_ui.py

Uses fake devices and a temporary settings file; nothing here touches the real lights or settings.
"""
from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QDoubleSpinBox, QMessageBox,  # noqa: E402
                               QPushButton, QSlider, QSpinBox)

APP = QApplication.instance() or QApplication(sys.argv)

from test_effects import _fake_engine  # noqa: E402

from ulukun import config, hotkeys, modes  # noqa: E402
from ulukun.effects import EFFECTS  # noqa: E402
from ulukun.engine import SCREEN_SYNC, TUNING_PARAMS  # noqa: E402
from ulukun.ui import MainWindow  # noqa: E402
from ulukun.ui.basic import BRIGHT, QUICK  # noqa: E402
from ulukun.ui.shortcuts import ShortcutDialog  # noqa: E402
from ulukun.ui.widgets import ParamForm, ToggleSwitch  # noqa: E402

HOME, EFFECTS_PAGE, DEVICES_PAGE, AUTO_PAGE, SETTINGS_PAGE = range(5)


def window(view="Advanced"):
    eng = _fake_engine()
    eng._sync_sources = lambda active: None
    w = MainWindow(eng)
    w.timer.stop()
    w.automation._t.stop()
    w.set_view(view)
    w.show()
    APP.processEvents()
    return w, eng


def done(w):
    w.overlay.stop()
    w.tray.hide()
    w.hide()
    w.deleteLater()
    APP.sendPostedEvents(None, QEvent.DeferredDelete)           # really gone, so later tests don't get slower
    APP.processEvents()


def shown(form, params, key):
    """The number the form displays for the numeric setting `key`."""
    numeric = [p for p in params if p.kind in ("int", "float")]
    return form.findChildren(QAbstractSpinBox)[[p.key for p in numeric].index(key)].value()


def check(problems):
    assert not problems, "\n".join(problems)


# --- what is displayed follows what is set -----------------------------------------------------------
def test_home_shows_changes_made_elsewhere():
    w, eng = window()
    bad = []
    w.apply_mode("cinema")
    w.go(HOME)
    w.go(EFFECTS_PAGE)
    w.set_param(eng.keys(), SCREEN_SYNC, "smoothing_ms", 400)           # changed in Advanced -> Effects
    w.go(HOME)
    v = shown(w.home.form, modes.ADJUST["cinema"], "strip.values.smoothing_ms")
    if v != 400:
        bad.append(f"Home shows Smoothness {v} after it was set to 400 in Effects")
    modes.adjust(eng, "cinema", "strip.values.smoothing_ms", 50)     # changed on Home
    w.go(EFFECTS_PAGE)
    v = shown(w.effects.form, eng.device_effect("strip").params, "smoothing_ms")
    if v != 50:
        bad.append(f"Effects shows Smoothing {v} after it was set to 50 on Home")
    modes.reset_mode(eng, "cinema")
    w.refresh_all()
    v = shown(w.effects.form, eng.device_effect("strip").params, "smoothing_ms")
    if v != 150:
        bad.append(f"Effects shows Smoothing {v} after the mode was reset to 150")
    w.apply_effect("Rain")
    w.go(HOME)
    w.go(EFFECTS_PAGE)
    w.set_param(eng.keys(), "Rain", "drops", 33)
    w.go(HOME)
    v = shown(w.home.form, [BRIGHT] + eng.device_effect("strip").params, "drops")
    if v != 33:
        bad.append(f"Home shows Drops {v} after it was set to 33 in Effects")
    done(w)
    check(bad)


def test_refreshing_never_changes_a_setting():
    """Updating the sliders to show new values must not itself send values."""
    bad = []
    for E in EFFECTS:
        got = []
        f = ParamForm()
        f.build(E.params, {p.key: p.default for p in E.params}, lambda k, v: got.append((k, v)))
        if not hasattr(f, "set_values"):
            bad.append("ParamForm can't update its controls in place")
            break
        new = {}
        for p in E.params:
            new[p.key] = {"int": p.max, "float": p.max, "bool": not p.default, "color": "#123456"}.get(
                p.kind, p.choices[-1] if p.choices else None)
        f.set_values(new)
        if got:
            bad.append(f"{E.name}: refreshing the form sent {got}")
        for p, sp in zip([p for p in E.params if p.kind in ("int", "float")], f.findChildren(QAbstractSpinBox)):
            if abs(sp.value() - new[p.key]) > 1e-6:
                bad.append(f"{E.name}: '{p.label}' shows {sp.value()} instead of {new[p.key]}")
    check(bad)


def test_tiles_tray_and_lists_follow_the_lights():
    w, eng = window()
    bad = []

    def look(what, mid=None, name=None):
        w.devices.tick()
        on = {m for m, t in w.home.tiles.items() if t.isChecked()}
        tr = {m for m, a in w.tray_modes.items() if a.isChecked()}
        ef = {n for n, t in w.home.effect_tiles.items() if t.isChecked()}
        if on != ({mid} if mid else set()):
            bad.append(f"{what}: mode tiles lit: {on or 'none'}")
        if tr != ({mid} if mid else set()):
            bad.append(f"{what}: tray ticks: {tr or 'none'}")
        if ef != ({name} if name else set()):
            bad.append(f"{what}: effect tiles lit: {ef or 'none'}")
        want = f"mode:{mid}" if mid else f"effect:{name}"
        for c in w.devices.cards:
            if c.effect.currentData() != want:
                bad.append(f"{what}: Devices page says {c.effect.currentData()}")

    for mid in modes.ORDER:
        w.home.tiles[mid].click()
        look(f"{mid} clicked", mid)
        w.home.tiles[mid].click()                          # clicking the active one again
        look(f"{mid} clicked twice", mid)
        w.tray_modes[mid].trigger()
        look(f"{mid} from tray", mid)
        w.tray_modes[mid].trigger()
        look(f"{mid} from tray twice", mid)
    for name, *_ in QUICK:
        w.home.effect_tiles[name].click()
        look(f"{name} clicked", name=name)
        w.home.effect_tiles[name].click()
        look(f"{name} clicked twice", name=name)
    w.tray_power.trigger()
    if w.home.power.isChecked() or w.side_power.isChecked() or eng.cfg["power"]:
        bad.append("lights switched off in the tray, but a switch in the window still says on")
    done(w)
    check(bad)


# --- a setting only does what it says ----------------------------------------------------------------
def test_adjusting_doesnt_switch_the_lights_on():
    w, eng = window()
    bad = []
    w.apply_mode("rest")
    for what, act in {
        "moving a slider on Home": lambda: w.home.form.findChildren(QAbstractSpinBox)[0].setValue(0.6),
        "changing a setting in Effects": lambda: w.set_param(eng.keys(), "Solid Color", "color1", "#00ff00"),
        "Reset this mode": lambda: w.home._reset(),
        "Linked": lambda: w.set_linked(True),
    }.items():
        w.set_power(False)
        act()
        if eng.cfg["power"]:
            bad.append(f"{what} switched the lights on (the switch still showed "
                       f"{'on' if w.home.power.isChecked() else 'off'})")
    done(w)
    check(bad)


def test_one_device_change_is_shown_as_separate():
    w, eng = window()
    w.apply_effect("Rain")
    w.set_param(["kb1"], "Rain", "drops", 2)               # Effects page, 'Apply to: kb1'
    same = len({eng.device_effect(k).v["drops"] for k in eng.keys()}) == 1
    linked = eng.cfg["linked"]
    done(w)
    assert same or not linked, "Home still says 'Linked' although kb1 now has its own Drops setting"


def test_screen_settings_are_really_shared():
    w, eng = window()
    bad = []
    w.apply_mode("cinema", ["strip"])
    w.apply_mode("gaming", ["kb1", "kb2"])
    w.set_param(["kb1"], SCREEN_SYNC, "bar_threshold", 30)
    for k in eng.keys():
        if eng.device_effect(k).v["bar_threshold"] != 30:
            bad.append(f"'Black bar threshold' changed on kb1 didn't reach {k}")
    w.apply_mode("cinema")
    if eng.device_effect("strip").v["bar_threshold"] != 30:
        bad.append("picking Cinema again forgot the black bar threshold")
    done(w)
    check(bad)


def test_saving_into_a_mode_updates_every_device_in_it():
    w, eng = window()
    w.apply_mode("rest")
    w.apply_effect("Solid Color", ["strip"])
    eng.set_device_param("strip", "color1", "#00ff00")
    w.save_into_mode("rest", ["strip"])
    got = {k: eng.device_effect(k).v["color1"] for k in eng.keys()}
    done(w)
    assert set(got.values()) == {"#00ff00"}, f"Rest was saved as green, but devices in Rest show {got}"


# --- nothing stays on after you leave it -----------------------------------------------------------------
def test_white_test_never_gets_stuck():
    w, eng = window()
    bad = []

    def start():
        w.show()
        w.go(DEVICES_PAGE)
        c = w.devices.cards[0]
        c.tune_btn.setChecked(True)
        next(b for b in c.findChildren(QPushButton) if b.text().startswith("Show white")).setChecked(True)
        APP.processEvents()
        if eng.test_white != {"strip"}:
            bad.append("the white test didn't start")

    for what, act in {
        "closing 'Tune colors'": lambda: w.devices.cards[0].tune_btn.setChecked(False),
        "going to another page": lambda: w.go(HOME),
        "switching to Basic": lambda: w.set_view("Basic"),
        "closing the window": lambda: w.close(),
        "Rescan devices": lambda: w.rescan(),
    }.items():
        w.set_view("Advanced")
        start()
        eng.scan = lambda: None
        act()
        APP.processEvents()
        if eng.test_white:
            bad.append(f"after {what} the device stays plain white and ignores every mode")
        eng.test_white.clear()
        w.devices.rebuild()
    done(w)
    check(bad)


def test_capture_boxes_never_get_stuck():
    w, eng = window()
    bad = []
    for what, act in {
        "picking Rain": lambda: w.apply_effect("Rain"),
        "switching the lights off": lambda: w.set_power(False),
        "closing the window": lambda: w.close(),
    }.items():
        w.show()
        w.apply_mode("cinema")
        w.go(EFFECTS_PAGE)
        w.effects.overlay_btn.setChecked(True)
        if not w.overlay.isVisible():
            bad.append("the boxes didn't show")
        act()
        if w.overlay.isVisible():
            bad.append(f"after {what} the boxes stay on the screen")
        if w.effects.overlay_btn.isChecked() != w.overlay.isVisible():
            bad.append(f"after {what} the button doesn't match the boxes")
        w.overlay.stop()
        w.effects.overlay_btn.blockSignals(True)
        w.effects.overlay_btn.setChecked(False)
        w.effects.overlay_btn.blockSignals(False)
    done(w)
    check(bad)


# --- controls ----------------------------------------------------------------------------------------------
def all_params():
    for E in EFFECTS:
        yield from ((E.name, p) for p in E.params)
    for mid, ps in modes.ADJUST.items():
        yield from ((f"{mid} mode", p) for p in ps)
    yield from (("Tune colors", p) for p in TUNING_PARAMS)
    yield "Home", BRIGHT


def test_sliders_reach_both_ends_and_come_back():
    bad = []
    for where, p in all_params():
        if p.kind not in ("int", "float"):
            continue
        got = []
        f = ParamForm()
        f.build([p], {p.key: p.default}, lambda k, v: got.append(v))
        s, sp = f.findChild(QSlider), f.findChild(QSpinBox if p.kind == "int" else QDoubleSpinBox)
        for pos, want in ((s.maximum(), p.max), (s.minimum(), p.min), (s.maximum(), p.max)):
            s.setValue(pos)
            if abs(sp.value() - want) > 1e-6 or (got and abs(got[-1] - want) > 1e-6):
                bad.append(f"{where}: '{p.label}' slider at its end gives {sp.value()}, expected {want}")
    check(bad)


def wheel(widget, delta=-120):
    pos = QPointF(widget.width() / 2, widget.height() / 2)
    QApplication.sendEvent(widget, QWheelEvent(pos, QPointF(widget.mapToGlobal(pos.toPoint())), QPoint(0, 0),
                                               QPoint(0, delta), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False))


def test_scrolling_the_page_doesnt_change_settings():
    w, eng = window()
    bad = []
    w.apply_mode("cinema")
    for i, page in enumerate((w.home, w.effects, w.devices, w.auto_page, w.settings)):
        w.go(i)
        APP.processEvents()
        for c in page.findChildren(QSlider) + page.findChildren(QAbstractSpinBox) + page.findChildren(QComboBox):
            c.clearFocus()
            get = c.currentIndex if isinstance(c, QComboBox) else (c.value if hasattr(c, "value") else c.time)
            before = get()
            wheel(c)
            wheel(c, 120) if get() == before else None
            if get() != before:
                bad.append(f"page {i}: scrolling over a {type(c).__name__} changed it from {before} to {get()}")
                break
    done(w)
    check(bad)


def test_accent_color_applies_everywhere_at_once():
    w, eng = window()
    bad = []
    w.apply_mode("cinema")
    w.go(SETTINGS_PAGE)
    btn = {b.toolTip(): b for b in w.settings.findChildren(QPushButton) if b.toolTip() in
           ("Violet", "Blue", "Teal", "Orange", "Pink")}
    btn["Teal"].click()
    ringed = [n for n, b in btn.items() if "white" in b.styleSheet()]
    if ringed != ["Teal"]:
        bad.append(f"picked Teal, but the marked color is {ringed}")
    w.go(EFFECTS_PAGE)
    cols = {t.accent for t in w.findChildren(ToggleSwitch)}
    if cols != {"#14c8b4"}:
        bad.append(f"some switches keep another color: {cols}")
    if w.home.dots.accent != "#14c8b4":
        bad.append(f"the page dots keep {w.home.dots.accent}")
    done(w)
    check(bad)


def test_failed_autostart_switch_goes_back():
    import subprocess

    from ulukun import autostart
    w, eng = window()
    bad = []
    real, warn = autostart.set_enabled, QMessageBox.warning
    QMessageBox.warning = staticmethod(lambda *a, **k: None)
    try:
        for err in (OSError("denied"), subprocess.CalledProcessError(1, "powershell")):
            def fail(on, err=err):
                raise err
            autostart.set_enabled = fail
            sw = w.settings.autostart
            before = sw.isChecked()
            try:
                sw.click()
            except Exception as ex:                                   # noqa: BLE001
                bad.append(f"unhandled {type(ex).__name__}")
            if sw.isChecked() != before:
                bad.append(f"{type(err).__name__}: 'Start with Windows' shows {sw.isChecked()} though nothing changed")
            sw.blockSignals(True)
            sw.setChecked(before)
            sw.blockSignals(False)
    finally:
        autostart.set_enabled, QMessageBox.warning = real, warn
    done(w)
    check(bad)


# --- automation and waking up -----------------------------------------------------------------------------
def test_schedule_mode_can_change_while_it_is_active():
    w, eng = window()
    bad = []
    w.apply_mode("gaming")
    a = eng.cfg["automation"]
    a.update(schedule=True, schedule_start="00:00", schedule_end="23:59", schedule_mode="rest")
    w.automation.schedule_changed()
    if modes.common_mode(eng) != "rest":
        bad.append("the schedule didn't start")
    a["schedule_mode"] = "focus"                               # 'use mode' changed in the evening
    w.automation.schedule_changed()
    if modes.common_mode(eng) != "focus":
        bad.append(f"'use mode' changed to Focus, but the lights stay in {modes.common_mode(eng)}")
    a["schedule"] = False
    w.automation.schedule_changed()
    if modes.common_mode(eng) != "gaming":
        bad.append(f"after the schedule ended the lights stay in {modes.common_mode(eng)} instead of Gaming")
    done(w)
    check(bad)


def test_auto_cinema_ignores_quick_flicks():
    """Going in and out of fullscreen quickly used to start and stop screen capture every second. Now Cinema waits
    until the video has been fullscreen for a moment, and the previous setup until it has been gone for a moment."""
    from ulukun import automation
    w, eng = window()
    bad = []
    w.apply_mode("focus")
    eng.cfg["automation"].update(auto_cinema=True, video_apps=["msedge.exe"])
    au, clock, front = w.automation, [1000.0], [("msedge.exe", True)]
    real_front, real_clock = automation.front_window, automation.time.monotonic
    automation.front_window = lambda primary: front[0]
    automation.time.monotonic = lambda: clock[0]
    try:
        def tick(seconds=1.0):
            clock[0] += seconds
            au._tick()
        tick()
        if modes.common_mode(eng) == "cinema":
            bad.append("Cinema started the moment the video went fullscreen")
        front[0] = ("msedge.exe", False)                      # a flick out of fullscreen
        tick()
        front[0] = ("msedge.exe", True)
        tick(); tick(); tick()
        if modes.common_mode(eng) != "cinema":
            bad.append(f"after 2 s of fullscreen the lights are in {modes.common_mode(eng)}, not Cinema")
        front[0] = ("msedge.exe", False)                      # out for a second and back: Cinema stays
        tick()
        front[0] = ("msedge.exe", True)
        tick()
        if modes.common_mode(eng) != "cinema":
            bad.append("a one-second flick out of fullscreen ended Cinema")
        front[0] = ("explorer.exe", False)
        for _ in range(4):
            tick()
        if modes.common_mode(eng) != "focus":
            bad.append(f"after leaving fullscreen the lights stay in {modes.common_mode(eng)} instead of Focus")
    finally:
        automation.front_window, automation.time.monotonic = real_front, real_clock
    done(w)
    check(bad)


def test_freezes_are_written_to_the_log():
    import logging
    import threading
    import time
    from ulukun.watchdog import Watchdog
    lines = []

    class Grab(logging.Handler):
        def emit(self, record):
            lines.append(record.getMessage())
    h = Grab()
    logging.getLogger("ulukun.watchdog").addHandler(h)
    try:
        dog = Watchdog(limit=3.0)
        other = threading.Thread(target=time.sleep, args=(0.5,), name="engine")
        other.start()                                         # a thread whose place gets written down
        dog.beat("window")
        t = dog._beats["window"]
        dog.check(t + 1)
        dog.check(t + 3.5)                                    # stuck
        dog.check(t + 4.5)                                    # still stuck: written once only
        dog.beat("window")
        dog._beats["window"] = t + 7.0
        dog.check(t + 7.2)                                    # answers again
        dog.pause("window")                                   # resting on purpose: no alarm
        dog.check(t + 100)
    finally:
        logging.getLogger("ulukun.watchdog").removeHandler(h)
    bad = []
    freezes = [x for x in lines if x.startswith("FREEZE")]
    if len(freezes) != 1 or "window" not in freezes[0] or "thread engine" not in freezes[0]:
        bad.append(f"expected one FREEZE line naming the window, with the threads: {lines}")
    if not any("answers again after being stuck for 7.0 s" in x for x in lines):
        bad.append(f"the recovery wasn't written: {lines}")
    check(bad)


def test_window_follows_devices_after_waking_up():
    w, eng = window()
    bad = []
    old = list(eng.devices)
    fresh = _fake_engine().devices
    results = [fresh[:2], fresh]                               # first scan: kb2 isn't ready yet

    def scan():
        eng.devices = results.pop(0) if len(results) > 1 else results[0]
        eng.geo = {d.info.key: eng._make_geo(d) for d in eng.devices}
    eng.scan = scan
    w.automation.RETRY_MS = 100
    w.automation._expected, w.automation._tries = {d.info.key for d in old}, 5
    w.automation._rescan_after_resume()
    if any(c.dev in old for c in w.devices.cards):
        bad.append("the Devices page still watches the old connections, so its status is wrong")
    from PySide6.QtTest import QTest
    for _ in range(200):                                       # up to 10 s; a busy PC may need a moment
        if len(eng.keys()) == 3:
            break
        QTest.qWait(50)
    if set(eng.keys()) != {"strip", "kb1", "kb2"}:
        bad.append("a device that was slow to wake up is never looked for again")
    elif set(w.home.chips) != {"strip", "kb1", "kb2"} or len(w.devices.cards) != 3:
        bad.append("the window doesn't show the device that came back")
    done(w)
    check(bad)


# --- setting up on someone else's PC ------------------------------------------------------------------------
def strip_window(layout=None):
    """A window with one LED strip that was (or wasn't) set up."""
    from ulukun.devices.serial_strip import SerialStrip
    eng = _fake_engine()
    eng._sync_sources = lambda active: None
    s = SerialStrip("COM0", "SK0127", "AB", layout)
    s._write = lambda c: None
    eng.devices = [s] + eng.devices[1:]
    eng.geo = {d.info.key: eng._make_geo(d) for d in eng.devices}
    eng.cfg["assign"] = {}
    if layout:
        eng.cfg["strip_layouts"]["AB"] = layout
    w = MainWindow(eng)
    w.timer.stop()
    w.automation._t.stop()
    w.show()
    return w, eng, s


def test_strip_setup():
    w, eng, s = strip_window()
    bad = []
    if not w.home.notice.isVisibleTo(w.home) or w.home.notice_btn.text() != "Set up LED strip":
        bad.append("Home doesn't say that the strip isn't set up")
    w.home.notice_btn.click()
    card = w.devices.cards[0]
    if w.stack.currentIndex() != DEVICES_PAGE or not card.layout_box.isVisibleTo(card):
        bad.append("the button doesn't open the strip setup")
    eng.render_once(0.0, 1 / 30)
    c = eng.last_colors[s.info.key]
    if tuple(c[0]) != (1, 1, 1) or tuple(c[5]) != (1, 0, 0) or tuple(c[25]) != (0, 1, 0) or tuple(c[60]) != (0, 0, 1):
        bad.append("the test picture has the wrong colors")
    spins = card.layout_form.findChildren(QSpinBox)
    for sp, n in zip(spins, (10, 20, 10, 20)):
        sp.setValue(n)
    boxes = card.layout_form.findChildren(QComboBox)
    boxes[0].setCurrentText("Top right")
    boxes[1].setCurrentText("Counterclockwise")
    for t in range(3):
        eng.render_once(t / 30, 1 / 30)
    if len(eng.last_colors[s.info.key]) != 60 or "60 lights" not in card.about.text() or s.last_error:
        bad.append(f"changing the layout didn't work: {len(eng.last_colors[s.info.key])} LEDs, {card.about.text()}")
    if [d.side for d in s.leds][::20] != ["top", "left", "bottom"][:3] and s.leds[0].side != "top":
        bad.append("corner and direction weren't used")
    for sp in spins:
        sp.setValue(0)                                     # nothing left: one LED stays, and the form says so
    eng.render_once(1.0, 1 / 30)
    if len(s.leds) != 1 or sum(sp.value() for sp in spins) != 1:
        bad.append(f"all sides at 0: {len(s.leds)} LEDs, the form says {[sp.value() for sp in spins]}")
    w.go(HOME)
    if eng.test_layout:
        bad.append("the test picture stays on after leaving the page")
    if w.home.notice.isVisibleTo(w.home):
        bad.append("Home still asks for the setup")
    done(w)
    check(bad)


def test_confirming_the_first_guess_is_enough():
    w, eng, s = strip_window()
    w.home.notice_btn.click()
    w.devices.cards[0]._layout_done()
    w.go(HOME)
    again = w.home.notice.isVisibleTo(w.home)
    stored = eng.cfg["strip_layouts"].get("AB")
    done(w)
    assert stored and not again and not eng.test_layout


def test_home_explains_missing_lights():
    w, eng = window("Basic")
    bad = []
    asked = []
    eng.scan = lambda: asked.append(dict(eng.cfg["serial_ports"]))
    eng.cfg["serial_ports"]["other"] = ["x"]
    eng.devices, eng.geo = [], {}
    w.rescan()
    if "No lights yet" not in w.home.notice_text.text() or w.home.notice_btn.text() != "Add a light":
        bad.append(f"no lights: Home says {w.home.notice_text.text()!r}")
    if "different things" in w.home.adjust_sub.text():
        bad.append("no lights: the Adjust panel talks about devices that aren't there")
    w.home.tick()
    opened = []
    w.add_light = lambda: opened.append(1)
    w.refresh_all()
    w.home.notice_btn.click()
    if not opened:
        bad.append("no lights: the button doesn't help to add one")
    w.rescan(forget=True)
    if not asked or asked[-1].get("other"):
        bad.append("Rescan doesn't look at all USB devices again")
    for mid in modes.ORDER:                                # nothing may crash without lights
        w.home.tiles[mid].click()
    w.set_linked(False)
    w.set_linked(True)
    for i in range(5):
        w.set_view("Advanced")
        w.go(i)
        w.tick()
    eng.problems = ["Another app is using COM3."]
    w.refresh_all()
    if "COM3" not in w.home.notice_text.text():
        bad.append("Home doesn't show why the strip can't be used")
    done(w)
    check(bad)


# --- keyboard shortcuts ------------------------------------------------------------------------------
CA, CAS = hotkeys.CTRL_ALT, hotkeys.CTRL_ALT | hotkeys.MOD_SHIFT
R = (CA, ord("R"))


class FakeWindows:
    """Pretends to be Windows: remembers which shortcuts are registered. Nothing global is touched."""

    def __init__(self, taken=()):
        self.taken, self.on = set(taken), {}

    def __enter__(self):
        self.real = hotkeys._register, hotkeys.unregister, hotkeys.typed_character

        def reg(hwnd, hid, keys):
            if keys in self.taken or keys in self.on.values():
                return False
            if hid != hotkeys.TEST_ID:
                self.on[hid] = keys
            return True
        hotkeys._register = reg
        hotkeys.unregister = lambda hwnd: self.on.clear()
        hotkeys.typed_character = lambda keys: "#" if keys == (CA, ord("3")) else ""
        return self

    def __exit__(self, *a):
        hotkeys._register, hotkeys.unregister, hotkeys.typed_character = self.real

    def press(self, w, keys):
        """Like pressing the keys anywhere in Windows."""
        if keys in self.on.values():
            w._hotkey(hotkeys.action_for(w.engine.cfg, hotkeys.keys_from_message(keys[0] | keys[1] << 16)))


def with_dialog(w, action, use):
    """Open the shortcut dialog, let use(dialog) operate it, and go on as if it had been shown."""
    real, seen = ShortcutDialog.exec, []

    def run(dlg):
        seen.append(dlg.action)
        use(dlg)
        return dlg.result()
    ShortcutDialog.exec = run
    try:
        w.edit_shortcut(action) if isinstance(action, (str, type(None))) else action.click()
    finally:
        ShortcutDialog.exec = real
    return seen[0] if seen else None


def test_rain_gets_its_own_shortcut():
    """Pick Rain, press 'Add a shortcut', press Ctrl+Alt+R, save: from then on the keys start Rain."""
    with FakeWindows() as win:
        w, eng = window("Basic")
        bad = []
        w.apply_effect("Rain")
        spins = w.home.form.findChildren(QAbstractSpinBox)
        spins[0].setValue(0.4)                               # brightness
        w.set_param(eng.keys(), "Rain", "drops", 21)
        btn = w.home.key_btn
        if not btn.isVisibleTo(w.home) or "Add" not in btn.text():
            bad.append(f"the Adjust panel has no way to add a shortcut: {btn.text()!r}")

        def record(dlg):
            if win.on:
                bad.append("old shortcuts still fire while new keys are recorded")
            if dlg.save_btn.isEnabled():
                bad.append("Save works before any keys were pressed")
            dlg.press(*R)
            dlg.save_btn.click()
        act = with_dialog(w, btn, record)
        if act != "effect:Rain":
            bad.append(f"the dialog is for {act}")
        if "Ctrl+Alt+R" not in btn.text() or w.home.effect_tiles["Rain"].shortcut != "Ctrl+Alt+R":
            bad.append(f"the new shortcut isn't shown: {btn.text()!r}, {w.home.effect_tiles['Rain'].shortcut!r}")
        w.apply_mode("cinema")
        w.set_power(False)
        win.press(w, R)
        if {eng.effect_name_for(k) for k in eng.keys()} != {"Rain"} or not eng.cfg["power"]:
            bad.append("Ctrl+Alt+R doesn't start Rain")
        if any(eng.device_effect(k).v["drops"] != 21 or eng.assignment(k)["brightness"] != 0.4 for k in eng.keys()):
            bad.append(f"Rain forgot its settings: {eng.cfg['assign']['strip']}")
        win.press(w, (CA, ord("1")))
        if modes.common_mode(eng) != "cinema":
            bad.append("the other shortcuts stopped working")
        if hotkeys.bindings(config.load()).get("effect:Rain") != R:
            bad.append("the shortcut is forgotten after a restart")
        done(w)
        check(bad)


def test_every_mode_and_effect_can_have_a_shortcut():
    with FakeWindows() as win:
        w, eng = window()
        bad = []
        pool = [(m, k) for m in (CAS, hotkeys.MOD_CONTROL | hotkeys.MOD_SHIFT) for k in range(0x41, 0x5B)]
        for action, keys in zip(hotkeys.ACTIONS, pool):
            w.set_shortcut(action, keys)
        if len(win.on) != len(hotkeys.ACTIONS) or len(w.settings.shortcuts.rows) != len(hotkeys.ACTIONS):
            bad.append(f"{len(win.on)} of {len(hotkeys.ACTIONS)} shortcuts are on")
        for action, keys in zip(hotkeys.ACTIONS, pool):
            kind, _, name = action.partition(":")
            win.press(w, keys)
            got = modes.common_mode(eng) if kind == "mode" else eng.effect_name_for("kb1")
            if name and got != name:
                bad.append(f"{hotkeys.text(keys)} should start {name}, not {got}")
        missing = [n for n, _t, _d in QUICK if f"effect:{n}" not in hotkeys.ACTIONS and n != "Off"]
        if missing:
            bad.append(f"no shortcut possible for {missing}")
        done(w)
        check(bad)


def test_shortcut_list_changes_and_removes():
    with FakeWindows() as win:
        w, eng = window()
        w.go(SETTINGS_PAGE)
        bad = []
        lst = w.settings.shortcuts

        def rows():
            return {a: r.change.text() for a, r in lst.rows.items()}
        if rows() != {a: hotkeys.text(k) for a, k in hotkeys.DEFAULTS.items()} or lst.reset_btn.isEnabled():
            bad.append(f"the list starts with {rows()}")
        if "#" not in lst.rows["mode:rest"].note.text():
            bad.append("no hint that Ctrl+Alt+3 takes # away")
        # give Cinema's keys to Rain: the dialog says so, and Cinema loses them
        told = []

        def take(dlg):
            dlg.box.setCurrentIndex(dlg.box.findData("effect:Rain"))
            dlg.press(CA, ord("1"))
            told.append(dlg.note.text())
            dlg.save_btn.click()
        with_dialog(w, lst.add_btn, take)
        if "Cinema mode" not in told[0]:
            bad.append(f"taking Cinema's keys: the dialog only says {told[0]!r}")
        if rows().get("effect:Rain") != "Ctrl+Alt+1" or "mode:cinema" in rows():
            bad.append(f"after taking Cinema's keys: {rows()}")
        if w.home.tiles["cinema"].shortcut or "Ctrl" in w.tray_modes["cinema"].text():
            bad.append("Cinema still shows its old shortcut")
        win.press(w, (CA, ord("1")))
        if eng.effect_name_for("strip") != "Rain":
            bad.append("Ctrl+Alt+1 doesn't start Rain now")
        # change one, remove one, change nothing with Cancel
        with_dialog(w, lst.rows["mode:day"].change, lambda d: (d.press(CAS, ord("D")), d.save_btn.click()))
        lst.rows["mode:rest"].remove.click()
        with_dialog(w, lst.rows["toggle"].change, lambda d: (d.press(CAS, ord("X")), d.reject()))
        with_dialog(w, lst.rows["dimmer"].change, lambda d: d.remove_btn.click())
        r = rows()
        if r["mode:day"] != "Ctrl+Alt+Shift+D" or {"mode:rest", "dimmer"} & set(r) or r["toggle"] != "Ctrl+Alt+L":
            bad.append(f"after changing, removing and cancelling: {r}")
        if set(win.on.values()) != set(hotkeys.bindings(eng.cfg).values()):
            bad.append("Windows has other shortcuts than the list shows")
        if not w.tray_modes["day"].text().endswith("Ctrl+Alt+Shift+D"):
            bad.append(f"the tray menu shows {w.tray_modes['day'].text()!r}")
        real, QMessageBox.question = QMessageBox.question, lambda *a, **k: QMessageBox.Yes
        lst.reset_btn.click()
        QMessageBox.question = real
        if hotkeys.bindings(eng.cfg) != hotkeys.DEFAULTS or len(rows()) != len(hotkeys.DEFAULTS):
            bad.append("Reset doesn't bring the original shortcuts back")
        done(w)
        check(bad)


def test_unusable_keys_are_refused():
    busy = (CA, ord("K"))
    with FakeWindows(taken=[busy]) as win:
        w, eng = window()
        bad = []
        win.on.clear()                                       # what edit_shortcut() does before it opens the dialog
        dlg = ShortcutDialog(w, "effect:Rain")
        for keys, word in (((hotkeys.MOD_CONTROL, ord("C")), "two"), ((0, ord("R")), "two"), (busy, "Another app"),
                           ((hotkeys.MOD_WIN | hotkeys.MOD_ALT, ord("R")), "Windows key"), ((CA, 0x1B), "can't be used")):
            dlg.press(*R)
            dlg.press(*keys)                                 # a good one first: it must not stay behind
            if dlg.save_btn.isEnabled() or dlg.keys or word not in dlg.note.text():
                bad.append(f"{hotkeys.text(keys)}: {dlg.note.text()!r}, Save is {dlg.save_btn.isEnabled()}")
        dlg.press(CA, ord("3"))
        if not dlg.save_btn.isEnabled() or "#" not in dlg.note.text():
            bad.append("Ctrl+Alt+3: no hint that # can't be typed any more")
        dlg.reject()
        # keys another app took after they were chosen: shown as not working, not as if they did
        w.set_shortcut("effect:Rain", busy)
        if "another app" not in w.settings.shortcuts.rows["effect:Rain"].note.text() \
                or w.home.effect_tiles["Rain"].shortcut:
            bad.append("a shortcut that Windows refused looks like it works")
        done(w)
        check(bad)


def test_shortcuts_switched_off():
    with FakeWindows() as win:
        w, eng = window()
        bad = []
        w.settings.hk.click()
        if win.on or any(t.shortcut for t in w.home.tiles.values()) or "Ctrl" in w.tray_modes["day"].text():
            bad.append("switched off, but shortcuts are still registered or shown")
        with_dialog(w, "effect:Rain", lambda d: (d.press(*R), d.save_btn.click()))     # asked for one: on again
        if not w.settings.hk.isChecked() or R not in win.on.values():
            bad.append("a new shortcut doesn't work because shortcuts stay switched off")
        done(w)
        check(bad)


def test_broken_shortcut_settings():
    """Nonsense in the settings file must not stop the app or disable the good shortcuts."""
    cfg = {"hotkeys": {"mode:day": [3], "mode:rest": "x", "gone:thing": [3, 65], "effect:Rain": [3, 49],
                       "effect:Night Sky": [3, 49], "toggle": None, "mode:focus": [True, 65]}}
    b = hotkeys.bindings(cfg)
    assert [a for a, k in b.items() if k == (3, 49)] in (["effect:Rain"], ["effect:Night Sky"])
    assert "toggle" not in b and "gone:thing" not in b
    assert [b[f"mode:{m}"] for m in ("day", "rest", "focus")] == [hotkeys.DEFAULTS[f"mode:{m}"]
                                                                  for m in ("day", "rest", "focus")]
    assert len(set(b.values())) == len(b)


def test_dialog_takes_real_key_events():
    from PySide6.QtTest import QTest
    with FakeWindows():
        w, eng = window()
        bad = []
        real, hotkeys.held_modifiers = hotkeys.held_modifiers, lambda: 0
        dlg = ShortcutDialog(w, "effect:Rain")
        dlg.show()
        QTest.keyPress(dlg.field, Qt.Key_Control)
        if "Ctrl" not in dlg.field.text():
            bad.append(f"holding Ctrl shows {dlg.field.text()!r}")
        QTest.keyClick(dlg.field, Qt.Key_R, Qt.ControlModifier | Qt.AltModifier)
        QTest.keyRelease(dlg.field, Qt.Key_Control)
        if dlg.keys != R or dlg.field.text() != "Ctrl + Alt + R":
            bad.append(f"Ctrl+Alt+R was read as {dlg.keys} {dlg.field.text()!r}")
        QTest.keyClick(dlg.field, Qt.Key_Return)
        if dlg.result() != ShortcutDialog.Accepted:
            bad.append("Enter doesn't save")
        dlg = ShortcutDialog(w, "effect:Rain")
        dlg.show()
        QTest.keyClick(dlg.field, Qt.Key_Escape)
        if dlg.isVisible():
            bad.append("Esc doesn't close the dialog")
        hotkeys.held_modifiers = real
        done(w)
        check(bad)


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name, flush=True)
            except AssertionError as ex:
                failed += 1
                print("FAIL", name, "\n  " + str(ex).replace("\n", "\n  "), flush=True)
            except Exception:                                         # noqa: BLE001
                failed += 1
                print("ERROR", name, "\n  " + traceback.format_exc().replace("\n", "\n  "), flush=True)
    sys.stdout.flush()
    os._exit(1 if failed else 0)
