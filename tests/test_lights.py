"""Automated checks for Wi-Fi, Bluetooth and other added lights, against pretend lights on this PC (fake_lights.py).

Run:  python tests/test_lights.py [part of a test's name]

Nothing here reaches the real network, Bluetooth or the real lights.
"""
from __future__ import annotations

import asyncio
import colorsys
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fake_hubs as hubs  # noqa: E402
import fake_lights as fake  # noqa: E402

from ulukun.colors import to_xy  # noqa: E402
from ulukun.devices import bluetooth, dtls, family, lamparray, net, pixels, place, usbleds  # noqa: E402
from ulukun.devices.family import Found, family as module, open_light  # noqa: E402

ME = fake.ME
net.my_addresses = lambda: [ME]
net.EVERYONE = ME
RED, ORANGE, BLACK = (255, 0, 0), (255, 120, 0), (0, 0, 0)


def until(check, what: str, seconds: float = 4.0):
    """Wait until check() is true and return its value."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        v = check()
        if v:
            return v
        time.sleep(0.01)
    raise AssertionError(what() if callable(what) else what)


def near(a, b, by=2) -> bool:
    return a is not None and len(a) == len(b) and all(abs(x - y) <= by for x, y in zip(a, b))


class On:
    """A device that gets pictures 60 times a second, like from the real engine."""

    def __init__(self, entry: dict, cfg: dict | None = None) -> None:
        self.entry = entry
        self.cfg = {"places": {}, "hubs": {}, "lights": [], **(cfg or {})}
        self.d = open_light(entry, self.cfg)
        self.d.ASK_EVERY, self.d.REOPEN_EVERY, self.d.REOPEN_SLOWEST = 0.3, 0.15, 0.3
        self.picture, self.running = None, True
        self.d.start()
        self.thread = threading.Thread(target=self._feed, daemon=True)
        self.thread.start()

    def _feed(self) -> None:
        while self.running:
            if self.picture is not None:
                self.d.write(self.picture() if callable(self.picture) else self.picture)
            time.sleep(1 / 60)

    def show(self, *colors) -> None:
        """One color for all LEDs, or one per LED."""
        if len(colors) > 1:
            self.picture = np.array(colors, np.uint8)
        else:                                                    # (some lights say only later how many LEDs they have)
            self.picture = lambda: np.array(colors * len(self.d.leds), np.uint8)

    def off(self, how: str = "restore") -> None:
        self.running = False
        self.thread.join(1)
        self.d.stop(lamps=how)

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        if self.running:
            self.off("keep")


def no_mistakes(*fakes) -> None:
    bad = [w for f in fakes for kind in ("wrong", "web_wrong", "tcp_wrong") for w in getattr(f, kind, [])]
    assert not bad, "messages the light doesn't understand: " + "; ".join(bad[:3])


def searched(*families, seconds=1.2) -> dict[str, Found]:
    out = {}
    net.search([module(f) for f in families], lambda f: out.__setitem__(f.id, f), seconds)
    return out


# ---- finding ----------------------------------------------------------------------------------------------------
def test_search_finds_every_kind():
    from ulukun.devices import govee, lifx, magichome, twinkly, wiz, yeelight
    w, n, e, h = fake.FakeWled(), fake.FakeNanoleaf(), fake.FakeElgato(), hubs.FakeHass()
    mdns = fake.Announcer({
        "_wled._tcp.local": [("wled-desk", w.web_port, {"mac": "a1b2c3d4e5f6"})],
        "_nanoleafapi._tcp.local": [("Shapes 1234", n.web_port, {"id": "AA:BB:CC", "md": "NL42"})],
        "_elg._tcp.local": [("Elgato Key Light 1", e.web_port, {"id": "3C:6A:9D"})],
        "_hue._tcp.local": [("Hue Bridge - 1B2C3D", 443, {"bridgeid": "0017885a1b2c3d4e", "modelid": "BSB002"})],
        "_home-assistant._tcp.local": [("Home", h.web_port, {"uuid": "u1", "location_name": "Home", "base_url": f"http://{ME}:{h.web_port}"})]})
    li, wz, ye, tw, mh = fake.FakeLifx(), fake.FakeWiz(), fake.FakeYeelight(), fake.FakeTwinkly(), fake.FakeMagicHome()
    s = fake.Udp(heard=lambda d, f: None)
    govee.MY_PORT = s.port                                       # a port that is free here
    s.close()
    gv = fake.FakeGovee(govee.MY_PORT)
    net.MDNS = (ME, mdns.port)
    lifx.PORT, wiz.PORT, govee.ASK_PORT, govee.GROUP = li.port, wz.port, gv.port, ME
    yeelight.GROUP, yeelight.GROUP_PORT = ME, ye.port
    twinkly.ASK_PORT, magichome.ASK_PORT = tw.ears.port, mh.port
    try:
        hits = searched("hue", "wled", "lifx", "nanoleaf", "govee", "yeelight", "wiz", "twinkly", "magichome", "elgato", "hass")
        want = {"wled:a1b2c3d4e5f6", "nanoleaf:aabbcc", "elgato:3c6a9d", "hue:0017885a1b2c3d4e", "hass:u1", "lifx:d073d5001122",
                "wiz:a8bb50a4f94d", "yeelight:0x00000000080394a3", "twinkly:twinkly_33aaff", "magichome:accf23abcdef",
                "govee:1f80c5323236724e"}
        assert set(hits) == want, f"missing {want - set(hits)}, extra {set(hits) - want}"
        assert all(f.entry["address"] == ME for f in hits.values())
        assert hits["hue:0017885a1b2c3d4e"].step == "bridge" and hits["nanoleaf:aabbcc"].step == "hold"
        for id_, web_port, name, note in (("wled:a1b2c3d4e5f6", w.web_port, "Desk", "60 LEDs"), ("twinkly:twinkly_33aaff", tw.web_port, "Tree", "400 LEDs"),
                                          ("lifx:d073d5001122", 0, "Höhle", ""), ("elgato:3c6a9d", 0, "Left", "white light only"),
                                          ("wiz:a8bb50a4f94d", 0, "WiZ lamp F94D", "")):
            net.WEB_PORT = web_port
            f = hits[id_]
            module(f.type).complete(f)
            assert (f.name, f.note) == (name, note) and f.entry["name"] == name, (f.name, f.note)
        no_mistakes(w, n, e, h, li, wz, ye, tw, mh, gv)
    finally:
        for x in (w, n, e, h, mdns, li, wz, ye, tw, mh, gv):
            x.close()


def test_strange_answers_are_ignored():
    """Anyone in the network can send us anything."""
    import random
    r = random.Random(4)
    families = [module(f) for f in family.FAMILIES]
    good = [b'{"method":"getSystemConfig"}', b'{"msg":{}}', b"\xff\xff", b"{}", b"[]", b"null", b'{"msg":[1]}', b"a,b", b"\x01" * 36,
            b"HTTP/1.1 200 OK\r\nlocation: yeelight://\r\n\r\n", b"1234OK"]
    for port in (net.MDNS[1], 1234):
        for d in good + [bytes(r.randrange(256) for _ in range(r.randrange(200))) for _ in range(400)]:
            assert net._understand(families, d, "10.0.0.9", port) == []
    loop = b"\0\0\x84\0\0\0\0\x01\0\0\0\0" + b"\xc0\x0c\0\x0c\0\x01\0\0\0\x01\0\x02\xc0\x0c"          # a name that points at itself
    assert net.read_services(loop, "10.0.0.9") == []


# ---- Wi-Fi lights -------------------------------------------------------------------------------------------------
def wled_on(w, **more):
    net.WEB_PORT = w.web_port
    return On({"type": "wled", "id": "wled:a1b2c3d4e5f6", "name": "Desk", "address": ME, "count": w.count, "port": w.port, **more})


def test_wled():
    w = fake.FakeWled(1000)                                      # more than fits into one packet
    try:
        with wled_on(w) as on:
            c = np.zeros((1000, 3), np.uint8)
            c[0], c[489], c[999] = RED, ORANGE, (1, 2, 3)
            on.picture = c
            until(lambda: (w.leds[0], w.leds[489], w.leds[999]) == (RED, ORANGE, (1, 2, 3)), lambda: str(w.leds[:2]))
            assert w.state["bri"] == 255, "WLED's own dimmer makes everything darker"
            until(lambda: len(w.packets) >= 9, "a steady color isn't repeated: WLED goes back to its own effect")
            assert len(w.packets) < 40, "a steady color is sent far too often"
            on.off()
        assert w.state == {"on": True, "bri": 90, "seg": []}, f"not as before: {w.state}"
        no_mistakes(w)
    finally:
        w.close()


def test_wled_matrix_and_changed_size():
    w = fake.FakeWled(8, {"w": 4, "h": 2})
    try:
        with wled_on(w, count=30) as on:                         # it had 30 LEDs when it was added
            on.show(RED)
            until(lambda: on.d.count == 8, "doesn't notice the new number of LEDs")
            assert on.d.shape == "map" and len(on.d.leds) == 8 and on.d.leds[0].x < on.d.leds[3].x and on.d.leds[0].y < on.d.leds[4].y
            until(lambda: w.leds == [RED] * 8, "colors")
    finally:
        w.close()


def test_a_light_that_goes_away_comes_back():
    w = fake.FakeWled(5)
    try:
        with wled_on(w) as on:
            on.show(RED)
            until(lambda: w.leds[4] == RED, "colors")
            assert on.d.last_error is None and not on.d.connecting
            w.alive = False                                      # someone pulls the plug
            until(lambda: on.d.last_error, "a missing light isn't reported", 8)
            w.alive = True
            on.show(ORANGE)
            until(lambda: w.leds[4] == ORANGE and on.d.last_error is None, "doesn't come back", 8)
    finally:
        w.close()


def test_a_new_address_is_found():
    w = fake.FakeWled(5)
    real = family.locate
    family.locate = lambda t, i, seconds=4.0: ME if (t, i) == ("wled", "wled:a1b2c3d4e5f6") else None
    try:
        with wled_on(w, address="127.0.0.77") as on:              # the router gave it another address
            on.show(RED)
            until(lambda: w.leds[4] == RED, lambda: str(on.d.last_error), 12)
            assert on.entry["address"] == ME
    finally:
        family.locate = real
        w.close()


def lifx_entry(f, **more):
    e = {"type": "lifx", "id": "lifx:d073d5001122", "name": "x", "address": ME, "port": f.port}
    module("lifx").complete(Found("lifx", e["id"], "x", "", e))
    return {**e, **more}


def test_lifx_bulb():
    f = fake.FakeLifx()
    try:
        e = lifx_entry(f)
        assert e["zones"] == 1 and not e["tiles"] and e["kind"] == "Lamp" and e["name"] == "Höhle"
        with On(e) as on:
            on.show((128, 0, 0))
            until(lambda: near(f.hsbk[:3], (0, 65535, round(128 / 255 * 65535)), 40) and f.power == 65535, lambda: str(f.hsbk))
            on.picture = lambda: np.array([[int(time.monotonic() * 300) % 256, 9, 9]], np.uint8)         # always moving
            f.messages.clear()
            time.sleep(1)
            assert 10 <= len(f.messages) <= 24, f"{len(f.messages)} messages a second; LIFX asks for at most 20"
            on.show(BLACK)
            until(lambda: f.power == 0, "doesn't switch off")
            on.show(RED)
            until(lambda: f.power == 65535, "doesn't switch on again")
            on.off()
        until(lambda: f.hsbk == (1000, 2000, 30000, 3500), lambda: f"not as before: {f.hsbk}")
        no_mistakes(f)
    finally:
        f.close()


def test_lifx_strip_and_panels():
    f = fake.FakeLifx(zones=90)
    try:
        with On(lifx_entry(f)) as on:
            c = np.tile(np.array(RED, np.uint8), (90, 1))
            c[85] = (0, 0, 255)
            on.picture = c
            until(lambda: f.zone_colors[85] and near(f.zone_colors[85][:3], (43690, 65535, 65535), 40)
                  and near(f.zone_colors[89][:3], (0, 65535, 65535), 40), lambda: str(f.zone_colors[80:]))
            assert on.d.info.kind == "LED Strip" and on.d.placement["place"] == place.AROUND
        no_mistakes(f)
    finally:
        f.close()
    f = fake.FakeLifx(tiles=[(0.0, 0.0, 8, 8), (1.0, 0.0, 16, 8)])
    try:
        with On(lifx_entry(f)) as on:
            assert on.d.count == 64 + 128
            c = np.zeros((192, 3), np.uint8)
            c[0], c[64 + 16 * 5 + 3] = RED, (0, 255, 0)
            on.picture = c
            until(lambda: near(f.buffer.get((0, 0, 0)), (0, 65535, 65535, 4000), 40)
                  and near(f.buffer.get((1, 3, 5)), (21845, 65535, 65535, 4000), 40), lambda: str(list(f.buffer.items())[:3]))
            first, second = on.d.leds[0], on.d.leds[64]
            assert first.x < second.x and on.d.leds[0].y < on.d.leds[63].y, "panels are mirrored"
        no_mistakes(f)
    finally:
        f.close()


def test_wiz():
    wiz = module("wiz")
    f = fake.FakeWiz()
    wiz.PORT = f.port
    e = {"type": "wiz", "id": "wiz:a8bb50a4f94d", "name": "w", "address": ME, "color": True}
    try:
        with On(e) as on:
            on.show((204, 96, 0))                                # 80 % of (255, 120, 0)
            until(lambda: near([f.pilot.get(k, 0) for k in ("r", "g", "b", "dimming")], (255, 120, 0, 80)), lambda: str(f.pilot))
            on.show((5, 5, 0))                                   # darker than its dimmer can do
            until(lambda: f.pilot.get("dimming") == 10 and f.pilot["r"] == f.pilot["g"] == 50, lambda: str(f.pilot))
            on.show(BLACK)
            until(lambda: f.pilot == {"state": False}, "off")
            on.show(RED)
            until(lambda: f.pilot["state"], "on")
            on.off()
        until(lambda: f.pilot == {"state": True, "temp": 2700, "dimming": 42}, lambda: f"not as before: {f.pilot}")
        no_mistakes(f)
    finally:
        f.close()


def test_wiz_with_the_newest_firmware():
    from ulukun import secret
    wiz = module("wiz")
    key = "00112233445566778899aabbccddeeff"
    f = fake.FakeWiz(key)
    wiz.PORT = f.port
    e = {"type": "wiz", "id": "wiz:1", "name": "w", "address": ME, "color": True}
    try:
        with On(dict(e)) as on:
            on.show(RED)
            until(lambda: on.d.last_error and "udp_signing_key" in on.d.last_error, lambda: str(on.d.last_error))
        with On({**e, "key": secret.hide(key)}) as on:
            on.show(RED)
            until(lambda: f.pilot.get("r") == 255, "a signed message is refused")
    finally:
        f.close()


def test_yeelight():
    for music in (True, False):
        f = fake.FakeYeelight(music)
        e = {"type": "yeelight", "id": "yeelight:1", "name": "y", "address": ME, "port": f.tcp_port, "color": True}
        try:
            with On(e) as on:
                on.show((128, 60, 0))
                until(lambda: f.state["rgb"] == str(255 << 16 | 120 << 8) and f.state["bright"] == "50", lambda: str(f.state), 6)
                on.picture = lambda: np.array([[int(time.monotonic() * 300) % 256, 9, 9]], np.uint8)
                time.sleep(0.3)
                f.calls.clear()
                time.sleep(1.5)
                n = len([c for c in f.calls if c[1] == "set_scene"])
                assert (15 <= n <= 35) if music else n <= 2, f"music mode {music}: {n} commands in 1.5 s"
                on.show(BLACK)
                until(lambda: f.state["power"] == "off", "off", 3)
                on.show(RED)
                until(lambda: f.state["power"] == "on", "on", 3)
                on.off()
            until(lambda: f.state["color_mode"] == "2" and f.state["ct"] == "3500" and f.state["bright"] == "55", lambda: str(f.state))
            no_mistakes(f)
        finally:
            f.close()


def test_govee():
    govee = module("govee")
    s = fake.Udp(heard=lambda d, f: None)
    govee.MY_PORT = s.port
    s.close()
    f = fake.FakeGovee(govee.MY_PORT)
    govee.PORT = f.port
    e = {"type": "govee", "id": "govee:1", "name": "g", "address": ME, "sections": 1}
    try:
        with On(dict(e)) as on:
            on.show((204, 96, 0))
            until(lambda: f.state["color"] == {"r": 255, "g": 120, "b": 0} and f.state["brightness"] == 80, lambda: str(f.state))
            on.show(BLACK)
            until(lambda: f.state["onOff"] == 0, "off")
            on.show(RED)
            until(lambda: f.state["onOff"] == 1, "on")
            on.off()
        until(lambda: f.state == {"onOff": 1, "brightness": 33, "color": {"r": 1, "g": 2, "b": 3}, "colorTemInKelvin": 0},
              lambda: f"not as before: {f.state}")
        with On({**e, "sections": 4}) as on:
            on.show(RED, ORANGE, BLACK, (1, 2, 3))
            until(lambda: f.sections == [RED, ORANGE, BLACK, (1, 2, 3)], lambda: str(f.sections))
            assert f.state["brightness"] == 100
            on.off()
        until(lambda: not f.live, "live mode stays on")
        no_mistakes(f)
    finally:
        f.close()


def test_nanoleaf():
    n = module("nanoleaf")
    for model in ("NL42", "NL22"):
        f = fake.FakeNanoleaf(model)
        n.LIVE_PORT = f.port
        e = {"type": "nanoleaf", "id": "nanoleaf:1", "name": "n", "address": ME, "port": f.web_port}
        try:
            assert n.pair(e) is False, "got a key without the button"
            f.open = True
            assert n.pair(e) is True and e["name"] == "Shapes 1234" and f.TOKEN not in str(e), e
            with On(e) as on:
                ids = [p[0] for p in e["panels"]]
                assert ids == ([300, 41, 7] if model == "NL42" else [9, 3]), ids
                if model == "NL42":                              # two panels on top, one below the second
                    a, b, c = on.d.leds
                    assert a.x < b.x and abs(a.y - b.y) < 0.01 and c.y > b.y and abs(c.x - b.x) < 0.01, on.d.leds
                colors = [RED, ORANGE, (0, 0, 255)][:len(ids)]
                on.show(*colors)
                until(lambda: f.colors == dict(zip(ids, colors)), lambda: str(f.colors))
                assert f.on and f.bright == 100
                on.off()
            until(lambda: (f.on, f.bright, f.effect, f.live) == (False, 35, "Northern Lights", False), "not as before")
            no_mistakes(f)
        finally:
            f.close()


def test_twinkly():
    t = module("twinkly")
    for n, white, photo, first in ((400, False, False, False), (400, True, True, False), (105, False, False, True)):
        f = fake.FakeTwinkly(n, white, photo, first)
        t.LIVE_PORT, net.WEB_PORT = f.port, f.web_port
        try:
            with On({"type": "twinkly", "id": "twinkly:t", "name": "t", "address": ME, "count": n}) as on:
                until(lambda: on.d.last_error is None and not on.d.connecting or on.show(RED), "connects", 3)
                c = np.zeros((n, 3), np.uint8)
                c[0], c[n - 1] = (200, 100, 50), RED
                on.picture = c
                want = (50, 150, 50, 0) if white else (200, 100, 50)
                until(lambda: f.led(0) == want and f.led(n - 1) == ((0, *RED) if white else RED), lambda: str(f.led(0)))
                assert on.d.shape == ("map" if photo else "line")
                on.off()
            until(lambda: f.mode == "movie", "stays in live mode")
            no_mistakes(f, f.ears)
        finally:
            f.close()


def test_magic_home():
    m = module("magichome")
    for model in (0x33, 0x06, 0x25, 0xA2, 0xA3, 0x01):
        f = fake.FakeMagicHome(model)
        m.PORT = f.tcp_port
        try:
            with On({"type": "magichome", "id": f"magichome:{model}", "name": "m", "address": ME}) as on:
                on.show((200, 100, 0))
                until(lambda: f.rgb == (200, 100, 0) and f.on, lambda: f"{model:02x}: {f.rgb} {f.tcp_wrong} {on.d.last_error}", 8)
                on.show(BLACK)
                until(lambda: not f.on, f"{model:02x}: off")
                on.show(RED)
                until(lambda: f.on and f.rgb == RED, f"{model:02x}: on")
                on.off()
            until(lambda: not f.on and f.rgb == (9, 8, 7), lambda: f"{model:02x}: not as before: {f.on} {f.rgb}")
            assert f.stored == 0, "every color is written into the lamp's memory, which wears it out"
            no_mistakes(f)
        finally:
            f.close()


def test_elgato():
    for strip in (False, True):
        f = fake.FakeElgato(strip)
        e = {"type": "elgato", "id": "elgato:1", "name": "e", "address": ME, "port": f.web_port}
        before = dict(f.light)
        try:
            module("elgato").complete(Found("elgato", "1", "e", "", e))
            assert e["color"] is strip
            with On(e) as on:
                on.show((0, 0, 128))
                want = {"on": 1, "hue": 240.0, "saturation": 100.0, "brightness": 50} if strip else {"on": 1, "brightness": 50, "temperature": 143}
                until(lambda: f.light == want, lambda: str(f.light))
                on.show(BLACK)
                until(lambda: f.light["on"] == 0, "off")
                on.show(RED)
                until(lambda: f.light["on"] == 1, "on")
                on.off()
            until(lambda: f.light == before, lambda: f"not as before: {f.light}")
        finally:
            f.close()


def test_open_protocols():
    """DDP, sACN and Art-Net, byte by byte."""
    got = []
    box = fake.Udp(heard=lambda d, frm: got.append(d))
    real = dict(pixels.PORTS)
    pixels.PORTS.update(dict.fromkeys(pixels.PORTS, box.port))
    try:
        for protocol in pixels.PROTOCOLS:
            time.sleep(0.2)                                      # the last packets of the one before
            got.clear()
            e = pixels.entry_for(protocol, ME, 200, "GRB", 5)
            with On(e) as on:
                c = np.zeros((200, 3), np.uint8)
                c[0], c[199] = (1, 2, 3), (4, 5, 6)
                on.picture = c
                until(lambda: len(got) >= 2, "nothing came")
                time.sleep(0.1)
            a = got[0]
            if protocol == "DDP":
                assert a[0] == 0x41 and 1 <= a[1] & 15 and a[2:4] == b"\x0b\x01" and a[4:8] == bytes(4) and a[8:10] == (600).to_bytes(2, "big")
                assert a[10:13] == b"\x02\x01\x03" and a[-3:] == b"\x05\x04\x06" and len(a) == 610
            elif protocol == "Art-Net":
                assert a[:12] == b"Art-Net\0\x00\x50\x00\x0e" and a[14:16] == b"\x05\0" and a[16:18] == (510).to_bytes(2, "big")
                assert a[18:21] == b"\x02\x01\x03" and got[1][14:16] == b"\x06\0" and got[1][16:18] == (90).to_bytes(2, "big")
            else:
                assert a[:16] == b"\0\x10\0\0ASC-E1.17\0\0\0" and len(a) == 126 + 510
                for at, size in ((16, 620), (38, 598), (115, 521)):                     # root, frame and data layer
                    assert int.from_bytes(a[at:at + 2], "big") == 0x7000 | size, (at, a[at:at + 2].hex())
                assert a[18:22] == b"\0\0\0\x04" and a[40:44] == b"\0\0\0\x02" and a[44:51] == b"Ulukun\0" and a[108] == 100
                assert a[113:115] == b"\0\x05" and a[117:126] == b"\x02\xa1\0\0\0\x01\x01\xff\0" and a[126:129] == b"\x02\x01\x03"
                assert got[1][113:115] == b"\0\x06" and got[1][-3:] == b"\x05\x04\x06"
    finally:
        pixels.PORTS.update(real)
        box.close()


# ---- hubs -----------------------------------------------------------------------------------------------------------
def hue_hub(f) -> dict:
    hue = module("hue")
    hub = {"type": "hue", "id": "hue:0017885a1b2c3d4e", "name": "Philips Hue Bridge", "address": ME, "port": f.web_port,
           "live_port": f.dtls.port, "model": "BSB002"}
    f.button = True
    assert hue.pair(hub)
    f.button = False
    return hub


def test_hue_connecting():
    hue = module("hue")
    f = hubs.FakeHue()
    try:
        hub = {"type": "hue", "id": "hue:x", "address": ME, "port": f.web_port}
        assert hue.pair(hub) is False, "got a key without the button"
        f.button = True
        assert hue.pair(hub) and hub["app"] == "app-1234"
        assert "user-key" not in str(hub) and f.client_key.hex() not in str(hub).lower(), "the key is stored in plain text"
        rows = {x.name: x for x in hue.lights(hub)}
        assert {k: (v.where, v.entry["count"], v.entry["color"], v.entry["live"]) for k, v in rows.items()} == {
            "Play left": ("Living room", 1, True, "E1"), "Signe": ("Living room", 3, True, "E2"), "Hall": ("no room", 1, False, "")}
        assert [b["number"] for b in hue.switches(hub)] == [1, 2, 3, 4] and hue.switches(hub)[0]["device"] == "Dimmer switch"
    finally:
        f.close()
    g = hubs.FakeHue()                                           # another device takes over the bridge's address
    try:
        g.keys.add("user-key")
        try:
            hue.lights({**hub, "port": g.web_port})
            raise AssertionError("the key was sent to a stranger")
        except OSError as e:
            assert "certificate" in str(e)
        assert not g.requests, f"asked the stranger: {g.requests}"
    finally:
        g.close()


def hue_on(f, hub, name, **cfg) -> On:
    e = next(x.entry for x in module("hue").lights(hub) if x.name == name)
    return On(e, {"hubs": {hub["id"]: hub}, **cfg})


def test_hue_steady_light():
    f = hubs.FakeHue()
    try:
        hub = hue_hub(f)
        with hue_on(f, hub, "Play left") as a, hue_on(f, hub, "Signe") as b, hue_on(f, hub, "Hall") as c:
            a.show(ORANGE)
            b.show(RED, (0, 255, 0), (0, 0, 255))
            c.show((255, 120, 60))
            x, y = to_xy(ORANGE)
            until(lambda: near(list(f.lights["L1"]["color"]["xy"].values()), (x, y), 0.001), lambda: str(f.lights["L1"]))
            until(lambda: len(f.lights["L2"].get("shown_gradient", [])) == 5, lambda: str(f.lights["L2"]))
            first, last = (f.lights["L2"]["shown_gradient"][k]["color"]["xy"] for k in (0, 4))
            assert near(list(first.values()), to_xy(RED), 0.001) and near(list(last.values()), to_xy((0, 0, 255)), 0.001)
            until(lambda: f.lights["L3"]["dimming"]["brightness"] == 100 and 153 <= f.lights["L3"]["color_temperature"]["mirek"] <= 454, "white lamp")
            assert f.live_on is None and not f.dtls.got, "a steady light doesn't need live mode"
            n = len(f.puts)
            time.sleep(0.8)
            assert len(f.puts) == n, "a lamp that doesn't change is sent commands, so the Hue app can't use it"
            a.show((56, 26, 0))                                  # 22 % of the light is felt as about half
            until(lambda: 48 < f.lights["L1"]["dimming"]["brightness"] < 52, lambda: str(f.lights["L1"]["dimming"]))
            a.show(BLACK)
            until(lambda: f.lights["L1"]["on"]["on"] is False, "off")
            a.show(RED)
            until(lambda: f.lights["L1"]["on"]["on"] is True, "on")
            a.off()
            b.off("dark")
            c.off("keep")
        assert f.lights["L1"]["dimming"]["brightness"] == 44.0 and f.lights["L1"]["color"]["xy"] == {"x": 0.4573, "y": 0.41}, "not as before"
        assert f.lights["L2"]["on"]["on"] is False and f.lights["L3"]["dimming"]["brightness"] == 100
        no_mistakes(f)
    finally:
        f.close()


def test_hue_live_light():
    hue = module("hue")
    f = hubs.FakeHue()
    quiet, hue.QUIET_AFTER = hue.QUIET_AFTER, 0.6
    try:
        hub = hue_hub(f)
        with hue_on(f, hub, "Play left") as a, hue_on(f, hub, "Signe", places={f"{hub['id']}:L2": {"place": place.LEFT}}) as b:
            a.show(RED)
            b.show(RED)
            until(lambda: a.d.frames_sent and b.d.frames_sent, "connects")
            t0 = time.monotonic()
            a.picture = lambda: np.array([[255, int((time.monotonic() - t0) * 200) % 256, 0]], np.uint8)
            b.show((0, 0, 255), (0, 255, 0), (255, 0, 0))
            until(lambda: f.live_on, "moving colors don't start live mode")
            until(lambda: len(f.frames()) > 30, "no live colors")
            time.sleep(1.0)
            rows = f.frames()
            per_second = len([1 for at, _r in rows if at > rows[-1][0] - 1])
            assert 35 <= per_second <= 55, f"{per_second} pictures a second"
            area = f.areas[f.live_on]
            assert area["metadata"]["name"] == "Ulukun"
            of = {c["channel_id"]: (c["members"][0]["service"]["rid"], c["members"][0]["index"]) for c in area["channels"]}
            last = rows[-1][1]
            for channel, (rid, index) in of.items():
                if rid == "E2":                                  # the lamp with three parts
                    want = to_xy([(0, 0, 255), (0, 255, 0), (255, 0, 0)][index])
                    assert near(last[channel][:2], want, 0.001) and last[channel][2] > 0.99, (index, last[channel])
            before = len(f.puts)
            a.show(ORANGE)                                       # stands still again
            until(lambda: f.live_on is None, "live mode never ends, so the Hue app and switches can't be used", 5)
            x, y = to_xy(ORANGE)
            until(lambda: near(list(f.lights["L1"]["color"]["xy"].values()), (x, y), 0.001) and "shown_gradient" in f.lights["L2"],
                  lambda: f"the lamps fell back to their old light: {f.lights['L1']['color']}")
            assert len(f.puts) - before <= 6
            a.picture = lambda: np.array([[255, int((time.monotonic() - t0) * 200) % 256, 0]], np.uint8)
            until(lambda: f.live_on, "doesn't go live a second time")
            assert len(f.areas) == 1, "a new area every time"
            a.off()
            b.off()
        assert f.live_on is None and f.lights["L1"]["dimming"]["brightness"] == 44.0, "not as before"
        no_mistakes(f, f.dtls)
    finally:
        hue.QUIET_AFTER = quiet
        f.close()


def test_hue_without_live_light():
    """Another app is using live mode: slower, but it works."""
    f = hubs.FakeHue()
    f.busy = True
    try:
        hub = hue_hub(f)
        with hue_on(f, hub, "Play left") as a:
            t0 = time.monotonic()
            a.picture = lambda: np.array([[255, int((time.monotonic() - t0) * 200) % 256, 0]], np.uint8)
            until(lambda: len(f.puts) >= 8, "no colors at all")
            n, t = len(f.puts), time.monotonic()
            time.sleep(1.5)
            assert 3 <= (len(f.puts) - n) / (time.monotonic() - t) <= 12, "the bridge takes about 10 changes a second"
            assert a.d.last_error is None
    finally:
        f.close()


def test_hue_problems_are_explained():
    f = hubs.FakeHue()
    try:
        hub = hue_hub(f)
        with hue_on(f, hub, "Play left") as a:
            a.show(RED)
            until(lambda: f.puts, "works")
            f.keys.clear()                                       # removed from the list of apps
            until(lambda: a.d.last_error and "Connect it again" in a.d.last_error, lambda: str(a.d.last_error), 14)
    finally:
        f.close()


def test_hue_switches():
    hue = module("hue")
    f = hubs.FakeHue()
    try:
        hub = hue_hub(f)
        hub["buttons"] = {"B1": "toggle"}
        with hue_on(f, hub, "Play left") as a:
            a.show(RED)
            until(lambda: f.puts, "works")
            f.events.append([{"type": "update", "data": [
                {"type": "light", "id": "L1", "on": {"on": True}},
                {"type": "button", "id": "B1", "button": {"last_event": "initial_press", "button_report": {"event": "initial_press"}}}]}])
            assert hue.PRESSES.get(timeout=4) == (hub["id"], "B1", "initial_press")
            f.events.append([{"type": "add", "data": [{"type": "button", "id": "B2"}]}])
            time.sleep(0.2)
            assert hue.PRESSES.empty()
    finally:
        f.close()


def test_home_assistant():
    from ulukun import secret
    hass = module("hass")
    f = hubs.FakeHass()
    try:
        assert hass.hub_at("homeassistant.local")["url"] == "http://homeassistant.local:8123"
        hub = {**hass.hub_at(f"http://{ME}:{f.web_port}/"), "key": secret.hide("wrong")}
        try:
            hass.pair(hub)
            raise AssertionError("a wrong token is accepted")
        except OSError as e:
            assert "token" in str(e)
        hub["key"] = secret.hide(f.TOKEN)
        assert hass.pair(hub) and f.TOKEN not in str(hub)
        rows = {x.name: x.entry for x in hass.lights(hub)}
        assert set(rows) == {"Sofa", "Hall"} and rows["Sofa"]["color"] and not rows["Hall"]["dim"]
        cfg = {"hubs": {hub["id"]: hub}}
        with On(rows["Sofa"], cfg) as a, On(rows["Hall"], cfg) as b:
            a.show((128, 60, 0))
            b.show(RED)
            until(lambda: f.states["light.sofa"]["attributes"]["rgb_color"] == [255, 120, 0]
                  and f.states["light.sofa"]["attributes"]["brightness"] == 128, lambda: str(f.calls))
            until(lambda: f.states["light.hall"]["state"] == "on", "a lamp without colors")
            n = len(f.calls)
            time.sleep(0.7)
            assert len(f.calls) == n, "sends although nothing changes"
            a.show(BLACK)
            until(lambda: f.states["light.sofa"]["state"] == "off", "off")
            a.show(RED)
            until(lambda: f.states["light.sofa"]["state"] == "on", "on")
            a.off()
            b.off()
        assert f.states["light.sofa"]["attributes"]["rgb_color"] == [255, 1, 2] and f.states["light.hall"]["state"] == "off", "not as before"
    finally:
        f.close()


def test_openrgb():
    o = module("openrgb")
    f = hubs.FakeOpenRgb()
    try:
        hub = o.hub_at(ME, f.port)
        rows = o.lights(hub)
        assert [(x.name, x.where, x.note) for x in rows] == [("Fan", "Cooler", "4 LEDs"), ("Fan", "Cooler", "4 LEDs"), ("Board", "Keyboard", "7 LEDs")]
        assert len({x.id for x in rows}) == 3, "two equal fans can't be told apart"
        pts = rows[2].entry["points"]
        assert pts[0] == [0.1667, 0.125] and pts[3] == [0.1667, 0.375] and pts[4] == [0.8333, 0.375] and pts[5] == [0.25, 0.75], pts
        with On(rows[1].entry, {"hubs": {hub["id"]: hub}}) as a:
            a.show(RED, ORANGE, BLACK, (1, 2, 3))
            until(lambda: f.colors.get(1) == [RED, ORANGE, BLACK, (1, 2, 3)], lambda: f"{f.colors} {f.tcp_wrong}")
            assert 0 not in f.colors and f.names[0] == b"Ulukun\0"
            f.devices.insert(0, ("Mouse", 6, [hubs.Zone("Logo", 1, None)]))
            f.colors.clear()
            f.custom.clear()
            f.list_changed()                                     # now it has another number
            until(lambda: 2 in f.colors, lambda: f"after a change of the list: {f.colors}", 6)
            assert 1 not in f.colors and 0 not in f.colors, "colors went to the wrong device"
        no_mistakes(f)
    finally:
        f.close()
    try:
        o.pair(hub)
        raise AssertionError
    except OSError as e:
        assert "SDK Server" in str(e)


# ---- Bluetooth --------------------------------------------------------------------------------------------------------
class FakeLamp:
    """Takes the place of bleak's client and of the lamp behind it."""

    def __init__(self, chars: dict, state: bytes = b"") -> None:
        self.chars, self.state, self.written, self.con = chars, state, [], False
        self.services = SimpleNamespace(get_characteristic=lambda u: SimpleNamespace(properties=self.chars[u]) if u in self.chars else None)
        self.in_range, self.paired = True, None

    async def connect(self):
        await asyncio.sleep(0.01)
        self.con = True

    async def disconnect(self):
        self.con = False

    async def read_gatt_char(self, char):
        return self.state

    async def write_gatt_char(self, char, data, response=None):
        await asyncio.sleep(0.005)
        assert char in self.chars, char
        if not self.con:
            raise OSError("not connected")
        self.written.append((time.monotonic(), char, bytes(data), response))

    def last(self) -> str:
        return self.written[-1][2].hex() if self.written else ""


