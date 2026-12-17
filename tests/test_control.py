"""Automated checks for the `ulukun` command, the AI connection and the app side of both.

Run:  python tests/test_control.py

Uses fake devices, temporary settings and its own pipe name; nothing here touches the real lights, a running Ulukun
or Claude's settings.
"""
from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEvent, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QMessageBox  # noqa: E402

APP = QApplication.instance() or QApplication(sys.argv)

from test_effects import _fake_engine  # noqa: E402

from ulukun import autostart, claude, cli, hotkeys, link, mcp, modes  # noqa: E402
from ulukun.control import SETTINGS, Control, ControlError  # noqa: E402
from ulukun.devices.serial_strip import DEFAULT_LAYOUT, SerialStrip  # noqa: E402
from ulukun.effects import EFFECTS  # noqa: E402
from ulukun.ui import MainWindow  # noqa: E402

PIPE = f"Ulukun-test-{os.getpid()}"
claude._code_file = claude._app_file = lambda: None            # never the real ones
autostart.is_enabled = lambda: False


SLOT_ERRORS: list[str] = []            # an error behind a button doesn't reach the test by itself
sys.excepthook = lambda t, v, tb: SLOT_ERRORS.append("".join(traceback.format_exception(t, v, tb)))


def window(allowed=True, strip=False):
    eng = _fake_engine()
    eng._sync_sources = lambda active: None
    if strip:
        s = SerialStrip("COM99", "SK0000", "77", DEFAULT_LAYOUT)
        s._write = lambda c: None
        eng.devices[0] = s
        eng.geo = {d.info.key: eng._make_geo(d) for d in eng.devices}
        eng.cfg["assign"].clear()
    eng.cfg["ai_control"] = allowed
    w = MainWindow(eng)
    w.timer.stop()
    w.automation._t.stop()
    w.control = Control(w, PIPE)
    w.set_view("Advanced")
    w.show()
    APP.processEvents()
    return w, eng, w.control


def done(w):
    w.control.server.close()
    w.tray.hide()
    w.hide()
    w.deleteLater()
    APP.sendPostedEvents(None, QEvent.DeferredDelete)           # really gone, so later tests don't get slower
    APP.processEvents()


def ask(fn, *a, **kw):
    """Run fn in a second thread, as another program would, while the window keeps working."""
    box = {}

    def work():
        try:
            box["r"] = fn(*a, **kw)
        except Exception as e:                                                  # noqa: BLE001
            box["e"] = e
    t = threading.Thread(target=work, daemon=True)
    t.start()
    end = time.monotonic() + 20
    while t.is_alive() and time.monotonic() < end:
        APP.processEvents()
        time.sleep(0.002)
    assert not t.is_alive(), "no answer"
    if "e" in box:
        raise box["e"]
    return box["r"]


def refused(fn, *a, **kw) -> str:
    try:
        fn(*a, **kw)
    except (ControlError, link.LinkError, claude.ClaudeError) as e:
        return str(e)
    raise AssertionError(f"{a} {kw} should have been refused")


def check(problems):
    assert not problems, "\n".join(problems)


# --- permission ---------------------------------------------------------------------------------------
def test_nothing_works_until_the_user_allows_it():
    w, eng, c = window(allowed=False)
    before = json.dumps(eng.cfg["assign"])
    for cmd in c.commands:
        text = refused(ask, link.call, cmd, {}, PIPE)
        assert "allow" in text, f"{cmd}: {text}"
    assert ask(link.call, "hello", None, PIPE)["allowed"] is False
    assert json.dumps(eng.cfg["assign"]) == before
    done(w)


def test_only_the_question_in_the_window_can_allow_it():
    for button, want in ((QMessageBox.No, False), (QMessageBox.Yes, True)):
        w, eng, c = window(allowed=False)
        ask(link.call, "ask", None, PIPE)
        ask(link.call, "ask", None, PIPE)                       # asking twice shows one question
        APP.processEvents()
        boxes = [b for b in w.findChildren(QMessageBox) if b.isVisible()]
        assert len(boxes) == 1, f"{len(boxes)} questions"
        assert boxes[0].defaultButton() is boxes[0].button(QMessageBox.No)
        assert ask(link.call, "hello", None, PIPE)["asking"] is True
        boxes[0].button(button).click()
        APP.processEvents()
        h = ask(link.call, "hello", None, PIPE)
        assert (h["allowed"], h["asking"]) == (want, False), h
        assert w.settings.ai.isChecked() is want
        done(w)
    w, eng, c = window()
    for name in ("ai_control", "hotkeys", "modes"):             # can't be reached through the settings either
        refused(c.change_settings, {name: True})
    done(w)


