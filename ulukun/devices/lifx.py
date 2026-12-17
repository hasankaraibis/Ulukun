"""LIFX bulbs, strips and light panels (public "LAN protocol", lan.developer.lifx.com).

Messages over UDP port 56700, all numbers little-endian. A 36 byte header:
  size, 0x1400 (+0x2000 = to everyone), who asks (4), the lamp's MAC (8), 6x0, flags, counter, 8x0, message type, 2x0
Colors are hue, saturation, brightness and kelvin as 16-bit numbers. LIFX asks for at most 20 messages a second.
"""
from __future__ import annotations

import math
import socket
import struct

from ..colors import to_hsv
from . import net, place
from .family import Found, NetDevice

TYPE, TITLE, PORT = "lifx", "LIFX", 56700
ME = 0x554C554B
GET_SERVICE, STATE_SERVICE, SET_POWER, GET_LABEL = 2, 3, 117, 23
GET_COLOR, SET_COLOR, STATE_LIGHT = 101, 102, 107
SET_ZONES, GET_ZONES, STATE_ZONES = 510, 511, 512
GET_TILES, STATE_TILES, SET_TILE = 701, 702, 715
MAX_ZONES = 82                 # per message
WHITE = 4000                   # kelvin of unsaturated colors


def message(kind: int, payload: bytes = b"", mac: bytes = bytes(8), answer: bool = False, count: int = 0) -> bytes:
    proto = 0x1400 | (0x2000 if mac == bytes(8) else 0)
    return struct.pack("<HHI8s6xBB8xHH", 36 + len(payload), proto, ME, mac, 1 if answer else 0, count & 255, kind,
                       0) + payload


def read(data: bytes) -> tuple[int, bytes, bytes]:
    """(message type, MAC, payload)"""
    size, proto = struct.unpack_from("<HH", data)
    if size != len(data) or size < 36 or proto & 0xFFF != 1024:
        raise ValueError("not a LIFX message")
    return struct.unpack_from("<H", data, 32)[0], data[8:16], data[36:]


def probes() -> list[net.Probe]:
    return [net.Probe(message(GET_SERVICE), net.EVERYONE, PORT)]


def reply(data: bytes, ip: str) -> Found | None:
    kind, mac, body = read(data)
    if kind != STATE_SERVICE or body[0] != 1:                    # 1 = UDP
        return None
    id_ = "lifx:" + mac[:6].hex()
    entry = {"type": TYPE, "id": id_, "name": "LIFX lamp", "address": ip, "port": struct.unpack_from("<I", body, 1)[0]}
    return Found(TYPE, id_, entry["name"], f"Wi-Fi {ip}", entry)


def ask(entry: dict, kind: int, want: int, tries: int = 3) -> bytes:
    mac = bytes.fromhex(entry["id"][5:]) + bytes(2)
    return read(net.ask(entry["address"], entry.get("port", PORT), message(kind, mac=mac, answer=True),
                        lambda d: read(d)[0] == want, 0.5, tries))[2]


def look(entry: dict) -> dict:
    """What the lamp says about itself: name, state and how many colors it can show at once."""
    h, s, b, k, power, label = struct.unpack_from("<4H2xH32s", ask(entry, GET_COLOR, STATE_LIGHT))
    out = {"name": label.split(b"\0")[0].decode("utf-8", "replace").strip() or entry["name"], "zones": 1, "tiles": None,
           "state": [h, s, b, k, power]}
    try:                                                         # a strip? Bulbs don't answer this one
        out["zones"] = max(1, struct.unpack_from("<H", ask(entry, GET_ZONES, STATE_ZONES, 2))[0])
    except OSError:
        try:
            body = ask(entry, GET_TILES, STATE_TILES, 2)
            tiles = [struct.unpack_from("<8x2f2B", body, 1 + 55 * i) for i in range(min(16, body[881]))]
            out["tiles"] = [[x, y, w, h] for x, y, w, h in tiles if w * h > 1] or None
        except OSError:
            pass
    return out


def complete(f: Found) -> None:
    now = look(f.entry)
    f.name = now["name"]
    f.entry.update(name=now["name"], zones=now["zones"], tiles=now["tiles"],
                   kind="LED Strip" if now["zones"] > 1 else "Lamp")