def with_lamp(lamp):
    async def find(address):
        return address if lamp.in_range else None

    def client(device, gone, pair):
        lamp.gone, lamp.paired = gone, pair
        return lamp
    bluetooth._find, bluetooth._client = find, client


def test_bluetooth_hue_lamp():
    before = "010101" + "0201fe" + "0302ffff" + "04048a759c69" + "0502040006" + "0100"
    lamp = FakeLamp({bluetooth.HUE: ["read", "write"]}, bytes.fromhex("0101010201fe0302ffff04048a759c69"))
    with_lamp(lamp)
    with On({"type": "bluetooth", "id": "bt:1", "name": "Hue Play", "address": "1", "language": "hue"}) as on:
        on.show(RED)
        until(lambda: lamp.written, lambda: str(on.d.last_error))
        assert lamp.paired is True, "Hue lamps only listen after pairing"
        parts = bluetooth.hue_parts(lamp.written[-1][2])
        x, y = (int.from_bytes(parts[4][k:k + 2], "little") / 65535 for k in (0, 2))
        assert parts[1] == b"\1" and parts[2] == b"\xfe" and near((x, y), to_xy(RED), 0.001) and lamp.written[-1][3] is True
        n = len(lamp.written)
        time.sleep(0.4)
        assert len(lamp.written) == n, "sends although nothing changes"
        on.picture = lambda: np.array([[255, int(time.monotonic() * 300) % 256, 0]], np.uint8)
        lamp.written.clear()
        time.sleep(1)
        assert 5 <= len(lamp.written) <= 10, f"{len(lamp.written)} messages a second"
        on.show(BLACK)
        until(lambda: lamp.last() == "010100", lamp.last)
        on.show(RED)
        until(lambda: lamp.last().startswith("010101"), lamp.last)
        on.off()
    assert lamp.last() == "0101010201fe04048a759c69", f"not as before: {lamp.last()}"
    assert not lamp.con, "stays connected, so no phone can use the lamp"
    assert before


