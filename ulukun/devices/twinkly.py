"""Twinkly LED strings, curtains and strips (described by the xled project, xled-docs.readthedocs.io).

  * finding:  01 "discover" to everyone on UDP port 5555; the answer holds the address backwards, "OK" and the name
  * control:  web requests with a token: POST /xled/v1/login, /verify, then /led/mode {"mode": "rt"}
  * colors:   UDP port 7777 in pieces of 900 bytes: 03 <token: 8> 00 00 <piece number> R G B ...    (RGBW: W first)
              the first generation wants everything in one piece: 01 <token: 8> <number of LEDs> R G B ...
"""
from __future__ import annotations

import base64
import os
import socket

import numpy as np

from . import net, place
from .family import Found, NetDevice

TYPE, TITLE, ASK_PORT, LIVE_PORT = "twinkly", "Twinkly", 5555, 7777
PIECE = 900


def probes() -> list[net.Probe]:
    return [net.Probe(b"\x01discover", net.EVERYONE, ASK_PORT)]


def reply(data: bytes, ip: str) -> Found | None:
    name = data[6:].split(b"\0")[0].decode("utf-8", "replace")
    if data[4:6] != b"OK" or not name:
        return None
    entry = {"type": TYPE, "id": "twinkly:" + name.lower(), "name": name, "address": ip}
    return Found(TYPE, entry["id"], name, f"Wi-Fi {ip}", entry)


def complete(f: Found) -> None:
    info = net.Http(f.entry["address"]).json("GET", "/xled/v1/gestalt")
    f.entry.update(_size(info), name=str(info.get("device_name") or f.name))
    f.name, f.note = f.entry["name"], f"{f.entry['count']} LEDs"


def _size(info: dict) -> dict:
    return {"count": int(info["number_of_led"]), "bytes": int(info.get("bytes_per_led") or len(info.get("led_profile", "RGB"))),
            "first": info.get("fw_family", "D") == "D" and int(info["number_of_led"]) < 256}


def open(entry: dict, cfg: dict) -> "Twinkly":                   # noqa: A001
    return Twinkly(entry)


class Twinkly(NetDevice):
    MAX_FPS, VENDOR, KIND = 25.0, TITLE, "LED Strip"

    def __init__(self, entry: dict) -> None:
        pts = [tuple(p) for p in entry.get("points") or []]
        super().__init__(entry, "map" if pts else "line", len(pts) or entry.get("count", 100), pts or None)
        self._s: socket.socket | None = None
        self._web: net.Http | None = None
        self._token = b""

    def _login(self) -> net.Http:
        web = net.Http(self.address)
        a = web.json("POST", "/xled/v1/login", {"challenge": base64.b64encode(os.urandom(32)).decode()})
        web.headers["X-Auth-Token"] = a["authentication_token"]
        web.json("POST", "/xled/v1/verify", {"challenge-response": a["challenge-response"]})
        self._token = base64.b64decode(a["authentication_token"])
        return web

    def _hello(self) -> None:
        try:
            web = self._login()
            self.entry.update(_size(web.json("GET", "/xled/v1/gestalt")))
            if "points" not in self.entry:
                self.entry["points"] = self._ask_points(web)
            pts = [tuple(p) for p in self.entry["points"] or []]
            self.shape = "map" if pts else "line"
            self.resize(self.entry["count"], pts or None)
            mode = web.json("GET", "/xled/v1/led/mode").get("mode")
            self.remember({"mode": mode if mode != "rt" else "movie"})
            web.json("POST", "/xled/v1/led/mode", {"mode": "rt"})
        except (KeyError, ValueError) as e:
            raise OSError(f"The lights answered something unexpected ({e}).") from e
        self._web = web
        self._s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._s.connect((self.address, LIVE_PORT))

    def _ask_points(self, web: net.Http) -> list | None:
        """The app can photograph the lights to learn where each one is. Use that if it was done."""
        try:
            a = web.json("GET", "/xled/v1/led/layout/full")
        except net.HttpError:
            return None
        rows = a.get("coordinates") or []
        if a.get("source") not in ("2d", "3d") or len(rows) != self.entry["count"]:
            return None
        return [[round(x, 4), round(y, 4)] for x, y in place.normalize([(r["x"], -r["y"]) for r in rows])]

    def _ping(self) -> None:
        mode = self._web.json("GET", "/xled/v1/led/mode").get("mode") if self._web else ""
        if mode != "rt":                                         # someone picked an effect in its app
            raise OSError("The lights are showing something from the Twinkly app.")

    def _bye(self) -> None:
        for x in (self._s, self._web):
            if x:
                x.close()
        self._s = self._web = None

    def _send(self, c) -> None:
        if self._s is None or not self._is_new(c, 1.0):
            return
        if self.entry.get("bytes") == 4:
            white = c.min(axis=1, keepdims=True)                 # the white LEDs make whiter white than R + G + B
            c = np.hstack([white, c - white])
        data = c.astype(np.uint8).tobytes()
        if self.entry.get("first"):
            self._s.send(b"\x01" + self._token + bytes([len(c)]) + data)
            return
        for n, first in enumerate(range(0, len(data), PIECE)):
            self._s.send(b"\x03" + self._token + b"\0\0" + bytes([n]) + data[first:first + PIECE])

    def _restore(self, before) -> None:
        if before and self._web:
            self._web.json("POST", "/xled/v1/led/mode", {"mode": before["mode"]})