# --- lights -------------------------------------------------------------------------------------------
def test_modes_and_effects():
    w, eng, c = window()
    bad = []
    for mid in modes.ORDER:
        c.set_lights(mode=mid)
        if modes.common_mode(eng) != mid or not w.home.tiles[mid].isChecked():
            bad.append(f"mode {mid} isn't on, or its button doesn't show it")
    for E in EFFECTS:
        c.set_lights(effect=E.name.upper())
        if {eng.effect_name_for(k) for k in eng.keys()} != {E.name}:
            bad.append(f"effect {E.name} isn't on")
    c.set_lights(power=False)
    if eng.cfg["power"]:
        bad.append("power off doesn't work")
    c.set_lights(brightness=40)
    if eng.cfg["power"] or eng.cfg["brightness"] != 0.4 or w.home.bright.value() != 40:
        bad.append("brightness 40 is wrong, or switched the lights on")
    c.set_lights(effect="rain")
    if not eng.cfg["power"]:
        bad.append("picking an effect leaves the lights off")
    c.set_lights(mode="day", power=False)
    if eng.cfg["power"]:
        bad.append("mode together with power off leaves them on")
    done(w)
    check(bad)


def test_every_setting_of_every_effect_and_mode():
    """What list_options explains can be set, reaches the lights and is shown as the new value."""
    w, eng, c = window()
    bad = []

    def other(row):
        if "range" in row:
            return float(row["range"].split(" to ")[0])
        if "choices" in row:
            return row["choices"][-1]
        return (not row["now"]) if "true" in row["kind"] else "#123456"
    for what, names in (("effect", [e.name for e in EFFECTS]), ("mode", modes.ORDER)):
        for name in names:
            c.set_lights(**{what: name})
            for key, row in c.list_options(name)["settings"].items():
                if not row["meaning"]:
                    bad.append(f"{name}: {key} isn't explained")
                new = other(row)
                try:
                    c.set_lights(settings={key: new})
                except ControlError as e:
                    bad.append(f"{name}: {key}={new}: {e}")
                    continue
                now = c.list_options(name)["settings"][key]["now"]
                if now != new:
                    bad.append(f"{name}: {key} is {now} after it was set to {new}")
                if key not in ("own_brightness", "keyboard_brightness", "lamp_brightness"):
                    used = [eng.device_effect(k).v[key] for k in eng.keys() if key in eng.device_effect(k).v]
                    if not used or any(u != new for u in used):
                        bad.append(f"{name}: lights use {key}={used} after it was set to {new}")
    done(w)
    check(bad)


def test_brightness_of_one_look():
    w, eng, c = window()
    c.set_lights(effect="Rain", settings={"own_brightness": 30})
    assert {eng.assignment(k)["brightness"] for k in eng.keys()} == {0.3}
    c.set_lights(mode="rest")
    c.set_lights(effect="Rain")
    assert eng.assignment("strip")["brightness"] == 0.3, "the brightness isn't remembered"
    c.set_lights(mode="rest", settings={"own_brightness": 50, "keyboard_brightness": 20})
    assert eng.assignment("strip")["brightness"] == 0.5 and abs(eng.assignment("kb1")["brightness"] - 0.1) < 1e-9
    c.save_mode("rest", "reset")
    assert eng.assignment("strip")["brightness"] == 0.3
    c.set_lights(effect="Night Sky", settings={"density": 0.9})
    c.save_mode("focus")
    c.set_lights(mode="day")
    c.set_lights(mode="focus")
    assert eng.effect_name_for("strip") == "Night Sky" and eng.device_effect("strip").v["density"] == 0.9
    done(w)


