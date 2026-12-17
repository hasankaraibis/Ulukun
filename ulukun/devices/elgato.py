"""Elgato Key Lights, Ring Light and Light Strip: a small web server on port 9123.

  GET /elgato/accessory-info    name and serial number
  PUT /elgato/lights            {"numberOfLights": 1, "lights": [{"on": 1, "brightness": 0..100, "temperature": 143..344}]}
                                or, for the Light Strip, "hue" (degrees) and "saturation" (percent) instead
"""
from __future__ import annotations

import numpy as np

from ..colors import split_level, to_hsv
from . import net
from .family import Found, NetDevice

TYPE, TITLE, SERVICE, PORT = "elgato", "Elgato", "_elg._tcp.local", 9123


def announced(s: net.Service) -> Found | None:
    entry = {"type": TYPE, "id": "elgato:" + (s.txt.get("id") or s.name).lower().replace(":", ""), "name": s.name,
             "address": s.ip, "port": s.port or PORT}
    return Found(TYPE, entry["id"], s.name, f"Wi-Fi {s.ip}", entry)


def complete(f: Found) -> None:
    web = net.Http(f.entry["address"], f.entry["port"])
    info = web.json("GET", "/elgato/accessory-info")
    light = web.json("GET", "/elgato/lights")["lights"][0]
    web.close()
    f.entry.update(name=info.get("displayName") or info.get("productName") or f.name, color="hue" in light)
    f.name, f.note = f.entry["name"], "" if f.entry["color"] else "white light only"


def open(entry: dict, cfg: dict) -> "Elgato":                    # noqa: A001
    return Elgato(entry)


class Elgato(NetDevice):
    MAX_FPS, VENDOR = 8.0, TITLE

    def __init__(self, entry: dict) -> None:
        super().__init__(entry)
        self._web: net.Http | None = None

    def _hello(self) -> None:
        web = net.Http(self.address, self.entry["port"])
        self.remember(web.json("GET", "/elgato/lights")["lights"][0])
        self._web = web

    def _ping(self) -> None:
        net.Http(self.address, self.entry["port"]).json("GET", "/elgato/lights")

    def _bye(self) -> None:
        if self._web:
            self._web.close()
            self._web = None

    def _put(self, light: dict) -> None:
        self._web.json("PUT", "/elgato/lights", {"numberOfLights": 1, "lights": [light]})

    def _send(self, c) -> None:
        if self._web is None or not self._is_new(c):
            return
        if not c.any():
            self._put({"on": 0})
        elif self.entry.get("color"):
            h, s, v = to_hsv(c[0])
            self._put({"on": 1, "hue": round(h * 360, 1), "saturation": round(s * 100, 1), "brightness": max(1, round(v * 100))})
        else:                                                    # bluish colors: cold white, reddish ones: warm white
            pure, level = split_level(c[0])
            self._put({"on": 1, "brightness": max(1, round(level * 100)),
                       "temperature": int(np.clip(344 - 201 * float(pure[2]), 143, 344))})

    def _restore(self, before) -> None:
        if before:
            self._put(before)
