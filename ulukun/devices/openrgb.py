"""Everything the free program OpenRGB can control: mainboards, memory, graphics cards, fans, mice, mouse mats and many
keyboards (openrgb.org). OpenRGB has to run with its "SDK server" started.

Binary messages over TCP port 6742: "ORGB" <device> <message type> <size>, all numbers 32-bit little-endian, then data.
Ulukun speaks version 3 of this protocol (OpenRGB 0.7 and newer).
"""
from __future__ import annotations

import hashlib
import socket
import struct

import numpy as np

from .family import Found, NetDevice

TYPE, TITLE, HUB, PORT, VERSION = "openrgb", "OpenRGB", True, 6742, 3
COUNT, DATA, ASK_VERSION, MY_NAME, LIST_CHANGED, SET_LEDS, CUSTOM = 0, 1, 40, 50, 100, 1050, 1100
KINDS = {0: "Mainboard", 1: "Memory", 2: "Graphics card", 3: "Cooler", 4: "LED Strip", 5: "Keyboard", 6: "Mouse",
         7: "Mouse mat", 8: "Headset", 9: "Headset stand", 10: "Gamepad", 11: "Lamp", 12: "Speaker", 14: "Storage",
         15: "PC case", 18: "Keyboard", 19: "Keyboard", 20: "Monitor"}
NOT_RUNNING = ("OpenRGB doesn't answer. Start OpenRGB, open its \"SDK Server\" tab and click \"Start Server\".")


class Link:
    """A connection to the OpenRGB server."""

    def __init__(self, hub: dict) -> None:
        try:
            self.s = socket.create_connection((hub["address"], hub.get("port", PORT)), 2)
        except OSError as e:
            raise OSError(NOT_RUNNING) from e
        self.s.settimeout(4)
        self.changed = False
        self.send(0, MY_NAME, b"Ulukun\0")
        self.version = min(VERSION, struct.unpack("<I", self.ask(0, ASK_VERSION, struct.pack("<I", VERSION)))[0])

    def close(self) -> None:
        self.s.close()

    def send(self, device: int, kind: int, data: bytes = b"") -> None:
        self.s.sendall(b"ORGB" + struct.pack("<3I", device, kind, len(data)) + data)

    def _exactly(self, n: int) -> bytes:
        out = b""
        while len(out) < n:
            part = self.s.recv(n - len(out))
            if not part:
                raise OSError("OpenRGB was closed.")
            out += part
        return out

    def read(self) -> tuple[int, bytes]:
        head = self._exactly(16)
        if head[:4] != b"ORGB":
            raise OSError("That isn't OpenRGB.")
        _device, kind, size = struct.unpack("<3I", head[4:])
        if size > 16 * 1024 * 1024:
            raise OSError("OpenRGB sent something strange.")
        return kind, self._exactly(size)

    def ask(self, device: int, kind: int, data: bytes = b"") -> bytes:
        self.send(device, kind, data)
        while True:
            got, body = self.read()
            if got == kind:
                return body
            self.changed |= got == LIST_CHANGED

    def controllers(self) -> list[dict]:
        n = struct.unpack_from("<I", self.ask(0, COUNT))[0]
        return [describe(self.ask(i, DATA, struct.pack("<I", self.version)), self.version) for i in range(min(n, 256))]


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.d, self.i = data, 0

    def take(self, form: str):
        out = struct.unpack_from("<" + form, self.d, self.i)
        self.i += struct.calcsize("<" + form)
        return out[0] if len(out) == 1 else out

    def text(self) -> str:
        n = self.take("H")
        self.i += n
        return self.d[self.i - n:self.i].split(b"\0")[0].decode("utf-8", "replace")


def describe(data: bytes, version: int = VERSION) -> dict:
    """What OpenRGB tells about one device: name, type and where its LEDs are."""
    r = _Reader(data)
    r.take("I")
    kind, name = r.take("i"), r.text()
    vendor = r.text() if version >= 1 else ""
    r.text(), r.text()                                           # description, version
    serial, location = r.text(), r.text()
    modes = r.take("H")
    r.take("i")
    for _ in range(modes):
        r.text()
        r.i += 4 * (12 if version >= 3 else 9)
        colors = r.take("H")
        r.i += 4 * colors
    zones = []
    for _ in range(r.take("H")):
        r.text()
        _type, _min, _max, count, size = r.take("i3IH")
        grid = None
        if size:
            rows, cols = r.take("2I")
            grid = (rows, cols, r.take(f"{rows * cols}I") if rows * cols > 1 else (r.take("I"),))
        zones.append((count, grid))
    leds = r.take("H")
    id_ = hashlib.sha1("|".join((name, vendor, serial, location)).encode()).hexdigest()[:12]
    return {"name": name, "kind": KINDS.get(kind, "PC light"), "leds": leds, "points": _points(zones, leds), "id": id_}