def test_single_lights():
    w, eng, c = window()
    c.set_lights(mode="cinema")
    c.set_lights(effect="Rain", devices=["keyboards"])
    assert [eng.effect_name_for(k) for k in eng.keys()] == ["Screen Sync", "Rain", "Rain"]
    assert eng.cfg["linked"] is False
    c.set_lights(settings={"speed": 3}, devices=["kb1"])
    assert eng.device_effect("kb1").v["speed"] == 3 and eng.device_effect("kb2").v["speed"] != 3
    rows = {d["id"]: d for d in c.get_lights()["devices"]}
    assert rows["strip"]["shows"] == "cinema mode" and rows["kb2"]["settings"]["speed"] == 1.0, rows
    assert "kb1" in refused(c.set_lights, effect="Rain", devices=["mouse"])
    refused(c.set_lights, power=False, devices=["strip"])
    c.change_settings({"linked": True})
    assert len({eng.effect_name_for(k) for k in eng.keys()}) == 1
    done(w)


def test_mistakes_change_nothing():
    w, eng, c = window()
    c.set_lights(mode="day")
    before = json.dumps(eng.cfg, sort_keys=True)
    bad = []
    for args in ({}, {"mode": "disco"}, {"effect": "Snow"}, {"mode": "day", "effect": "Rain"}, {"brightness": 0},
                 {"brightness": 101}, {"brightness": "bright"}, {"brightness": float("nan")}, {"brightness": True},
                 {"power": "maybe"}, {"settings": "fast"}, {"settings": {"speed": 2}},
                 {"effect": "Rain", "settings": {"speed": 99}}, {"effect": "Rain", "settings": {"speed": 2, "colour": 1}},
                 {"effect": "Rain", "settings": {"color1": "reddish"}}, {"effect": "Rain", "settings": {"color1": "#f"}},
                 {"effect": "Rain", "settings": {"drops": None}}, {"effect": "Rain", "settings": {"rainbow": "perhaps"}},
                 {"effect": "Rain", "settings": {"keyboard_brightness": 20}}, {"effect": "Rain", "devices": ["fridge"]},
                 {"effect": "Rain", "devices": [3]}, {"effect": "Rain", "brightness": 20, "devices": ["strip"]}):
        try:
            c.set_lights(**args)
            bad.append(f"{args} was accepted")
        except ControlError:
            pass
        if json.dumps(eng.cfg, sort_keys=True) != before:
            bad.append(f"{args} was refused but changed something")
            before = json.dumps(eng.cfg, sort_keys=True)
    for raw in (b"", b"hi", b"[]", b"3", b'{"cmd":"set_lights","args":[1]}', b'{"cmd":["x"]}', b'{"cmd":"quit"}',
                b'{"cmd":"set_lights","args":{"volume":3}}', b'{"cmd":"save_mode"}', b"\xff\xfe"):
        if c.handle(raw)["ok"]:
            bad.append(f"{raw} was accepted")
    done(w)
    check(bad)


# --- the other commands --------------------------------------------------------------------------------
def test_app_settings_are_set_and_shown():
    w, eng, c = window()
    calls = []
    real, autostart.set_enabled = autostart.set_enabled, calls.append
    new = {"linked": False, "auto_cinema": True, "video_apps": ["VLC.exe", "mpv.exe"], "off_on_lock": True,
           "off_on_sleep": True, "off_on_monitor": True, "evening_schedule": False, "evening_start": "9:05",
           "evening_end": "10:00", "evening_mode": "Focus", "start_with_windows": True, "start_minimized": False,
           "close_button": "quit", "lamps_on_quit": "keep", "update_rate": 30, "shortcuts_enabled": False, "view": "advanced", "accent": "teal"}
    assert set(new) == set(SETTINGS)
    c.change_settings(new)
    autostart.set_enabled = real
    now = {k: r["now"] for k, r in c.list_options("settings").items()}
    want = {**new, "video_apps": ["vlc.exe", "mpv.exe"], "evening_start": "09:05", "evening_mode": "focus",
            "accent": "Teal", "start_with_windows": False}                      # (its check is faked above)
    assert now == want, {k: (now[k], want[k]) for k in want if now[k] != want[k]}
    assert calls == [True]
    a, s = w.auto_page, w.settings
    seen = [a.cinema.isChecked(), a.apps.text(), a.t_start.time().toString("HH:mm"), a.mode.currentData(),
            a.offs["off_on_lock"].findChild(QCheckBox).isChecked(), s.minimized.isChecked(), s.close_box.currentData(),
            s.fps.currentData(), s.hk.isChecked(), s.lamps.currentData()]
    assert seen == [True, "vlc.exe, mpv.exe", "09:05", "focus", True, False, "quit", 30, False, "keep"], seen
    for k, v in (("evening_start", "25:00"), ("evening_mode", "party"), ("update_rate", 144), ("view", "pro"),
                 ("accent", "#123456"), ("video_apps", 3), ("linked", "both"), ("nonsense", 1)):
        refused(c.change_settings, {"auto_cinema": False, k: v})
    assert eng.cfg["automation"]["auto_cinema"] is True, "a refused change was half done"
    done(w)


