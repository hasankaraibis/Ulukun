"""Automated checks for the "Add a light" window and for added lights on the Devices page.

Run:  python tests/test_add_light.py

Uses pretend lights on this PC and temporary settings; nothing here touches the real network, Bluetooth or lights.
"""
from __future__ import annotations

import os
import sys
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QComboBox, QInputDialog, QLabel, QMessageBox, QPushButton  # noqa: E402

import fake_hubs as hubs  # noqa: E402
import fake_lights as fake  # noqa: E402
from test_lights import FakeLamp, near, with_lamp  # noqa: E402  (first: it points the network code at this PC)
from test_ui import APP, done, window  # noqa: E402

from ulukun.devices import bluetooth, net, place  # noqa: E402
from ulukun.devices.family import Found, family  # noqa: E402
from ulukun.engine import PLACE_PARAMS  # noqa: E402
from ulukun.ui import add_light  # noqa: E402

ERRORS: list[str] = []
sys.excepthook = lambda t, v, tb: ERRORS.append("".join(traceback.format_exception(t, v, tb)))


class FakeFinder:
    hits: list[Found] = []
    problems: list[str] = []
    progress = 0.5

    def __init__(self, *_a) -> None:
        self.left, self.until, self.stopped = list(self.hits), time.monotonic() + 0.15, False

    def start(self):
        return self

    def stop(self):
        self.stopped = True

    @property
    def running(self):
        return time.monotonic() < self.until

    def news(self):
        out, self.left = self.left, []
        return out


add_light.Finder = FakeFinder
RADIO = ["on"]                                   # this PC's Bluetooth, as the tests want it (never the real one)
bluetooth.radio_state = lambda: RADIO[0]


