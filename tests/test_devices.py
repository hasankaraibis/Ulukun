"""Automated checks for the device drivers, with pretend hardware (the real devices aren't touched).

Run:  python tests/test_devices.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ulukun.devices import g213, ite8291, serial_strip  # noqa: E402
from ulukun.devices.base import Device, DeviceInfo, Led  # noqa: E402

RED = np.tile(np.array([200, 0, 0], np.uint8), (4, 1))


class FakeFourZone:
    """Behaves like the laptop keyboard: zone colors only count in direct mode (effect 1)."""

    def __init__(self):
        self.effect, self.zones, self.reply, self.writes = 2, {}, bytes(9), 0

    def open_path(self, path): ...
    def close(self): ...

    def send_feature_report(self, b):
        assert len(b) == 9 and b[0] == 0
        if b[1] == 0x08:
            self.effect = b[3]
        elif b[1] == 0x14:
            self.writes += 1
            if self.effect == 1:
                self.zones[b[3]] = tuple(b[4:7])
        self.reply = bytes([0, 0x88, 2, self.effect, 0, 0x32, 8, 0, 0]) if b[1] == 0x88 else bytes(b)
        return 9

    def get_feature_report(self, rid, n):
        return list(self.reply)


def keyboard(hw):
    ite8291.hid.device = lambda: hw
    kb = ite8291.FourZoneKeyboard(b"x")
    kb._open()
    return kb


def test_laptop_keyboard_is_taken_back():
    """After sleep the laptop's control center puts its own effect on the keyboard."""
    real, every = ite8291.hid.device, getattr(ite8291, "CHECK_EVERY", None)
    ite8291.CHECK_EVERY = 0.05
    try:
        hw = FakeFourZone()
        kb = keyboard(hw)
        kb._write(RED)
        assert hw.effect == 1 and len(hw.zones) == 4, "the keyboard didn't follow at all"
        hw.effect, hw.zones = 2, {}                      # sleep / control center: own effect
        time.sleep(0.06)
        kb._write(RED)                                   # the same steady color as before
        assert hw.effect == 1, "the keyboard keeps running its own effect"
        assert hw.zones == {z: (200, 0, 0) for z in (1, 2, 3, 4)}, f"zones not sent again: {hw.zones}"
        n = hw.writes
        for _ in range(5):
            time.sleep(0.06)
            kb._write(RED)
        assert hw.writes == n, "colors are sent again and again although nothing changed"
    finally:
        ite8291.hid.device, ite8291.CHECK_EVERY = real, every


def test_g213_steady_color_is_sent_again():
    real, every = g213.hid.device, getattr(g213, "RESEND_EVERY", None)
    g213.RESEND_EVERY = 0.05
    sent = []

    class Hw:
        def open_path(self, p): ...
        def set_nonblocking(self, v): ...
        def write(self, b): sent.append(bytes(b))
        def read(self, n, t): return []
    g213.hid.device = Hw
    try:
        kb = g213.G213Keyboard(b"x")
        kb._open()
        c = np.tile(np.array([255, 120, 0], np.uint8), (5, 1))
        kb._write(c)
        kb._write(c)
        assert len(sent) == 1, "the same color is sent every frame"
        time.sleep(0.06)
        kb._write(c)
        assert len(sent) == 2, "a steady color is never sent again, so another app or sleep can change it for good"
    finally:
        g213.hid.device, g213.RESEND_EVERY = real, every


def test_a_dead_connection_is_opened_again():
    class Dev(Device):
        REOPEN_EVERY = 0.05

        def __init__(self):
            super().__init__()
            self.leds = [Led(x=0, y=0)]
            self.info = DeviceInfo(key="d", name="d", vendor="", kind="Keyboard")
            self.alive, self.opens, self.got, self.asleep, self.handle = False, 0, 0, False, None

        def _open(self):
            self.opens += 1
            self.handle = None
            if self.asleep:
                raise OSError("not ready")
            self.alive = self.handle = True

        def _write(self, c):
            if self.handle is None:
                return                                   # like the real drivers: nothing open, nothing sent
            if not self.alive:
                raise OSError("device is gone")
            self.got += 1

    d = Dev()
    d.start()
    try:
        def feed(sec):
            end = time.time() + sec
            while time.time() < end:
                d.write(np.zeros((1, 3), np.uint8))
                time.sleep(0.01)
        feed(0.1)
        d.alive, d.asleep = False, True                  # e.g. the PC slept and the device isn't ready yet
        feed(0.3)
        assert d.last_error and "reconnect" in d.last_error, f"looks connected but isn't: {d.last_error}"
        assert d.opens >= 3, "gave up after one failed attempt"
        d.asleep = False
        feed(0.3)
        before = d.got
        feed(0.2)
        assert d.got > before and d.last_error is None, f"never recovered: {d.last_error}"
        n = d.opens
        feed(0.2)
        assert d.opens == n, "keeps reopening a device that works"
    finally:
        d.stop()


def test_only_the_right_laptop_keyboard_is_used():
    real = ite8291.hid.enumerate
    try:
        for rev, want in ((0x0002, b"kb"), (0x0003, None)):          # other revisions: a different language
            ite8291.hid.enumerate = lambda v, p, rev=rev: [{"usage_page": 0xFF12, "release_number": rev, "path": b"kb"}]
            assert ite8291.find_path() == want, f"revision {rev}: {ite8291.find_path()}"
    finally:
        ite8291.hid.enumerate = real


# ---- LED strips -------------------------------------------------------------------------------------------
class Port:
    def __init__(self, device, vid, serial_number=None):
        self.device, self.vid, self.pid, self.serial_number, self.location = device, vid, 1, serial_number, "1-" + device