def test_shortcuts():
    w, eng, c = window()
    real = hotkeys.register, hotkeys.is_free
    hotkeys.register, hotkeys.is_free = (lambda hwnd, active: []), (lambda hwnd, keys: keys != (3, ord("Z")))
    w.update_hotkeys()
    assert c.set_shortcut("rain", "ctrl + alt + r")["keys"] == "Ctrl+Alt+R"
    assert hotkeys.bindings(eng.cfg)["effect:Rain"] == (3, ord("R"))
    assert c.set_shortcut("Night Sky effect", "Ctrl+Alt+R")["taken_from"] == "Rain effect"
    c.set_shortcut("cinema", "")
    assert "mode:cinema" not in hotkeys.bindings(eng.cfg)
    assert "another app" in refused(c.set_shortcut, "rain", "Ctrl+Alt+Z")
    for keys in ("R", "Ctrl+R", "Ctrl+Alt", "Win+Alt+R", "Ctrl+Alt+Banana", "+"):
        refused(c.set_shortcut, "rain", keys)
    refused(c.set_shortcut, "party", "Ctrl+Alt+R")
    for keys in (*hotkeys.DEFAULTS.values(), (3, 0x6B), (6, 0x7B), (7, 0x20)):      # text() and parse() agree
        assert hotkeys.parse(hotkeys.text(keys)) == keys, hotkeys.text(keys)
    hotkeys.register, hotkeys.is_free = real
    done(w)


def test_tuning_one_light():
    w, eng, c = window()
    c.tune_device("strip", brightness=70, warmth=0.2, blue=80)
    t = eng.tuning("strip")
    assert (t["brightness"], t["warmth"], t["b"]) == (0.7, 0.2, 0.8)
    out = c.tune_device("kb1", enabled=False, show_white=True)
    assert out["kb1"]["enabled"] is False and eng.test_white == {"kb1"}
    card = w.devices.cards[1]
    assert not card.enabled.isChecked() and card.white.isChecked()
    c.tune_device("kb1", enabled=True, show_white=False)
    assert not eng.test_white and card.enabled.isChecked()
    c.tune_device("strip", reset=True)
    assert eng.tuning("strip")["brightness"] == 1.0
    refused(c.tune_device, "strip", gamma=9)
    done(w)


def test_strip_setup():
    w, eng, c = window(strip=True)
    key = eng.devices[0].info.key
    assert any("set_up_strip" in n for n in c.get_lights()["notes"])
    out = c.set_up_strip()
    assert key in eng.test_layout and out["layout"]["left"] == 17
    assert eng.strips_without_layout() == [key], "only looking must not count as set up"
    c.set_up_strip(left=15, top=28, start="bottom right", direction="counterclockwise")
    d = eng.device(key)
    assert (d.layout["left"], d.layout["top"], d.layout["start"], len(d.leds)) == (15, 28, "Bottom right", 61)
    refused(c.set_up_strip, left=500)
    refused(c.set_up_strip, device="kb1")
    c.set_up_strip(done=True)
    assert not eng.test_layout and not eng.strips_without_layout()
    c.set_up_strip()
    c.set_lights(mode="day")                                    # forgotten: the next look ends the test picture
    assert not eng.test_layout
    c.set_up_strip()
    assert c._test_timer.isActive()
    c._test_timer.timeout.emit()                                # forgotten for good: it ends by itself
    assert not eng.test_layout
    done(w)


# --- the command program and the AI connection ---------------------------------------------------------
class FakeFinder:
    """Finds these lights after a moment."""

    hits: list = []

    def __init__(self, seconds=0):
        self.problems, self.until, self.left = ["Bluetooth is switched off on this PC."], 0.0, list(self.hits)

    def start(self):
        self.until = time.monotonic() + 0.3
        return self

    @property
    def running(self):
        return time.monotonic() < self.until

    def news(self):
        out, self.left = self.left, []
        return out


def finds(*hits):
    from ulukun import control
    FakeFinder.hits = list(hits)
    control.Finder = FakeFinder