def test_bluetooth_hue_lamp_with_several_colors():
    lamp = FakeLamp({bluetooth.HUE: ["read", "write"]}, bytes.fromhex("01010102017f090401000000"))
    with_lamp(lamp)
    with On({"type": "bluetooth", "id": "bt:1", "name": "Signe", "address": "1", "language": "hue"}) as on:
        on.show(RED)
        until(lambda: on.d.count == 5, "its five colors aren't noticed")
        on.show(RED, RED, RED, RED, (0, 0, 255))

        def last_is_blue() -> bool:                              # the first message may still show the picture before
            g = bluetooth.hue_parts(lamp.written[-1][2]).get(9) if lamp.written else None
            if not g:
                return False
            assert g[0] == len(g) - 1 == 4 + 15 and g[1] >> 4 == 5
            b = g[5 + 12:]
            x, y = (b[0] | (b[1] & 15) << 8) / 4095 * 0.7347, (b[1] >> 4 | b[2] << 4) / 4095 * 0.8264
            return near((x, y), to_xy((0, 0, 255)), 0.001)
        until(last_is_blue, lamp.last)


def test_bluetooth_strips():
    for key, lang in bluetooth.LANGUAGES.items():
        if key == "hue":
            continue
        chars = {lang.char: ["write-without-response"], bluetooth._uuid("ffe2"): ["write"]}
        lamp = FakeLamp(chars)
        with_lamp(lamp)
        with On({"type": "bluetooth", "id": "bt:2", "name": "x", "address": "2", "language": key}) as on:
            on.show((200, 100, 50))
            want = lang.color(200, 100, 50)
            until(lambda: any(w[2] == want for w in lamp.written), lambda: f"{key}: {on.d.last_error} {lamp.last()}")
            assert lamp.paired is False and any(w[2] == lang.on for w in lamp.written), key
            on.show(BLACK)
            until(lambda: any(w[2] == lang.off for w in lamp.written), f"{key}: off")
            if lang.again:
                n = len([w for w in lamp.written if w[2] == lang.again[1]])
                until(lambda: len([w for w in lamp.written if w[2] == lang.again[1]]) > n, f"{key}: no sign of life", 3)


