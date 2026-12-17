"""Keyboards, mice, speakers and the like that follow the open "LampArray" standard of USB. Windows calls it "Dynamic
Lighting", and more and more makers use it, so one driver fits them all.

The device describes its own messages (a HID report descriptor), so nothing about a certain model is needed:
  1. read how many lamps there are and, one by one, where each is
  2. AutonomousMode = 0: stop your own effect
  3. send colors, usually 8 lamps per message; a flag marks the last message of a picture
"""
from __future__ import annotations

import threading

import hid
import numpy as np

from . import g213, ite8291
from .base import DeviceInfo, PlacedDevice
from .family import Found
from .place import normalize

TYPE, TITLE, PAGE = "lamparray", "Dynamic Lighting", 0x59
COUNT, WIDTH, KIND, INTERVAL, LAMP, X, Y = 0x03, 0x04, 0x07, 0x08, 0x21, 0x23, 0x24
RED, GREEN, BLUE, LEVEL, FLAGS, FIRST, LAST, OWN = 0x51, 0x52, 0x53, 0x54, 0x55, 0x61, 0x62, 0x71
LEVELS = (0x28, 0x29, 0x2A, 0x2B)                                # the highest value it takes for red, green, blue, intensity
OURS = {(m.VID, m.PID) for m in (g213, ite8291)}                 # keyboards that Ulukun drives directly
KINDS = {1: "Keyboard", 2: "Mouse", 3: "Gamepad", 5: "Lamp", 7: "PC case", 9: "Lamp", 10: "Lamp"}
MAX_LAMPS = 2000