def test_lights_can_be_added_and_placed():
    import fake_hubs
    import fake_lights
    from ulukun.devices import net
    from ulukun.devices.family import Found
    wled, hue = fake_lights.FakeWled(12), fake_hubs.FakeHue()
    net.WEB_PORT = wled.web_port
    a = {"type": "wled", "id": "wled:1", "name": "Shelf", "address": fake_lights.ME, "count": 12, "port": wled.port}
    hub = {"type": "hue", "id": "hue:1", "name": "Philips Hue Bridge", "address": fake_lights.ME, "port": hue.web_port,
           "live_port": hue.dtls.port}
    finds(Found("wled", "wled:1", "Shelf", "Wi-Fi 127.0.0.1", a, note="12 LEDs"),
          Found("hue", "hue:1", "Philips Hue Bridge", "network 127.0.0.1", hub, step="bridge"),
          Found("bluetooth", "bt:9", "Hue Play", "Bluetooth", {"type": "bluetooth", "id": "bt:9", "name": "Hue Play", "address": "9",
                                                               "language": "hue"}, step="pair", strength=-60),
          Found("bluetooth", "bt:8", "Hue Play of the neighbor", "Bluetooth", {"type": "bluetooth", "id": "bt:8", "name": "x",
                                                                               "address": "8", "language": "hue"}, step="pair", strength=-89))
    w, eng, c = window()

    def tool(cmd, /, **args):
        return ask(link.call, cmd, args, PIPE)
    try:
        t = time.monotonic()
        r = tool("find_lights")
        assert time.monotonic() - t >= 0.3 and [x["id"] for x in r["lights"]] == ["wled:1", "hue:1", "bt:9"], r
        assert r["far_away_bluetooth_lights_left_out"] == 1 and "neighbor's lamp" not in json.dumps(r["lights"])
        assert r["notes"] == ["Bluetooth is switched off on this PC."]
        assert "find_lights" in refused(tool, "add_light", id="bt:8"), "a neighbor's lamp can be added"
        assert "find_lights" in refused(tool, "add_light", id="wled:7")
        r = tool("add_light", id="wled:1", place="above")
        assert r["added"] == [{"name": "Shelf", "id": "wled:1", "place": "Above the screen"}], r
        assert "already" in refused(tool, "add_light", id="wled:1")
        assert w.devices.cards[-1].dev.info.name == "Shelf" and "wled:1" in w.home.chips, "the window doesn't show it"
        assert tool("get_lights")["devices"][-1]["place"] == "Above the screen"
        r = tool("place_light", device="shelf", place="left", runs="top to bottom", name="Desk shelf", blink=True)
        assert r["place"] == "Left of the screen" and r["runs"] == "Top to bottom" and eng.cfg["lights"][0]["name"] == "Desk shelf", r
        assert "wled:1" in eng._blink
        for wrong in (dict(device="strip", place="left"), dict(device="strip", remove=True), dict(device="keyboards"),
                      dict(device="desk shelf", place="kitchen"), dict(device="desk shelf", runs="sideways")):
            refused(tool, "place_light", **wrong)

        r = tool("add_light", id="hue:1")                        # nobody has pressed the button yet
        assert "press the round button" in r["not_yet"] and not eng.cfg["hubs"], r
        hue.button = True
        r = tool("add_light", id="hue:1")
        assert {x["name"] for x in r["lights"]} == {"Play left", "Signe", "Hall"} and not eng.cfg["hubs"], r
        ids = {x["name"]: x["id"] for x in r["lights"]}
        assert "nonsense" in refused(tool, "add_light", id="hue:1", lights=["nonsense"])
        r = tool("add_light", id="hue:1", lights=[ids["Signe"]], place="right")
        assert [x["name"] for x in r["added"]] == ["Signe"] and list(eng.cfg["hubs"]) == ["hue:1"], r
        assert "user-key" not in json.dumps(r) + json.dumps(tool("get_lights")) + json.dumps(eng.cfg["hubs"])
        assert len(tool("add_light", id="hue:1")["lights"]) == 3, "asking again needs the button again"
        r = tool("set_lights", mode="day", settings={"lamp_brightness": 40})
        lamp = next(x for x in r["devices"] if x["name"] == "Signe")
        assert lamp["own_brightness"] == 40 and lamp["effect"] == "Solid Color", lamp
        assert [k for k in c.find("lamps")] == [ids["Signe"]]

        opened = []
        w.add_light = opened.append
        assert "window" in tool("add_light", id="bt:9")["not_yet"] and opened[0].id == "bt:9"

        tool("place_light", device="Signe", remove=True)
        tool("place_light", device="wled:1", remove=True)
        assert not eng.cfg["lights"] and not eng.cfg["hubs"] and len(w.devices.cards) == 3
    finally:
        done(w)
        wled.close()
        hue.close()