def test_bluetooth_lamp_out_of_range():
    lamp = FakeLamp({bluetooth.FFF3: ["write"]})
    with_lamp(lamp)
    with On({"type": "bluetooth", "id": "bt:3", "name": "x", "address": "3", "language": "elk"}) as on:
        on.show(RED)
        until(lambda: lamp.written, "works")
        lamp.in_range = lamp.con = False
        lamp.gone(lamp)                                          # carried out of the room
        until(lambda: on.d.last_error and "range" in on.d.last_error, lambda: str(on.d.last_error))
        lamp.in_range = True
        lamp.written.clear()
        until(lambda: lamp.written and on.d.last_error is None, "doesn't come back", 6)


def test_bluetooth_search_and_trial():
    adv = [("Hue Play 3", [bluetooth.HUE_SERVICE], -60), ("ELK-BLEDOM", [], -50), ("JBL GO 2", [], -40), ("Wonder LED", [], -70), ("", [], -30),
           ("", [bluetooth.HUE_SERVICE], -80)]

    class Scanner:
        def __init__(self, heard): self.heard = heard

        async def __aenter__(self):
            for _ in range(2):
                for i, (name, services, rssi) in enumerate(adv):
                    self.heard(SimpleNamespace(address=f"AA:{i}", name=None),
                               SimpleNamespace(local_name=name or None, service_uuids=services, rssi=rssi))

        async def __aexit__(self, *a): ...
    real, bluetooth._scanner = bluetooth._scanner, Scanner
    hits: list[Found] = []
    try:
        bluetooth.search(hits.append, 0.3, threading.Event())
    finally:
        bluetooth._scanner = real
    assert [(f.name, f.step, f.strength, f.entry["language"]) for f in hits] == [
        ("Hue Play 3", "pair", -60, "hue"), ("ELK-BLEDOM", "", -50, "elk"), ("Wonder LED", "try", -70, ""), ("Philips Hue lamp", "pair", -80, "hue")], hits
    lamp = FakeLamp({bluetooth.FFE1: ["write"]})
    with_lamp(lamp)
    t = bluetooth.Trial("AA:3")
    langs = t.connect()
    assert "jacky" in langs and "sp110e" in langs and "elk" not in langs and "hue" not in langs
    t.show("leddmx")
    sent = [w[2] for w in lamp.written]
    lang = bluetooth.LANGUAGES["leddmx"]
    at = [sent.index(lang.color(*c)) for c in ((255, 0, 0), (0, 255, 0), (0, 0, 255))]
    assert at == sorted(at)
    t.close()
    assert not lamp.con