def scan(ports, answers, memory):
    """Run detect() with pretend ports. Returns (result, ports that were sent something)."""
    asked = []

    def probe(port, timeout=0.6):
        asked.append(port)
        a = answers.get(port)
        if a == "busy":
            raise PermissionError(port)
        return a
    real = serial_strip.list_ports.comports, serial_strip.probe_port
    serial_strip.list_ports.comports, serial_strip.probe_port = (lambda: ports), probe
    try:
        return serial_strip.detect(memory), asked
    finally:
        serial_strip.list_ports.comports, serial_strip.probe_port = real


def test_other_usb_devices_are_left_alone():
    ports = [Port("COM1", None), Port("COM3", 0x2341), Port("COM4", 0x1A86), Port("COM5", 0x1A86)]
    memory = {}
    (found, busy), asked = scan(ports, {"COM5": ("SK0127", "AB")}, memory)
    assert found == [("COM5", "SK0127", "AB")] and not busy
    assert asked == ["COM4", "COM5"], f"asked {asked}: devices without a matching USB chip must not be touched"
    (_f, _b), asked = scan(ports, {"COM5": ("SK0127", "AB")}, memory)
    assert asked == ["COM5"], "a device that isn't a strip is asked at every start"
    (found, _b), asked = scan(ports, {}, memory)                       # the strip is slow after waking up
    (found, _b), asked = scan(ports, {"COM5": ("SK0127", "AB")}, memory)
    assert found, "a strip that didn't answer once is never looked for again"
    (_f, busy), _a = scan(ports, {"COM5": "busy"}, memory)
    assert busy == ["COM5"]


def test_strip_layouts_go_round_the_screen():
    """Every corner and direction: the right number of LEDs per side, in one unbroken line around the screen."""
    counts = dict(left=5, top=9, right=6, bottom=8)
    start_xy = {"Bottom left": (0, 1), "Top left": (0, 0), "Top right": (1, 0), "Bottom right": (1, 1)}
    for start in serial_strip.CORNERS:
        for way in serial_strip.DIRECTIONS:
            leds = serial_strip.strip_leds(**counts, start=start, direction=way)
            where = f"{start}, {way}"
            assert {s: sum(d.side == s for d in leds) for s in counts} == counts, where
            x, y = start_xy[start]
            assert abs(leds[0].x - x) + abs(leds[0].y - y) < 0.2, f"{where}: first LED at {leds[0].x, leds[0].y}"
            for a, b in zip(leds, leds[1:]):
                assert abs(a.x - b.x) + abs(a.y - b.y) < 0.25, f"{where}: jump from {a.name} to {b.name}"
            area = sum(a.x * b.y - b.x * a.y for a, b in zip(leds, leds[1:] + leds[:1]))
            assert (area > 0) == (way == "Clockwise"), f"{where}: runs the wrong way"       # y points down
    old = serial_strip.strip_leds(17, 30, 18)
    assert len(old) == 65 and [old[i].side for i in (0, 16, 17, 46, 47, 64)] == \
        ["left", "left", "top", "top", "right", "right"]


def test_bad_layouts_are_repaired():
    for bad in (None, {}, {"left": -5, "top": "x", "right": 9999, "start": "?", "direction": 3},
                {"left": 0, "top": 0, "right": 0, "bottom": 0}):
        lay = serial_strip.clean_layout(bad)
        assert len(serial_strip.SerialStrip("COM0", "SK", "1", lay).leds) >= 1, bad


def test_strip_frames():
    """The strip is told the real number of LEDs, and LEDs no longer in the layout are switched off."""
    sent = []

    class Ser:
        def write(self, b): sent.append(bytes(b))
    d = serial_strip.SerialStrip("COM0", "SK0127", "AB", {"left": 2, "top": 2, "right": 2, "bottom": 0})
    d._ser = Ser()
    d._write(np.full((6, 3), 9, np.uint8))
    assert sent[-1] == b"Ada" + bytes([0, 0, 6]) + bytes([9] * 18)
    d._write(np.full((4, 3), 9, np.uint8))                             # two LEDs fewer
    assert sent[-1] == b"Ada" + bytes([0, 0, 6]) + bytes([9] * 12 + [0] * 6), "removed LEDs stay lit"
    big = serial_strip.SerialStrip("COM0", "SK0127", "AB", {"left": 100, "top": 100, "right": 100, "bottom": 0})
    big._ser = Ser()
    big._write(np.zeros((300, 3), np.uint8))
    assert sent[-1][:6] == b"Ada" + bytes([0, 1, 44]) and len(sent[-1]) == 6 + 900, "300 LEDs"


def test_only_one_copy_can_run():
    """Many copies started at the same moment: exactly one may win."""
    import subprocess
    code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from ulukun import single; sys.stdin.readline();"
            "print(int(single.acquire('Ulukun-test-lock')), flush=True); sys.stdin.readline()")
    root = str(Path(__file__).resolve().parent.parent)
    ps = [subprocess.Popen([sys.executable, "-c", code, root], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
          for _ in range(6)]
    try:
        time.sleep(1)
        for p in ps:
            p.stdin.write("go\n")
            p.stdin.flush()
        wins = sum(int(p.stdout.readline()) for p in ps)
        assert wins == 1, f"{wins} copies run at the same time"
    finally:
        for p in ps:
            p.kill()
            p.wait()
    from ulukun import single
    assert single.acquire("Ulukun-test-lock"), "the lock isn't freed when the process ends"
    single.release()


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except AssertionError as ex:
                failed += 1
                print("FAIL", name, "\n  " + str(ex).replace("\n", "\n  "))
    sys.exit(1 if failed else 0)