def test_command_line():
    finds()
    w, eng, c = window()
    bad = []
    real, cli.call = cli.call, lambda cmd, args=None: real(cmd, args, PIPE)
    out = []
    cli.print = lambda *a, **k: out.append(" ".join(map(str, a)))
    try:
        for line, test in (
                ("status", lambda: "rest" in out[-1] or "devices:" in out[-1]),
                ("effect rain speed=2 color1=orange", lambda: eng.device_effect("strip").v["color1"] == "#ffa500"),
                ("set drops=12 rainbow=on", lambda: eng.device_effect("kb1").v["drops"] == 12),
                ("off", lambda: not eng.cfg["power"]),
                ("on", lambda: eng.cfg["power"]),
                ("brightness 35%", lambda: eng.cfg["brightness"] == 0.35),
                ("mode gaming own_brightness=60 --on strip", lambda: eng.mode_for("strip") == "gaming"),
                ("settings evening_schedule=off video_apps=vlc.exe,mpv.exe",
                 lambda: eng.cfg["automation"]["video_apps"] == ["vlc.exe", "mpv.exe"]),
                ("settings", lambda: "evening_start" in out[-1]),
                ("list", lambda: "Thunderstorm" in out[-1]),
                ("list rain", lambda: "raindrops" in out[-1]),
                ("device strip brightness=70", lambda: eng.tuning("strip")["brightness"] == 0.7),
                ("shortcut rain none", lambda: "Rain effect" in out[-1]),
                ("reset-mode gaming", lambda: "gaming" not in eng.cfg["modes"]),
                ("find", lambda: "Bluetooth is switched off" in out[-1]),
                ("--json status", lambda: json.loads(out[-1])["power"] is True)):
            code = ask(cli.main, line.split())
            if code or not test():
                bad.append(f"ulukun {line}: exit {code}, {out[-1] if out else ''}")
        for line in ("mode disco", "set speed", "set nothing=1", "strip", "device fridge", "add wled:1", "place strip left",
                     "blink fridge", "remove strip"):
            if ask(cli.main, line.split()) != 1:
                bad.append(f"ulukun {line} should fail")
    finally:
        cli.call = real
        del cli.print
    done(w)
    check(bad)


def test_setup_command():
    """`ulukun setup`: asks in the window, waits for the answer, and only then tells Claude."""
    real = cli.call, claude.connect
    out, connected = [], []
    claude.connect = lambda: connected.append(1) or ["Claude Code"]        # (connected() still finds nothing)
    cli.print = lambda *a, **k: out.append(" ".join(map(str, a)))
    cli.call = lambda cmd, args=None: real[0](cmd, args, PIPE)
    try:
        for button, code in ((QMessageBox.No, 1), (QMessageBox.Yes, 0)):
            w, eng, c = window(allowed=False)
            QTimer.singleShot(900, lambda: w.findChild(QMessageBox).button(button).click())
            assert ask(cli.main, ["setup"]) == code, out
            assert eng.cfg["ai_control"] is (code == 0) and len(connected) == (code == 0), out
            done(w)
        w, eng, c = window()                                    # already allowed: no question
        assert ask(cli.main, ["setup"]) == 0 and not w.findChild(QMessageBox)
        done(w)
    finally:
        cli.call, claude.connect = real
        del cli.print