# ---- USB ----------------------------------------------------------------------------------------------------------------
# what a real keyboard says about its messages (a five-zone gaming keyboard, read on 2026-12-17)
DESCRIPTOR = bytes.fromhex(
    "05590901a1010902a10285010903150027ffff000075109501b10309040905090609070908150027ffffff7f75209505b103c00920a10285020921150027"
    "ffff000075109501b102c00922a10285030921150027ffff000075109501b10209230924092509270926150027ffffff7f75209505b10209280929092a09"
    "2b092c092d150026ff0075089506b102c00950a1028504090309551500250875089502b1020921150027ffff000075109508b10209510952095309540951"
    "095209530954095109520953095409510952095309540951095209530954095109520953095409510952095309540951095209530954150026ff00750895"
    "20b102c00960a102850509551500250875089501b10209610962150027ffff000075109502b1020951095209530954150026ff0075089504b102c00970a1"
    "02850609711500250175089501b102c08507050a090115002501750895018102c0")


class FakeHid:
    """Five lamps that follow the LampArray standard, strictly."""

    def __init__(self) -> None:
        self.own, self.asked, self.colors, self.waiting, self.pictures = True, None, {}, {}, 0

    def open_path(self, p): ...
    def close(self): ...
    def get_report_descriptor(self): return list(DESCRIPTOR)

    def get_feature_report(self, report, size):
        if report == 1:
            d = (5).to_bytes(2, "little") + b"".join(v.to_bytes(4, "little") for v in (452000, 218000, 33000, 1, 33333))
        else:
            assert report == 3 and self.asked is not None
            rows = (60711, 106683, 0, 10000, 2)
            d = self.asked.to_bytes(2, "little") + b"".join(v.to_bytes(4, "little") for v in (rows[0] + 90000 * self.asked, *rows[1:]))
            d += bytes((255, 255, 255, 1, 1, 0))
        assert size == len(d) + 1
        return [report, *d]

    def send_feature_report(self, b):
        report, d = b[0], b[1:]
        if report == 2:
            assert len(d) == 2
            self.asked = int.from_bytes(d, "little")
        elif report == 6:
            assert len(d) == 1
            self.own = bool(d[0])
        elif report == 5:
            assert len(d) == 9 and d[0] == 1 and d[8] == 1, "intensity above the maximum: the keyboard ignores it"
            first, last = int.from_bytes(d[1:3], "little"), int.from_bytes(d[3:5], "little")
            self.colors = {k: tuple(d[5:8]) for k in range(first, last + 1)}
            self.pictures += 1
        else:
            assert report == 4 and len(d) == 50 and 1 <= d[0] <= 8
            for k in range(d[0]):
                lamp = int.from_bytes(d[2 + 2 * k:4 + 2 * k], "little")
                assert lamp < 5 and d[18 + 4 * k + 3] == 1, "intensity above the maximum: the keyboard ignores it"
                self.waiting[lamp] = tuple(d[18 + 4 * k:21 + 4 * k])
            if d[1]:
                self.colors, self.waiting = {**self.colors, **self.waiting}, {}
                self.pictures += 1
        return len(b)