def read_descriptor(d: bytes) -> dict[int, dict[int, list[tuple[int, int]]]]:
    """Where everything is in the feature reports: {report id: {usage: [(first bit, bits), ...]}}"""
    out: dict[int, dict[int, list]] = {}
    used: dict[int, int] = {}
    page = size = count = report = i = 0
    usages: list[int] = []
    lowest = None
    while i < len(d):
        head = d[i]
        n = (0, 1, 2, 4)[head & 3]
        v = int.from_bytes(d[i + 1:i + 1 + n], "little")
        tag, i = head & 0xFC, i + 1 + n
        if tag == 0x04:
            page = v
        elif tag == 0x74:
            size = v
        elif tag == 0x94:
            count = v
        elif tag == 0x84:
            report = v
        elif tag == 0x08:
            usages.append(v & 0xFFFF)
        elif tag == 0x18:
            lowest = v & 0xFFFF
        elif tag == 0x28 and lowest is not None:
            usages += range(lowest, (v & 0xFFFF) + 1)
        elif tag in (0x80, 0x90, 0xB0, 0xA0, 0xC0):              # input, output, feature, collection, end: usages are used up
            if tag == 0xB0:
                for k in range(count):
                    if usages and page == PAGE:
                        place = out.setdefault(report, {}).setdefault(usages[min(k, len(usages) - 1)], [])
                        place.append((used.get(report, 0), size))
                    used[report] = used.get(report, 0) + size
            usages, lowest = [], None
    for r, fields in out.items():
        fields[0] = [(0, (used[r] + 7) // 8)]                    # usage 0 doesn't exist: the size of the report in bytes
    return out


def get(data: bytes, field: tuple[int, int]) -> int:
    first, bits = field
    return int.from_bytes(data, "little") >> first & (1 << bits) - 1


def put(data: bytearray, field: tuple[int, int], value: int) -> None:
    first, bits = field
    whole = int.from_bytes(data, "little") & ~((1 << bits) - 1 << first) | (int(value) & (1 << bits) - 1) << first
    data[:] = whole.to_bytes(len(data), "little")


class Reports:
    """The messages of one device, named by what they are for."""

    def __init__(self, descriptor: bytes) -> None:
        self.all = read_descriptor(descriptor)

        def find(*has, without=()):
            return next((r for r, f in self.all.items() if all(u in f for u in has) and not any(u in f for u in without)), None)
        self.about = find(COUNT, WIDTH)
        self.ask = find(LAMP, without=(X, RED))
        self.lamp = find(LAMP, X)
        self.many = find(LAMP, RED)
        self.range = find(FIRST, LAST, RED)
        self.control = find(OWN)
        if None in (self.about, self.ask, self.lamp, self.control) or (self.many is None and self.range is None):
            raise OSError("This device doesn't follow the LampArray standard.")

    def size(self, report: int) -> int:
        return self.all[report][0][0][1]


def devices() -> list[dict]:
    """(Some makers' apps add a second, pretend device for a keyboard that is there already: those are left out.)"""
    return [d for d in hid.enumerate() if d["usage_page"] == PAGE and d["usage"] == 0x01
            and (d["vendor_id"], d["product_id"]) not in OURS]


def _id(d: dict) -> str:
    return f"lamparray:{d['vendor_id']:04x}:{d['product_id']:04x}:{d.get('serial_number') or d.get('interface_number', 0)}"


def search(found, seconds: float, stop) -> None:
    for d in devices():
        name = (d.get("product_string") or "").strip() or "Light"
        entry = {"type": TYPE, "id": _id(d), "name": name}
        found(Found(TYPE, entry["id"], name, "USB", entry, note="Windows Dynamic Lighting"))


def open(entry: dict, cfg: dict) -> "LampArray":                 # noqa: A001
    return LampArray(entry)


class LampArray(PlacedDevice):
    OPENS_SLOWLY = True                                          # asking for hundreds of keys takes a moment
    REOPEN_SLOWEST = 15.0
    AGAIN = 5.0

    def __init__(self, entry: dict) -> None:
        pts = [tuple(p) for p in entry.get("points") or [(0.5, 0.5)]]
        super().__init__("map", len(pts), pts)
        self.entry = entry
        self.info = DeviceInfo(key=entry["id"], name=entry["name"], vendor="Windows Dynamic Lighting", kind=entry.get("kind", "PC light"),
                               location="USB", experimental=True,
                               notes="If the colors flicker, switch off Windows Settings → Personalization → Dynamic "
                                     "Lighting, so that only Ulukun controls it.")
        self._dev, self._say = None, threading.Lock()

    def _write_report(self, report: int, fields: list[tuple[int, int, int]]) -> None:
        """fields: [(usage, which one, value)]"""
        where, data = self._r.all[report], bytearray(self._r.size(report))
        for usage, n, value in fields:
            if usage in where and n < len(where[usage]):
                put(data, where[usage][n], value)
        if self._dev.send_feature_report(bytes([report]) + bytes(data)) < 0:
            raise OSError("The device doesn't answer.")

    def _read_report(self, report: int) -> dict[int, int]:
        data = bytes(self._dev.get_feature_report(report, 1 + self._r.size(report)))[1:]
        if not data:
            raise OSError("The device doesn't answer.")
        return {u: get(data, f[0]) for u, f in self._r.all[report].items() if u}

    def _open(self) -> None:
        d = next((d for d in devices() if _id(d) == self.entry["id"]), None)
        if d is None:
            raise OSError("It isn't plugged in.")
        self._dev = hid.device()
        self._dev.open_path(d["path"])
        self._r = Reports(bytes(self._dev.get_report_descriptor()))
        about = self._read_report(self._r.about)
        n = min(MAX_LAMPS, about[COUNT])
        if len(self.entry.get("points") or []) != n or "levels" not in self.entry:
            pts = []
            for i in range(n):
                self._write_report(self._r.ask, [(LAMP, 0, i)])
                lamp = self._read_report(self._r.lamp)
                pts.append((lamp[X], lamp[Y]))
                levels = [lamp.get(u) or 255 for u in LEVELS]
            self.entry["points"] = [[round(x, 4), round(y, 4)] for x, y in normalize(pts)]
            self.entry["levels"] = levels if n else [255] * 4
        self.info.kind = self.entry["kind"] = KINDS.get(about.get(KIND, 0), "PC light")
        self.MAX_FPS = min(30.0, 1e6 / max(1, about.get(INTERVAL, 0)))
        self.resize(n, [tuple(p) for p in self.entry["points"]])
        self._write_report(self._r.control, [(OWN, 0, 0)])

    def _close(self) -> None:
        dev, self._dev = self._dev, None
        if dev:
            dev.close()

    def _write(self, colors) -> None:
        if self._dev is None:
            return
        c = self.fit(colors)
        if not self._is_new(c, self.AGAIN):
            return
        *top, level = self.entry.get("levels") or [255] * 4
        c = (c * (np.array(top) / 255)).round().astype(int)
        if self._r.range is not None and (self._r.many is None or (c == c[0]).all()):
            # devices without the other message get their average: better than nothing
            r, g, b = (int(v) for v in c.mean(axis=0))
            self._write_report(self._r.range, [(FLAGS, 0, 1), (FIRST, 0, 0), (LAST, 0, len(c) - 1), (RED, 0, r), (GREEN, 0, g),
                                               (BLUE, 0, b), (LEVEL, 0, level)])
            return
        room = len(self._r.all[self._r.many][LAMP])
        for first in range(0, len(c), room):
            part = c[first:first + room]
            fields = [(COUNT, 0, len(part)), (FLAGS, 0, int(first + room >= len(c)))]
            for k, (r, g, b) in enumerate(part):
                fields += [(LAMP, k, first + k), (RED, k, r), (GREEN, k, g), (BLUE, k, b), (LEVEL, k, level)]
            self._write_report(self._r.many, fields)

    def _goodbye(self, how: str) -> None:
        """Let it run its own effect again."""
        if self._dev:
            self._write_report(self._r.control, [(OWN, 0, 1)])