def test_tools_match_the_app():
    """The tool list is written down in mcp.py (it must work while Ulukun is closed), so it must not go stale."""
    w, eng, c = window()
    bad = []
    if mcp.MODES != modes.ORDER or mcp.EFFECTS != [e.name for e in EFFECTS]:
        bad.append("mcp.py lists other modes or effects than the app has")
    from ulukun.devices import place
    if mcp.PLACES != place.PLACES or mcp.TOOLS[-1]["inputSchema"]["properties"]["runs"]["enum"] != place.RUNS:
        bad.append("mcp.py lists other places than the app has")
    if [t["name"] for t in mcp.TOOLS] != list(c.commands):
        bad.append("mcp.py has other tools than the app")
    for t in mcp.TOOLS:
        sig = inspect.signature(c.commands[t["name"]]).parameters
        if set(t["inputSchema"]["properties"]) != set(sig):
            bad.append(f"{t['name']}: {sorted(t['inputSchema']['properties'])} but the app takes {sorted(sig)}")
        if any(sig[r].default is not inspect.Parameter.empty and r not in ("action", "keys")
               for r in t["inputSchema"].get("required", [])):
            bad.append(f"{t['name']}: something optional is marked as required")
    done(w)
    check(bad)


def _serve(messages, name=PIPE):
    """Talk to the real MCP server program."""
    code = (f"import sys; sys.path.insert(0, {str(ROOT)!r}); from ulukun import link, mcp; "
            f"mcp.call = lambda c, a: link.call(c, a, {name!r}); sys.exit(mcp.serve())")
    data = b"".join((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n" for m in messages)
    r = ask(subprocess.run, [sys.executable, "-c", code], input=data, capture_output=True, timeout=15)
    assert r.returncode == 0 and not r.stderr, r.stderr.decode()
    return [json.loads(x) for x in r.stdout.splitlines()]


def test_mcp_with_older_ai_apps():
    w, eng, c = window()
    out = _serve([
        {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                       "clientInfo": {"name": "t", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": "c", "method": "tools/call", "params": {"name": "set_lights", "arguments": {
            "effect": "Rain", "settings": {"speed": 2}}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "set_lights", "arguments": {"mode": "x"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "format_disk"}},
        {"jsonrpc": "2.0", "id": 6, "method": "resources/list"}, b"{oops", b"", b"[]"])
    by = {m["id"]: m for m in out}
    assert len(out) == 9, out
    assert by[0]["result"]["protocolVersion"] == "2025-06-18" and by[1]["result"] == {}
    assert len(by[2]["result"]["tools"]) == len(mcp.TOOLS)
    assert by["c"]["result"]["isError"] is False and eng.device_effect("strip").v["speed"] == 2
    assert json.loads(by["c"]["result"]["content"][0]["text"])["devices"][0]["effect"] == "Rain"
    assert by[4]["result"]["isError"] is True and "cinema" in by[4]["result"]["content"][0]["text"]
    assert by[5]["error"]["code"] == -32602 and by[6]["error"]["code"] == -32601
    done(w)


def test_mcp_with_new_ai_apps():
    meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                      "io.modelcontextprotocol/clientCapabilities": {}}}
    old = {"_meta": {"io.modelcontextprotocol/protocolVersion": "1900-01-01"}}
    out = _serve([{"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": meta},
                  {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": meta},
                  {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "get_lights", **meta}},
                  {"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": old}], "Ulukun-nobody-here")
    assert out[0]["result"]["supportedVersions"] == ["2026-07-28"]
    assert all(m["result"]["resultType"] == "complete" for m in out[:3])
    assert all(m["result"]["ttlMs"] and m["result"]["cacheScope"] for m in out[:2])
    assert out[2]["result"]["isError"] and "isn't running" in out[2]["result"]["content"][0]["text"]
    assert out[3]["error"]["code"] == -32022 and out[3]["error"]["data"]["supported"] == ["2026-07-28"]