def test_dynamic_lighting_devices():
    hw = FakeHid()
    real = lamparray.hid
    row = {"vendor_id": 0x1234, "product_id": 1, "usage_page": 0x59, "usage": 1, "path": b"x", "serial_number": "S", "product_string": "Keys"}
    g213 = {**row, "vendor_id": 0x046D, "product_id": 0xC336}     # Ulukun drives this one directly
    lamparray.hid = SimpleNamespace(device=lambda: hw, enumerate=lambda: [g213, row, {**row, "usage_page": 1}])
    try:
        hits: list[Found] = []
        lamparray.search(hits.append, 1, None)
        assert [f.id for f in hits] == ["lamparray:1234:0001:S"], hits
        with On(hits[0].entry) as on:
            on.show(RED)
            until(lambda: hw.colors == {k: RED for k in range(5)}, lambda: f"{hw.colors} {on.d.last_error}")
            assert not hw.own and on.d.info.kind == "Keyboard" and len(on.d.leds) == 5
            assert [round(led.x, 2) for led in on.d.leds] == sorted(round(led.x, 2) for led in on.d.leds) and on.d.leds[0].x < 0.3
            on.show(RED, ORANGE, BLACK, (1, 2, 3), (9, 9, 9))
            until(lambda: hw.colors == dict(enumerate([RED, ORANGE, BLACK, (1, 2, 3), (9, 9, 9)])), lambda: str(hw.colors))
            on.off()
        assert hw.own, "the keyboard doesn't get its own effect back"
    finally:
        lamparray.hid = real


