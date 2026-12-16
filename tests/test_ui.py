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

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QComboBox, QDoubleSpinBox, QMessageBox,  # noqa: E402
                               QPushButton, QSlider, QSpinBox)

APP = QApplication.instance() or QApplication(sys.argv)

from test_effects import _fake_engine  # noqa: E402

from ulukun import modes  # noqa: E402
from ulukun.effects import EFFECTS  # noqa: E402
from ulukun.engine import SCREEN_SYNC, TUNING_PARAMS  # noqa: E402
from ulukun.ui import MainWindow  # noqa: E402
from ulukun.ui.basic import BRIGHT, QUICK  # noqa: E402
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
    if "No supported lights" not in w.home.notice_text.text() or "G213" not in w.home.notice_text.text():
        bad.append(f"no lights: Home says {w.home.notice_text.text()!r}")
    if "different things" in w.home.adjust_sub.text():
        bad.append("no lights: the Adjust panel talks about devices that aren't there")
    w.home.tick()
    w.home.notice_btn.click()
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