def test_claude_settings_files():
    d = Path(tempfile.mkdtemp())
    code, app = d / ".claude.json", d / "claude_desktop_config.json"
    real = claude._code_file, claude._app_file
    claude._code_file, claude._app_file = (lambda: code if code.exists() else None), (lambda: app)
    mine = {"theme": "dark", "mcpServers": {"other": {"command": "x"}}, "text": "çğış 日本"}
    code.write_text(json.dumps(mine), "utf-8")
    try:
        w, eng, c = window(allowed=False)
        w.go(4)
        assert w.settings.claude_btn.text() == "Connect to Claude"
        w.settings.claude_btn.click()
        got = json.loads(code.read_text("utf-8"))
        assert got["mcpServers"]["ulukun"] == {"type": "stdio", **claude.server()}
        assert got["mcpServers"].pop("ulukun") and got == mine, "something else in the file changed"
        assert json.loads(app.read_text("utf-8"))["mcpServers"]["ulukun"] == claude.server()
        assert claude.connected() == [claude.CODE, claude.APP]
        assert eng.cfg["ai_control"] and w.settings.ai.isChecked() and "Disconnect" in w.settings.claude_btn.text()
        w.settings.claude_btn.click()
        assert json.loads(code.read_text("utf-8")) == mine and not claude.connected()
        w.settings.copy_btn.click()
        assert json.loads(QApplication.clipboard().text())["mcpServers"]["ulukun"] == claude.server()
        done(w)
        # another copy's entry (a test install, for example) is not ours to remove
        other = {"mcpServers": {"ulukun": {"command": r"D:\elsewhere\ulukun-cli.exe", "args": ["mcp"]}}}
        code.write_text(json.dumps(other), "utf-8")
        assert claude.disconnect() == [] and json.loads(code.read_text("utf-8")) == other
        code.write_text("{ broken", "utf-8")
        refused(claude.connect)
        assert code.read_text("utf-8") == "{ broken", "a file with a mistake must be left alone"
        assert sorted(p.name for p in d.iterdir()) == sorted([code.name, app.name]), "left something behind"
        assert Path(claude.server()["args"][0]).exists()
    finally:
        claude._code_file, claude._app_file = real


def test_the_claude_entry_survives_until_claude_has_seen_it():
    """The running Claude app writes its settings from memory and drops what was added meanwhile."""
    d = Path(tempfile.mkdtemp())
    code, app = d / ".claude.json", d / "claude_desktop_config.json"
    real = claude._code_file, claude._app_file
    claude._code_file, claude._app_file = (lambda: code), (lambda: app)

    def there(f):
        return "ulukun" in json.loads(f.read_text("utf-8")).get("mcpServers", {})

    def overwrite(f, n):
        f.write_text(json.dumps({"preferences": n}), "utf-8")
        os.utime(f, (n, n))                                     # surely another time stamp
    try:
        code.write_text("{}", "utf-8")
        w, eng, c = window(allowed=False)
        w.go(4)
        w.settings.claude_btn.click()
        assert set(eng.cfg["claude_waiting"]) == {claude.CODE, claude.APP} and c._claude_timer.isActive()
        assert "isn't enough" in w.settings.claude_text.text()
        for n in (1000, 2000):
            overwrite(app, n)
            c.keep_claude()
            assert there(app) and json.loads(app.read_text("utf-8"))["preferences"] == n
        app.write_text("{ half writ", "utf-8")
        c.keep_claude()                                         # must not disturb, and must look again
        overwrite(app, 3000)
        c.keep_claude()
        assert there(app)
        meta = {"_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
                          "io.modelcontextprotocol/clientInfo": {"name": "claude-ai", "version": "1"},
                          "io.modelcontextprotocol/clientCapabilities": {}}}
        _serve([{"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": meta},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_lights", **meta}}])
        APP.processEvents()
        assert set(eng.cfg["claude_waiting"]) == {claude.CODE}, "the Claude app opened it, but that wasn't noticed"
        assert "Ready: Claude app" in w.settings.claude_text.text(), w.settings.claude_text.text()
        overwrite(app, 4000)                                    # from now on it is Claude's and the user's business
        c.keep_claude()
        assert not there(app)
        _serve([{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {
            "protocolVersion": "2025-11-25", "clientInfo": {"name": "claude-code", "version": "2"}}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "get_lights"}}])
        APP.processEvents()
        assert not eng.cfg["claude_waiting"] and not c._claude_timer.isActive()
        w.settings.claude_btn.click()                           # disconnect: stays away
        c.keep_claude()
        assert not there(code)
        eng.cfg["claude_waiting"] = {claude.APP: time.time() - 1}
        c.keep_claude()
        assert not there(app) and not eng.cfg["claude_waiting"], "it must give up some day"
        assert claude.which("cursor") is None
        done(w)
    finally:
        claude._code_file, claude._app_file = real


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                SLOT_ERRORS.clear()
                fn()
                check(SLOT_ERRORS)
                print("PASS", name, flush=True)
            except AssertionError as ex:
                failed += 1
                print("FAIL", name, "\n  " + (str(ex) or traceback.format_exc()).replace("\n", "\n  "), flush=True)
            except Exception:                                         # noqa: BLE001
                failed += 1
                print("ERROR", name, "\n  " + traceback.format_exc().replace("\n", "\n  "), flush=True)
    sys.stdout.flush()
    os._exit(1 if failed else 0)