def _points(zones: list, leds: int) -> list[list[float]]:
    """A position for every LED: keys where they are on the keyboard, everything else in rows, zone below zone."""
    out = []
    for z, (count, grid) in enumerate(zones):
        at = {}
        if grid:
            rows, cols, cells = grid
            at = {led: ((i % cols + 0.5) / cols, (i // cols + 0.5) / rows) for i, led in enumerate(cells) if led != 0xFFFFFFFF}
        for i in range(count):
            x, y = at.get(i, ((i + 0.5) / max(1, count), 0.5))
            out.append([round(x, 4), round((z + y) / len(zones), 4)])
    return (out + [[0.5, 0.5]] * leds)[:leds]


def hub_at(address: str = "127.0.0.1", port: int = PORT) -> dict:
    return {"type": TYPE, "id": f"openrgb:{address}:{port}", "name": TITLE, "address": address, "port": port}


def search(found, seconds: float, stop) -> None:
    """It runs on this PC, so there is only one place to look."""
    hub = hub_at()
    try:
        link = Link(hub)
        n = struct.unpack_from("<I", link.ask(0, COUNT))[0]
        link.close()
    except OSError:
        return
    found(Found(TYPE, hub["id"], TITLE, "this PC", hub, step="list", note=f"{n} devices" if n != 1 else "1 device"))


def pair(hub: dict) -> bool:
    Link(hub).close()
    return True


def lights(hub: dict) -> list[Found]:
    link = Link(hub)
    out, seen = [], {}
    for c in link.controllers():
        if not c["leds"]:
            continue
        seen[c["id"]] = seen.get(c["id"], 0) + 1                 # two equal fans: count them
        id_ = f"{hub['id']}:{c['id']}.{seen[c['id']]}"
        entry = {"type": TYPE, "id": id_, "name": c["name"], "hub": hub["id"], "what": c["id"], "nth": seen[c["id"]],
                 "kind": c["kind"], "points": c["points"]}
        out.append(Found(TYPE, id_, c["name"], c["kind"], entry, note=f"{c['leds']} LEDs"))
    link.close()
    return out


def open(entry: dict, cfg: dict) -> "OpenRgbLight":              # noqa: A001
    hub = cfg["hubs"].get(entry["hub"])
    if not hub:
        raise ValueError("OpenRGB isn't connected any more")
    return OpenRgbLight(entry, hub)


class OpenRgbLight(NetDevice):
    MAX_FPS, VENDOR, HAS_OWN_LIGHT = 30.0, TITLE, False

    def __init__(self, entry: dict, hub: dict) -> None:
        self.hub = hub
        pts = [tuple(p) for p in entry["points"]]
        super().__init__(entry, "map", len(pts), pts, where=TITLE)
        self._link: Link | None = None
        self._index = 0

    def _open(self) -> None:
        link = Link(self.hub)
        try:
            nth = 0
            for i, c in enumerate(link.controllers()):
                nth += c["id"] == self.entry["what"]
                if nth == self.entry.get("nth", 1) and c["id"] == self.entry["what"]:
                    self._index = i
                    self.entry["points"] = c["points"]
                    self.resize(c["leds"], [tuple(p) for p in c["points"]])
                    break
            else:
                raise OSError("OpenRGB doesn't find this device at the moment.")
            link.send(self._index, CUSTOM)
        except BaseException:
            link.close()
            raise
        link.s.setblocking(False)
        self._link, self._gone = link, None

    def _bye(self) -> None:
        if self._link:
            self._link.close()
            self._link = None

    def _send(self, c) -> None:
        link = self._link
        if link is None:
            return
        try:                                                     # it only writes when its list of devices changes
            got = link.s.recv(65536)
            self._gone = "OpenRGB's devices changed." if got else "OpenRGB was closed."      # until it is opened again
            raise OSError(self._gone)
        except BlockingIOError:
            pass
        if not self._is_new(c, 5.0):
            return
        rows = np.zeros((len(c), 4), np.uint8)
        rows[:, :3] = c
        data = rows.tobytes()
        link.s.settimeout(2)
        link.send(self._index, SET_LEDS, struct.pack("<IH", len(data) + 6, len(c)) + data)
        link.s.setblocking(False)