def until(check, what, seconds: float = 6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        APP.processEvents()
        v = check()
        if v:
            return v
        time.sleep(0.005)
    raise AssertionError(what() if callable(what) else what)


def opened(*hits, problems=()):
    """The main window with "Add a light" open and these lights found."""
    FakeFinder.hits, FakeFinder.problems = list(hits), list(problems)
    w, eng = window()
    for d in eng.devices:
        d.start()                                                # (pretend devices: they take everything)
    eng.start()
    w.devices.findChildren(QPushButton)[1].click()
    dlg = w.add_window
    until(lambda: not dlg._searching, "the search never ends")
    return w, eng, dlg


def finish(w, eng, *fakes):
    eng.stop()
    done(w)
    for f in fakes:
        f.close()
    assert not ERRORS, ERRORS.pop()


def button(dlg, text: str) -> QPushButton:
    for b in dlg.findChildren(QPushButton):
        if b.text() == text and b.isVisibleTo(dlg):
            return b
    raise AssertionError(f"no button {text!r}; there are {[b.text() for b in dlg.findChildren(QPushButton) if b.isVisibleTo(dlg)]}")


def wled(f) -> Found:
    net.WEB_PORT = f.web_port
    return Found("wled", "wled:1", "Shelf", "Wi-Fi 127.0.0.1", {"type": "wled", "id": "wled:1", "name": "Shelf", "address": fake.ME,
                                                                "count": f.count, "port": f.port}, note=f"{f.count} LEDs")


def bt(name, step="", strength=-50, language="elk") -> Found:
    e = {"type": "bluetooth", "id": "bt:" + name, "name": name, "address": name, "language": language}
    return Found("bluetooth", e["id"], name, "Bluetooth", e, step=step, strength=strength)


def test_a_light_is_found_added_and_placed():
    f = fake.FakeWled(24)
    w, eng, dlg = opened(bt("Far away", strength=-91), wled(f), bt("Near"))
    try:
        order = [dlg.rows.itemAt(i).widget().name.text() for i in range(dlg.rows.count()) if dlg.rows.itemAt(i).widget()]
        assert order == ["Shelf", "Near", "Far away"], f"faint Bluetooth lights belong at the end: {order}"
        far = dlg.hits["bt:Far away"][1]
        assert far.isHidden() and not dlg.hits["bt:Near"][1].isHidden(), "a neighbor's light is offered like an own one"
        assert "neighbor" in dlg.far.text() and not dlg.far.isHidden()
        dlg.far.click()
        assert not far.isHidden() and "neighbor" in far.below.text() and dlg.far.isHidden()
        dlg.hits["wled:1"][2].click()
        APP.processEvents()
        assert dlg.title.text() == "Where is it?" and dlg.added == ["wled:1"] and eng.is_added("wled:1")
        row = dlg.findChild(add_light.PlaceControls)
        assert row.boxes["place"].currentText() == place.AROUND and not row.boxes["runs"].isVisibleTo(dlg)
        row.boxes["place"].setCurrentText(place.ABOVE)
        assert eng.device("wled:1").placement == {**eng.device("wled:1").placement, "place": place.ABOVE, "runs": place.EAST}
        assert row.boxes["runs"].isVisibleTo(dlg), "a straight light has a first and a last color"
        w.apply_effect("Solid Color")
        w.set_param(eng.keys(), "Solid Color", "color1", "#ff0000")
        until(lambda: f.leds[0][0] == 255 and f.leds[0][1] < 5, lambda: str(f.leds[0]))
        button(dlg, "Blink").click()
        until(lambda: f.leds[0] == (0, 0, 0), "doesn't blink")
        until(lambda: f.leds[0][1] > 200, "doesn't blink white")
        button(dlg, "Add another light").click()
        assert dlg.pages.currentIndex() == 0 and not dlg.hits["wled:1"][2].isEnabled() and dlg.hits["wled:1"][2].text() == "Added"
        button(dlg, "Done").click()
        card = w.devices.cards[-1]
        assert card.dev.info.key == "wled:1" and card.layout_btn.isHidden() and "wled:1" in w.home.chips
        # a strip round the screen still needs its LED counts
        card.place.boxes["place"].setCurrentText(place.AROUND)
        assert not card.layout_btn.isHidden() and eng.strips_without_layout() == ["wled:1"] and w.home.notice_btn.text() == "Set up LED strip"
        card.layout_btn.setChecked(True)
        until(lambda: f.leds[0] == (255, 255, 255) or max(f.leds[0]) > 150 and min(f.leds[0]) > 100, lambda: f"no test picture: {f.leds[:3]}")
        eng.set_strip_layout("wled:1", left=5, top=14, right=5)
        card._layout_done()
        assert eng.strips_without_layout() == [] and [led.side for led in eng.device("wled:1").leds].count("top") == 14
        assert "5 | 14 | 5" == " | ".join(str(eng.cfg["places"]["wled:1"][s]) for s in ("left", "top", "right"))
    finally:
        finish(w, eng, f)


def test_hue_bridge():
    f = hubs.FakeHue()
    hub = {"type": "hue", "id": "hue:1", "name": "Philips Hue Bridge", "address": fake.ME, "port": f.web_port, "live_port": f.dtls.port}
    w, eng, dlg = opened(Found("hue", "hue:1", "Philips Hue Bridge", "network", hub, step="bridge"))
    real, add_light.QTimer.singleShot = add_light.QTimer.singleShot, lambda ms, ctx, fn: real(30, ctx, fn)
    try:
        dlg.hits["hue:1"][2].click()
        until(lambda: len([r for r in f.requests if r[2] == "/api"]) >= 3, "doesn't keep asking for the button")
        assert dlg.status.text() == "Waiting for the button …" and not eng.cfg["hubs"]
        f.button = True
        until(lambda: dlg.pages.currentIndex() == 2, lambda: dlg.status.text())
        names = [x.name for _c, x in dlg.checks]
        assert sorted(names) == ["Hall", "Play left", "Signe"], names
        assert not any(c.isChecked() for c, _x in dlg.checks), "takes lamps the user didn't choose"
        assert not button(dlg, "Add").isEnabled()
        for c, x in dlg.checks:
            c.setChecked(x.name != "Hall")
        button(dlg, "Add 2 lights").click()
        assert dlg.title.text() == "Where are they?" and len(eng.cfg["lights"]) == 2 and list(eng.cfg["hubs"]) == ["hue:1"]
        APP.processEvents()
        rows = dlg.findChildren(add_light.PlaceControls)
        rows = [r for r in rows if r.isVisibleTo(dlg)]
        rows[0].boxes["place"].setCurrentText(place.LEFT)
        w.apply_mode("day")
        until(lambda: near(list(f.lights["L1"]["color"]["xy"].values()), (0.5, 0.43), 0.06) and f.lights["L2"]["on"]["on"], lambda: str(f.lights["L1"]))
        button(dlg, "Add another light").click()
        assert dlg.hits["hue:1"][2].text() == "Choose lights", "the bridge is connected, no button needed"
        f.button = False
        dlg.hits["hue:1"][2].click()
        until(lambda: dlg.pages.currentIndex() == 2, lambda: dlg.status.text())
        assert [(x.name, c.isEnabled()) for c, x in dlg.checks if not c.isEnabled()] and sum(c.isEnabled() for c, _x in dlg.checks) == 1
        # ---- the bridge was reset and has forgotten us
        f.keys.clear()
        button(dlg, "Back").click()
        dlg.hits["hue:1"][2].click()
        again = until(lambda: next((b for b in dlg.findChildren(QPushButton) if b.text() == "Connect it again"), None), lambda: dlg.status.text())
        again.click()
        assert dlg.title.text() == "Connect your Hue Bridge"
        f.button = True
        until(lambda: dlg.pages.currentIndex() == 2, lambda: dlg.status.text())
        assert list(eng.cfg["hubs"]) == ["hue:1"] and len(eng.cfg["lights"]) == 2
        dlg.reject()

        # ---- the dimmer switch
        (s,) = w.devices.switches
        s.on.setChecked(True)
        until(lambda: (s.tick(), s.rows.count() == 4)[1], lambda: s.text.text())
        boxes = [s.rows.itemAt(i).widget().findChild(QComboBox) for i in range(4)]
        assert [b.currentData() for b in boxes] == ["toggle", "brighter", "dimmer", "next"], [b.currentData() for b in boxes]
        boxes[3].setCurrentIndex(boxes[3].findData("mode:rest"))

        def press(b, what="initial_press"):
            f.events.append([{"type": "update", "data": [{"type": "button", "id": b, "button": {"button_report": {"event": what}}}]}])
        press("B4")
        until(lambda: (w.tick(), eng.mode_for("strip") == "rest")[1], "the switch does nothing")
        before = eng.cfg["brightness"]
        for what in ("initial_press", "repeat", "repeat", "long_release"):
            press("B3", what)
        until(lambda: (w.tick(), abs(eng.cfg["brightness"] - (before - 0.3)) < 0.01)[1], lambda: f"brightness {eng.cfg['brightness']}")
        press("B1")
        until(lambda: (w.tick(), not eng.cfg["power"])[1], "the on/off button does nothing")
        s.on.setChecked(False)
        press("B1")
        for _ in range(20):
            APP.processEvents()
            w.tick()
            time.sleep(0.01)
        assert not eng.cfg["power"], "switched off, but the switch still works"
        eng.cfg["power"] = True

        # ---- removing the last lamp forgets the bridge
        QMessageBox.question, ask = (lambda *a, **k: QMessageBox.Yes), QMessageBox.question
        for c in [c for c in w.devices.cards if eng.is_added(c.dev.info.key)]:
            next(x for x in w.devices.cards if x.dev.info.key == c.dev.info.key)._remove()
        QMessageBox.question = ask
        assert not eng.cfg["hubs"] and not eng.cfg["lights"] and not w.devices.switches and len(w.devices.cards) == 3
        until(lambda: f.lights["L1"]["dimming"]["brightness"] == 44.0 and not f.lights["L2"]["on"]["on"], "lamps aren't put back")
        until(lambda: not f.areas, "our area stays in the Hue app")
    finally:
        add_light.QTimer.singleShot = real
        finish(w, eng, f)


def test_light_panels_need_their_button():
    f = fake.FakeNanoleaf()
    family("nanoleaf").LIVE_PORT = f.port
    e = {"type": "nanoleaf", "id": "nanoleaf:1", "name": "Shapes", "address": fake.ME, "port": f.web_port}
    w, eng, dlg = opened(Found("nanoleaf", "nanoleaf:1", "Shapes", "Wi-Fi", e, step="hold"))
    real, add_light.QTimer.singleShot = add_light.QTimer.singleShot, lambda ms, ctx, fn: real(30, ctx, fn)
    patience, add_light.PATIENCE = add_light.PATIENCE, 3
    try:
        dlg.hits["nanoleaf:1"][2].click()
        until(lambda: "wasn't pressed" in dlg.status.text(), "waits forever")
        add_light.PATIENCE = patience
        button(dlg, "Back").click()
        dlg.hits["nanoleaf:1"][2].click()
        f.open = True
        until(lambda: dlg.title.text() == "Where is it?", lambda: dlg.status.text())
        until(lambda: len(f.colors) == 3, "no colors")
        assert w.devices.cards[-1].dev.info.kind == "Light panels"
    finally:
        add_light.QTimer.singleShot = real
        finish(w, eng, f)


def test_bluetooth_lamps():
    hue = FakeLamp({bluetooth.HUE: ["read", "write"]}, bytes.fromhex("0101010201fe04048a759c69"))
    with_lamp(hue)
    w, eng, dlg = opened(bt("Hue Play", "pair", language="hue"), problems=["Bluetooth is switched off on this PC."])
    try:
        assert "switched off" in dlg.problem_text.text() and dlg.problem_text.isVisibleTo(dlg)
        hue.in_range = False
        dlg.hits["bt:Hue Play"][2].click()
        assert not hue.written and hue.paired is None, "connects before the user says so"
        button(dlg, "Connect").click()
        until(lambda: "range" in dlg.status.text(), lambda: dlg.status.text())
        assert button(dlg, "Connect").isEnabled() and not eng.cfg["lights"]
        hue.in_range = True
        button(dlg, "Connect").click()
        until(lambda: dlg.title.text() == "Where is it?", lambda: dlg.status.text())
        w.apply_mode("day")
        until(lambda: hue.last().startswith("0101010201fe0404"), hue.last)
        assert eng.cfg["lights"][0].get("before"), "doesn't remember how the lamp was"
        w.apply_effect("Off")                                    # like a dark scene in a movie at the moment of closing
        until(lambda: hue.last() == "010100", hue.last)
    finally:
        finish(w, eng)
    assert hue.last() == "0101010201fe04048a759c69" and "before" not in eng.cfg["lights"][0], hue.last()


def test_bluetooth_switched_off():
    """A friend's Hue lamps didn't show up: his PC's Bluetooth was off, and the only hint was a grey line at the end."""
    opened_settings = []
    real_startfile, real_look = add_light.os.startfile, add_light.RADIO_LOOK
    add_light.os.startfile = opened_settings.append
    add_light.RADIO_LOOK = 0.05
    RADIO[0] = "off"
    w, eng, dlg = opened(problems=["Bluetooth is switched off on this PC."])
    try:
        until(lambda: dlg.bt_banner.isVisibleTo(dlg), "no notice that Bluetooth is off")
        assert "Bluetooth is off" in dlg.bt_text.text()
        until(lambda: "No lights found" in dlg.search_text.text(), lambda: dlg.search_text.text())
        assert not dlg.problem_text.isVisibleTo(dlg), "says it twice"
        button(dlg, "Open Bluetooth settings").click()
        assert opened_settings == [bluetooth.SETTINGS_URL], opened_settings
        first = dlg.finder
        RADIO[0] = "on"                                          # switched on in Windows' settings
        until(lambda: not dlg.bt_banner.isVisibleTo(dlg), "the notice stays after Bluetooth was switched on")
        assert dlg.finder is not first, "didn't search again by itself"

        RADIO[0] = "off"                                         # the Connect step says it too, before Connect
        FakeFinder.hits = [bt("Hue Play", "pair", language="hue")]
        dlg.search()
        until(lambda: "bt:Hue Play" in dlg.hits, "the lamp wasn't listed")
        dlg.hits["bt:Hue Play"][2].click()
        until(lambda: "switched off" in dlg.status.text(), lambda: dlg.status.text())
        assert button(dlg, "Open Bluetooth settings")
        RADIO[0] = "on"
        until(lambda: "Bluetooth is on now" in dlg.status.text(), lambda: dlg.status.text())

        RADIO[0] = "missing"                                     # no Bluetooth at all: no searching again and again
        dlg._to_search()
        dlg.search()
        until(lambda: "no Bluetooth" in dlg.bt_text.text() and dlg.bt_banner.isVisibleTo(dlg), lambda: dlg.bt_text.text())
    finally:
        add_light.os.startfile, add_light.RADIO_LOOK = real_startfile, real_look
        RADIO[0] = "on"
        finish(w, eng)


def test_no_network_is_said():
    real = net.my_addresses
    net.my_addresses = lambda: ["169.254.10.20"]                 # Windows' address when there is no network
    try:
        net.search([], lambda f: None, 0.1)
    except OSError as e:
        assert "isn't connected to a network" in str(e), e
    else:
        raise AssertionError("searched a network the PC isn't in, without saying so")
    finally:
        net.my_addresses = real


def test_unknown_bluetooth_light_is_tried_out():
    lamp = FakeLamp({bluetooth.FFE1: ["write"]})
    with_lamp(lamp)
    w, eng, dlg = opened(bt("Magic LED", "try", language=""))
    try:
        dlg.hits["bt:Magic LED"][2].click()
        button(dlg, "Connect").click()
        first = until(lambda: next((b for b in dlg.findChildren(QPushButton) if b.text() == "No, try the next one" and b.isEnabled()
                                    and b.isVisibleTo(dlg)), None), lambda: dlg.status.text(), 8)
        n = int(dlg.title.text().split()[-1])
        assert dlg.title.text().startswith("Attempt 1 of") and n == len([v for v in bluetooth.LANGUAGES.values() if v.char == bluetooth.FFE1])
        first.click()
        yes = until(lambda: next((b for b in dlg.findChildren(QPushButton) if b.text() == "Yes, that's right" and b.isEnabled()
                                  and b.isVisibleTo(dlg) and dlg.title.text().startswith("Attempt 2")), None), "no second attempt", 8)
        second = [k for k, v in bluetooth.LANGUAGES.items() if v.char == bluetooth.FFE1][1]
        yes.click()
        assert eng.cfg["lights"][0]["language"] == second and dlg.title.text() == "Where is it?"
        lamp.written.clear()
        w.apply_effect("Solid Color")
        until(lambda: lamp.written, "no colors", 8)
    finally:
        finish(w, eng)


def test_home_assistant_by_hand():
    f = hubs.FakeHass()
    w, eng, dlg = opened()
    try:
        assert "No lights found" in dlg.search_text.text()
        button(dlg, "My light isn't in the list").click()
        dlg.kind.setCurrentIndex(add_light.MANUAL.index("Home Assistant"))
        button(dlg, "Connect").click()
        assert "every field" in dlg.manual_status.text()
        dlg.fields["address"].setText(f"127.0.0.1:{f.web_port}")
        dlg.fields["token"].setText("wrong")
        button(dlg, "Connect").click()
        until(lambda: "token" in dlg.manual_status.text(), lambda: dlg.manual_status.text())
        assert dlg.fields["token"].text() == "", "the token stays on the screen"
        dlg.fields["token"].setText(f.TOKEN)
        button(dlg, "Connect").click()
        until(lambda: dlg.pages.currentIndex() == 2, lambda: dlg.manual_status.text() + dlg.status.text())
        dlg.checks[1][0].setChecked(True)
        button(dlg, "Add 1 light").click()
        assert eng.cfg["lights"][0]["name"] == "Sofa" and f.TOKEN not in str(eng.cfg)
        w.apply_effect("Solid Color")
        until(lambda: f.calls, "no colors")
    finally:
        finish(w, eng, f)


def test_every_kind_by_hand():
    """Each form can be opened and filled in; mistakes are explained."""
    f, rgb = fake.FakeWled(9), hubs.FakeOpenRgb()
    box = fake.Udp(heard=lambda d, frm: None)
    w, eng, dlg = opened()
    net.WEB_PORT = f.web_port
    bad = []
    try:
        for i, name in enumerate(add_light.MANUAL):
            dlg.show_manual(None)
            dlg.kind.setCurrentIndex(i)
            if not dlg.fields:
                bad.append(f"{name}: no fields")
            for k, field in dlg.fields.items():
                if k in ("address", "token"):
                    field.setText("127.0.0.1" if k == "address" else "x")
            if i == 4:
                continue                                         # (needs a real USB device)
            if i == 5:
                dlg.fields["port"].setValue(rgb.port)
            button(dlg, "Connect").click()
            want = {0: lambda: dlg.manual_status.text() not in ("", "Connecting …"), 2: lambda: dlg.manual_status.text() not in ("", "Connecting …"),
                    5: lambda: dlg.pages.currentIndex() == 2 and len(dlg.checks) == 3}.get(i, lambda: dlg.title.text() == "Where is it?")
            until(want, lambda name=name: f"{name}: {dlg.title.text()} / {dlg.manual_status.text()} / {dlg.status.text()}", 12)
        ids = [e["id"] for e in eng.cfg["lights"]]
        if len(ids) != 2 or ids[0] != "wled:a1b2c3d4e5f6" or not ids[1].startswith("pixels:127.0.0.1"):
            bad.append(f"added {ids}")
        dlg.kind.setCurrentIndex(4)
        if dlg.fields["port"].count() < 1:
            bad.append("no USB choice")
    finally:
        finish(w, eng, f, rgb, box)
    assert not bad, "\n".join(bad)


def test_the_window_can_be_closed_any_time():
    class Slow(FakeLamp):
        async def connect(self):
            import asyncio
            await asyncio.sleep(0.4)
            await super().connect()
    lamp = Slow({bluetooth.HUE: ["read", "write"]}, bytes.fromhex("010101"))
    with_lamp(lamp)
    w, eng, dlg = opened(bt("Hue Play", "pair", language="hue"))
    try:
        dlg.hits["bt:Hue Play"][2].click()
        button(dlg, "Connect").click()
        dlg.reject()                                             # while it is still connecting
        end = time.monotonic() + 1
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)
        assert not eng.cfg["lights"], "added although the window was closed"
        w.add_light()
        w.add_window.close()
        w.add_light(bt("Hue Play", "pair", language="hue"))
        assert w.add_window.title.text().startswith("Connect this Hue lamp")
        w.add_window.close()
    finally:
        finish(w, eng)