def open(entry: dict, cfg: dict) -> "Lifx":                      # noqa: A001
    return Lifx(entry)


def tile_points(tiles: list) -> list[tuple[float, float]]:
    """Every light of every panel. The panels know where they hang, in panel widths; up is positive there."""
    out = []
    for ux, uy, w, h in tiles:
        out += [(ux + (x + 0.5) / w - 0.5, -(uy + 0.5 - (y + 0.5) / h)) for y in range(h) for x in range(w)]
    return place.normalize(out)


def hsbk(rgb) -> bytes:
    h, s, v = to_hsv(rgb)
    return struct.pack("<4H", round(h * 65535), round(s * 65535), round(v * 65535), WHITE)


class Lifx(NetDevice):
    MAX_FPS, VENDOR = 20.0, TITLE

    def __init__(self, entry: dict) -> None:
        tiles, zones = entry.get("tiles"), entry.get("zones", 1)
        if tiles:
            pts = tile_points(tiles)
            super().__init__(entry, "map", len(pts), pts)
            # a panel of 64 lights is one message; stay below 20 messages a second
            self.MAX_FPS = 20.0 / sum(math.ceil(w * h / 64) for _x, _y, w, h in tiles)
        else:
            super().__init__(entry, "line" if zones > 1 else "point", zones)
            self.MAX_FPS = 20.0 / math.ceil(zones / MAX_ZONES)
        self.mac = bytes.fromhex(entry["id"][5:]) + bytes(2)
        self._s: socket.socket | None = None
        self._n, self._on = 0, None

    def _hello(self) -> None:
        h, s, b, k, power = struct.unpack_from("<4H2xH", ask(self.entry, GET_COLOR, STATE_LIGHT))
        self.remember([h, s, b, k, power])
        self._s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._s.connect((self.address, self.entry.get("port", PORT)))
        self._on = None

    def _ping(self) -> None:
        ask(self.entry, GET_COLOR, STATE_LIGHT)

    def _bye(self) -> None:
        if self._s:
            self._s.close()
            self._s = None

    def _tell(self, kind: int, payload: bytes) -> None:
        self._n += 1
        self._s.send(message(kind, payload, self.mac, count=self._n))

    def _send(self, c) -> None:
        if self._s is None or not self._is_new(c, 10.0 if c.any() else 0):     # packets can get lost: repeat now and then
            return
        ms = int(1000 / self.MAX_FPS)                            # blend between our messages
        if c.any():
            tiles = self.entry.get("tiles")
            if tiles:
                self._send_tiles(c, tiles, ms)
            elif self.count > 1:
                for first in range(0, self.count, MAX_ZONES):
                    part = b"".join(map(hsbk, c[first:first + MAX_ZONES]))
                    last = first + MAX_ZONES >= self.count       # 1 = show it now, 0 = wait for the rest
                    self._tell(SET_ZONES, struct.pack("<IBHB", ms, 1 if last else 0, first, len(part) // 8)
                               + part.ljust(MAX_ZONES * 8, b"\0"))
            else:
                self._tell(SET_COLOR, b"\0" + hsbk(c[0]) + struct.pack("<I", ms))
        if self._on != bool(c.any()):
            self._on = bool(c.any())
            self._tell(SET_POWER, struct.pack("<HI", 65535 if self._on else 0, 0))

    def _send_tiles(self, c, tiles, ms) -> None:
        i = 0
        for n, (_x, _y, w, h) in enumerate(tiles):
            for y in range(0, h, max(1, 64 // w)):               # a message holds 64 colors, row by row
                rows = min(h - y, max(1, 64 // w))
                part = b"".join(map(hsbk, c[i + y * w:i + (y + rows) * w]))
                self._tell(SET_TILE, struct.pack("<6BI", n, 1, 0, 0, y, w, ms) + part[:512].ljust(512, b"\0"))
            i += w * h

    def _restore(self, before) -> None:
        if before:
            h, s, b, k, power = before
            self._tell(SET_COLOR, b"\0" + struct.pack("<4HI", h, s, b, k, 300))
            self._tell(SET_POWER, struct.pack("<HI", power, 300))