def test_usb_boards():
    sent = []

    class Port:
        def write(self, b): sent.append(bytes(b))
        def reset_input_buffer(self): ...
        def close(self): ...
    for protocol, head, tail in (("Adalight", b"Ada" + bytes((1, 43, 1 ^ 43 ^ 0x55)), b""), ("TPM2", b"\xc9\xda\x03\x84", b"\x36")):
        d = usbleds.open(usbleds.entry_for("1A86:7523:1", protocol, 300, 1000000, "GRB"), {})
        assert 20 < d.MAX_FPS <= 60
        d._ser = Port()
        c = np.zeros((300, 3), np.uint8)
        c[0], c[-1] = (1, 2, 3), (4, 5, 6)
        d._write(c)
        assert sent[-1] == head + b"\2\1\3" + bytes(894) + b"\5\4\6" + tail, sent[-1][:9].hex()


# ---- places and the engine -----------------------------------------------------------------------------------------------
def test_places():
    P = place
    for where, side, x in ((P.LEFT, "left", 0), (P.RIGHT, "right", 1), (P.ABOVE, "top", 0.5), (P.BELOW, "bottom", 0.5), (P.ROOM, "whole", 0.5)):
        (led,) = P.make_leds("point", 1, P.clean_placement({"place": where}, "point", 1))
        assert (led.side, led.sx) == (side, x), where
    up = P.make_leds("line", 5, P.clean_placement({"place": P.LEFT, "runs": P.UP}, "line", 5))
    down = P.make_leds("line", 5, P.clean_placement({"place": P.LEFT, "runs": P.DOWN}, "line", 5))
    assert up[0].sy > up[4].sy and down[0].sy < down[4].sy and {led.side for led in up} == {"left"}
    bar = P.make_leds("line", 5, P.clean_placement({"place": P.ABOVE}, "line", 5))
    assert bar[0].sx < bar[4].sx and bar[0].side == "top"
    assert P.clean_placement({}, "line", 100, "LED Strip")["place"] == P.AROUND and sum(P.guess_layout(100).values()) == 100
    assert P.clean_placement({"place": P.AROUND}, "point", 1)["place"] == P.ROOM
    for bad in (None, {"place": 3, "runs": [], "left": "x"}, {"place": P.AROUND, "left": 0, "top": 0, "right": 0, "bottom": 0}):
        for shape, n in (("point", 1), ("line", 3), ("line", 60), ("map", 2)):
            assert P.make_leds(shape, n, P.clean_placement(bad, shape, n), [(0.1, 0.1), (0.9, 0.9)]), (bad, shape)
    pts = P.normalize([(0, 0), (200, 0), (200, 100)])
    assert all(0 < v < 1 for p in pts for v in p) and abs((pts[1][0] - pts[0][0]) - 2 * (pts[2][1] - pts[1][1])) < 1e-6


def test_lamps_copy_their_side_of_the_screen():
    from ulukun.screen import ScreenSampler
    sc = ScreenSampler()
    sc.auto_crop = False
    pic = np.zeros((1080, 1920, 3), np.uint8)
    pic[:, :300], pic[:, -300:], pic[:150] = (255, 0, 0), (0, 0, 255), (0, 255, 0)
    sc._process(pic)

    def seen(where, shape="point", n=1, **more):
        leds = place.make_leds(shape, n, place.clean_placement({"place": where, **more}, shape, n))
        return sc.sample(leds, 0.1, 1.0, 0.6)
    assert np.argmax(seen(place.LEFT)[0]) == 0 and np.argmax(seen(place.RIGHT)[0]) == 2 and np.argmax(seen(place.ABOVE)[0]) == 1
    assert seen(place.BELOW)[0].max() < 0.3
    room = seen(place.ROOM)[0]
    assert (room > 0.02).all(), f"a lamp in the room should get a bit of everything: {room}"
    low, high = seen(place.LEFT, "line", 5)[[0, 4]]               # the top left corner is green
    assert low[1] < 0.05 < high[1], (low, high)


def engine_with(*entries, **cfg):
    import tempfile

    from ulukun import config
    config.PATH = Path(tempfile.mkdtemp()) / "config.json"
    from ulukun import engine as eng_mod
    real = eng_mod.discover
    eng = eng_mod.Engine()
    eng.cfg.update(lights=list(entries), **cfg)
    eng_mod.discover = lambda c, have=None: ([open_light(e, c) for e in c["lights"]], [])
    eng.scan()
    eng_mod.discover = real
    return eng


