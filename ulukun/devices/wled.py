"""WLED: the free firmware that runs on many home-made and ready-made Wi-Fi LED strips (kno.wled.ge).

  * finding:  mDNS _wled._tcp, then http://<ip>/json/info for the name and the number of LEDs
  * colors:   "DNRGB" over UDP: 04 <seconds until it goes back to its own light> <first LED hi lo> R G B ...
              up to 489 LEDs per packet, all from LED 0 on
While Ulukun sends, WLED ignores its own effects; when Ulukun stops, it returns to them by itself.
"""
from __future__ import annotations

import socket

from . import net, place
from .family import Found, NetDevice

TYPE, TITLE, SERVICE = "wled", "WLED", "_wled._tcp.local"
PER_PACKET = 489
BACK_AFTER = 3                 # seconds without colors after which WLED shows its own light again
KEEP_ALIVE = 1.0               # ... so a steady color is repeated this often


def announced(s: net.Service) -> Found | None:
    mac = s.txt.get("mac", "").lower()
    entry = {"type": TYPE, "id": f"wled:{mac or s.name.lower()}", "name": s.name, "address": s.ip}
    return Found(TYPE, entry["id"], s.name, f"Wi-Fi {s.ip}", entry)


def look(ip: str) -> dict:
    """The entry for the WLED at this address. Raises OSError if there is none."""
    info = net.Http(ip).json("GET", "/json/info")
    leds = info.get("leds") if isinstance(info, dict) else None
    if not isinstance(leds, dict) or "count" not in leds:
        raise OSError(f"The device at {ip} is not a WLED.")
    size = leds.get("matrix") or {}
    return {"type": TYPE, "id": f"wled:{str(info.get('mac') or ip).lower()}", "name": str(info.get("name") or "WLED"),
            "address": ip, "count": int(leds["count"]), "port": int(info.get("udpport") or 21324),
            "matrix": [int(size["w"]), int(size["h"])] if size.get("w") and size.get("h") else None}


def complete(f: Found) -> None:
    f.entry.update({**look(f.entry["address"]), "id": f.id})
    f.name = f.entry["name"]
    f.note = f"{f.entry['count']} LEDs"


def open(entry: dict, cfg: dict) -> "Wled":                      # noqa: A001
    return Wled(entry)


def grid(w: int, h: int) -> list[tuple[float, float]]:
    return place.normalize([(x, y) for y in range(h) for x in range(w)])


class Wled(NetDevice):
    KIND, VENDOR = "LED Strip", TITLE

    def __init__(self, entry: dict) -> None:
        m = entry.get("matrix")
        super().__init__(entry, *(("map", m[0] * m[1], grid(*m)) if m else ("line", entry.get("count", 30))))
        self._s: socket.socket | None = None

    def _hello(self) -> None:
        now = look(self.address)
        self.entry.update(count=now["count"], port=now["port"], matrix=now["matrix"])
        m = now["matrix"]
        self.shape = "map" if m else "line"
        self.resize(now["count"], grid(*m) if m else None)
        web = net.Http(self.address)
        state = web.json("GET", "/json/state")
        self.remember({"on": bool(state.get("on")), "bri": int(state.get("bri") or 128)})
        web.json("POST", "/json/state", {"on": True, "bri": 255, "tt": 0, "lor": 0})      # its own dimmer would limit ours
        web.close()
        self._s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._s.connect((self.address, self.entry["port"]))

    def _ping(self) -> None:
        net.Http(self.address).json("GET", "/json/info")

    def _bye(self) -> None:
        if self._s:
            self._s.close()
            self._s = None

    def _send(self, c) -> None:
        if self._s is None or not self._is_new(c, KEEP_ALIVE):
            return
        data = c.tobytes()
        for first in range(0, len(c), PER_PACKET):
            self._s.send(bytes((4, BACK_AFTER, first >> 8, first & 255)) + data[first * 3:(first + PER_PACKET) * 3])

    def _restore(self, before) -> None:
        if before:
            net.Http(self.address).json("POST", "/json/state", {**before, "tt": 0})