def test_renaming_and_special_settings():
    f = fake.FakeWled(5)
    w, eng, dlg = opened(wled(f))
    real = QInputDialog.getText, QInputDialog.getInt, QMessageBox.warning
    try:
        dlg.hits["wled:1"][2].click()
        button(dlg, "Done").click()
        QInputDialog.getText = lambda *a, **k: ("Behind the sofa", True)
        w.devices.cards[-1]._rename(eng.cfg["lights"][0])
        assert eng.cfg["lights"][0]["name"] == "Behind the sofa" and w.home.chips["wled:1"].text() == "Behind the sofa"
        assert any(x.text() == "Behind the sofa" for x in w.devices.cards[-1].findChildren(QLabel))
        eng.add_light({"type": "govee", "id": "govee:1", "name": "G", "address": "127.0.0.1", "sections": 1})
        eng.add_light({"type": "wiz", "id": "wiz:1", "name": "W", "address": "127.0.0.1", "color": True})
        w.lights_changed()
        for key, want in (("govee:1", {"Blink", "Rename…", "Color sections…", "Remove…"}), ("wiz:1", {"Enter the key of your WiZ home…"}),
                          ("wled:1", {"Blink", "Rename…", "Remove…"})):
            card = next(c for c in w.devices.cards if c.dev.info.key == key)
            have = {a.text() for a in card._menu().actions() if a.text()}
            assert want <= have, (key, have)
        QInputDialog.getInt = lambda *a, **k: (6, True)
        card = next(c for c in w.devices.cards if c.dev.info.key == "govee:1")
        card._sections(next(e for e in eng.cfg["lights"] if e["id"] == "govee:1"))
        assert eng.device("govee:1").count == 6 and eng.device("govee:1").shape == "line"
        asked = []
        QMessageBox.warning = lambda *a, **k: asked.append(a)
        entry = next(e for e in eng.cfg["lights"] if e["id"] == "wiz:1")
        card = next(c for c in w.devices.cards if c.dev.info.key == "wiz:1")
        card._wiz_key(entry)
        assert asked and "key" not in entry
        QInputDialog.getText = lambda *a, **k: ("00112233445566778899AABBCCDDEEFF", True)
        next(c for c in w.devices.cards if c.dev.info.key == "wiz:1")._wiz_key(entry)
        assert eng.device("wiz:1").key == "00112233445566778899aabbccddeeff" and "0011" not in str(entry)
    finally:
        QInputDialog.getText, QInputDialog.getInt, QMessageBox.warning = real
        finish(w, eng, f)


def test_every_place_setting_is_explained():
    assert all(len(p.help) > 80 for p in PLACE_PARAMS)
    from PySide6.QtWidgets import QWidget

    from ulukun.ui.widgets import InfoButton
    w, eng, dlg = opened()
    try:
        dlg.show_manual(None)
        for i in range(len(add_light.MANUAL)):
            dlg.kind.setCurrentIndex(i)
            for key in dlg.fields:
                assert key in ("count", "port", "address") or dlg.form_box.findChildren(InfoButton), f"{add_light.MANUAL[i]}: {key}"
        assert isinstance(dlg.form_box, QWidget)
    finally:
        finish(w, eng)


if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and only in name:
            try:
                fn()
                print("PASS", name, flush=True)
            except Exception as ex:                              # noqa: BLE001
                failed += 1
                tb = traceback.extract_tb(ex.__traceback__)
                where = next((f"{Path(f.filename).name}:{f.lineno}" for f in reversed(tb) if "test_add_light" in f.filename and f.name.startswith("test_")), "?")
                print(f"FAIL {name} ({where})\n  {type(ex).__name__}: {str(ex)[:1500]}", flush=True)
                ERRORS.clear()
    sys.exit(1 if failed else 0)