def test_engine_uses_added_lights():
    from ulukun import config, modes
    w, f = fake.FakeWled(24), fake.FakeLifx()
    net.WEB_PORT = w.web_port
    e = {"type": "wled", "id": "wled:1", "name": "Desk", "address": ME, "count": 24, "port": w.port}
    eng = engine_with(e)
    eng.start()
    try:
        modes.apply_mode(eng, "day")
        until(lambda: near(w.leds[0], (255, 113, 0), 6), lambda: str(w.leds[0]))
        lamp = eng.add_light(lifx_entry(f))
        assert eng.effect_name_for(lamp.info.key) == "Solid Color" and eng.mode_for(lamp.info.key) == "day", "a new lamp doesn't join in"
        until(lambda: f.hsbk[2] > 65000 and near(f.hsbk[:1], (5140,), 80), lambda: str(f.hsbk))
        modes.adjust(eng, "day", "lamps.level", 0.5)
        until(lambda: near(f.hsbk[2:3], (32768,), 400) and w.leds[0][0] == 255, lambda: f"lamp brightness: {f.hsbk}")
        assert eng.set_place("lifx:d073d5001122", place=place.LEFT)["place"] == place.LEFT and lamp.leds[0].side == "left"
        saved = config.load()
        assert [x["id"] for x in saved["lights"]] == ["wled:1", "lifx:d073d5001122"] and saved["places"]["lifx:d073d5001122"]["place"] == place.LEFT
        eng.blink("wled:1", 1.2)
        until(lambda: w.leds[0] == BLACK, "doesn't blink")
        until(lambda: near(w.leds[0], (255, 113, 0), 6), "never stops blinking")
        eng.remove_light("lifx:d073d5001122")
        until(lambda: f.hsbk == (1000, 2000, 30000, 3500), "a removed lamp isn't put back")
        assert eng.keys() == ["wled:1"] and "lifx:d073d5001122" not in eng.cfg["assign"] and "before" not in str(config.load()["lights"][1:])
    finally:
        eng.stop()
        w.close()
        f.close()


def test_rescan_leaves_working_lights_alone():
    w = fake.FakeWled(5)
    net.WEB_PORT = w.web_port
    from ulukun import engine as eng_mod
    from ulukun.devices import discover as real
    eng = engine_with({"type": "wled", "id": "wled:1", "name": "Desk", "address": ME, "count": 5, "port": w.port},
                      enable_g213=False, enable_ite8291=False)
    eng_mod.discover = lambda c, have=None: real({**c, "serial_ports": {"other": []}}, have)
    ports, serial = family.family("usbleds").list_ports.comports, __import__("ulukun.devices.serial_strip", fromlist=["x"])
    serial.list_ports.comports = lambda: []
    eng.start()
    try:
        eng.assign("wled:1", "Solid Color", {"color1": "#ff0000"})
        until(lambda: w.leds[0][0] == 255, "colors")
        d, n = eng.devices[0], len(w.requests)
        t = time.monotonic()
        eng.scan()
        assert eng.devices == [d] and d.last_error is None and time.monotonic() - t < 0.5, "everything is connected again"
        w.alive = False
        d.ASK_EVERY, d.REOPEN_EVERY, d.REOPEN_SLOWEST = 0.1, 60, 60                       # would wait a minute now
        d._quiet.set()
        d._gone = "gone"
        until(lambda: d.last_error, "a missing light isn't reported")
        w.alive = True
        time.sleep(0.2)
        assert d.last_error
        eng.scan()
        until(lambda: d.last_error is None, "Rescan doesn't try again", 8)
        assert len(w.requests) > n
    finally:
        eng_mod.discover, serial.list_ports.comports = real, ports
        eng.stop()
        w.close()


def test_closing_puts_lamps_back():
    for how, want in (("restore", (1000, 2000, 30000)), ("dark", None), ("keep", (0, 65535, 65535))):
        f = fake.FakeLifx()
        eng = engine_with(lifx_entry(f), lamps_on_quit=how)
        eng.start()
        try:
            eng.assign("lifx:d073d5001122", "Solid Color", {"color1": "#ff0000"})
            until(lambda: near(f.hsbk[:3], (0, 65535, 65535), 40), lambda: str(f.hsbk))
        finally:
            eng.stop()
        time.sleep(0.2)
        assert (f.power == 0) if want is None else near(f.hsbk[:3], want, 40) and f.power, (how, f.hsbk, f.power)
        assert "before" not in eng.cfg["lights"][0]
        f.close()


def test_lamps_switched_off_here_stay_alone_when_closing():
    for what in ("power", "enabled"):
        f = fake.FakeLifx()
        eng = engine_with(lifx_entry(f))
        eng.start()
        try:
            eng.assign("lifx:d073d5001122", "Solid Color", {"color1": "#ff0000"})
            until(lambda: near(f.hsbk[:3], (0, 65535, 65535), 40), lambda: str(f.hsbk))
            if what == "power":
                eng.cfg["power"] = False
            else:
                eng.cfg["device_enabled"]["lifx:d073d5001122"] = False
            until(lambda: f.power == 0, "off")
            f.hsbk, f.power = (5, 6, 7, 8), 65535                # the user switches it on with the lamp's own app
            time.sleep(0.5)
            assert f.power == 65535, "Ulukun fights with the lamp's own app"
        finally:
            eng.stop()
        time.sleep(0.2)
        assert (f.hsbk, f.power) == ((5, 6, 7, 8), 65535), f"{what}: closing Ulukun changes a lamp it wasn't using"
        f.close()


def test_a_dead_light_never_holds_up_the_others():
    f = fake.FakeLifx()
    dead = {"type": "wled", "id": "wled:dead", "name": "Gone", "address": "127.0.0.99", "count": 10, "port": 9}
    broken = {"type": "from the future", "id": "x", "name": "New thing"}
    t = time.monotonic()
    from ulukun.devices import discover
    devices, problems = discover({"lights": [broken, dead], "places": {}, "hubs": {}, "enable_g213": False, "enable_ite8291": False,
                                  "serial_ports": {"other": []}})
    assert [d.info.key for d in devices if d.info.key.startswith("wled")] == ["wled:dead"] and any("New thing" in p for p in problems), problems
    net.WEB_PORT = 9
    eng = engine_with(dead, lifx_entry(f))
    assert time.monotonic() - t < 6
    eng.start()
    try:
        for k in eng.keys():
            eng.assign(k, "Solid Color", {"color1": "#ff0000"})
        until(lambda: near(f.hsbk[:3], (0, 65535, 65535), 40), lambda: str(f.hsbk), 2)
    finally:
        t = time.monotonic()
        eng.stop()
        assert time.monotonic() - t < 5.5, "Ulukun can't close because of a missing light"
        f.close()


def test_colors_for_lamps():
    assert near(to_xy((255, 255, 255)), (0.3127, 0.329), 0.001) and near(to_xy((255, 0, 0)), (0.64, 0.33), 0.001)
    assert near(to_xy((10, 0, 0)), to_xy((255, 0, 0)), 1e-6), "a darker red is another red"
    from ulukun.devices.lifx import hsbk
    h, s, v = colorsys.rgb_to_hsv(1, 120 / 255, 0)
    assert hsbk(ORANGE)[:2] == round(h * 65535).to_bytes(2, "little")
    assert dtls.CIPHER == b"PSK-AES128-GCM-SHA256"


if __name__ == "__main__":
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and only in name:
            t0 = time.monotonic()
            try:
                fn()
                print(f"PASS {name} ({time.monotonic() - t0:.1f} s)", flush=True)
            except Exception as ex:                              # noqa: BLE001
                failed += 1
                import traceback
                where = traceback.extract_tb(ex.__traceback__)[1 if len(traceback.extract_tb(ex.__traceback__)) > 1 else 0]
                print(f"FAIL {name} (line {where.lineno})\n  {type(ex).__name__}: {str(ex)[:600]}", flush=True)
    sys.exit(1 if failed else 0)
