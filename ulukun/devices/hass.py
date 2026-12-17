"""Every light in Home Assistant, whatever its brand (IKEA, Tuya, Tapo, Shelly, Zigbee, Matter ...).

  GET  /api/states                         all things; lights are those named "light. ..."
  POST /api/services/light/turn_on         {"entity_id": ..., "rgb_color": [r, g, b], "brightness": 1..255, "transition": s}
Every request carries a long-lived access token that the user makes in Home Assistant (their profile → Security). It can
do more than lights, so it is stored encrypted and only ever sent to the address the user entered.
"""
from __future__ import annotations

import ssl
import time
from urllib.parse import urlsplit

import numpy as np

from .. import secret
from ..colors import split_level
from . import net
from .family import Found, NetDevice

TYPE, TITLE, SERVICE, HUB = "hass", "Home Assistant", "_home-assistant._tcp.local", True
COLORS = {"hs", "xy", "rgb", "rgbw", "rgbww"}


def announced(s: net.Service) -> Found | None:
    url = s.txt.get("internal_url") or s.txt.get("base_url") or f"http://{s.ip}:{s.port or 8123}"
    hub = {"type": TYPE, "id": f"hass:{s.txt.get('uuid') or s.ip}", "name": TITLE, "address": s.ip, "url": url}
    return Found(TYPE, hub["id"], s.txt.get("location_name") or TITLE, url, hub, step="token",
                 note="brings in every light it knows")


def hub_at(url: str) -> dict:
    url = url.strip().rstrip("/")
    if "://" not in url:
        url = "http://" + url
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise ValueError("Enter the address you open Home Assistant with, for example http://homeassistant.local:8123")
    if p.port is None and p.scheme == "http":
        url = f"http://{p.hostname}:8123"
    return {"type": TYPE, "id": f"hass:{p.hostname}", "name": TITLE, "address": p.hostname, "url": url}


def _web(hub: dict) -> net.Http:
    p = urlsplit(hub["url"])
    context = ssl.create_default_context() if p.scheme == "https" else None
    return net.Http(p.hostname, p.port or (443 if context else 8123), {"Authorization": "Bearer " + secret.show(hub["key"])},
                    5.0, context)


def pair(hub: dict) -> bool:
    web = _web(hub)
    try:
        web.json("GET", "/api/")
    except net.HttpError as e:
        if e.status in (401, 403):
            raise OSError("Home Assistant doesn't accept this token.") from e
        raise
    finally:
        web.close()
    return True


def lights(hub: dict) -> list[Found]:
    web = _web(hub)
    states = web.json("GET", "/api/states")
    web.close()
    out = []
    for s in states:
        id_, a = s["entity_id"], s.get("attributes", {})
        if not id_.startswith("light."):
            continue
        modes = set(a.get("supported_color_modes") or [])
        entry = {"type": TYPE, "id": f"{hub['id']}:{id_}", "name": a.get("friendly_name") or id_, "hub": hub["id"],
                 "entity": id_, "color": bool(modes & COLORS), "warm": "color_temp" in modes, "dim": modes != {"onoff"}}
        note = "" if entry["color"] else "white light only" if entry["dim"] else "on and off only"
        out.append(Found(TYPE, entry["id"], entry["name"], TITLE, entry, note=note))
    return sorted(out, key=lambda f: f.name)


def open(entry: dict, cfg: dict) -> "HassLight":                 # noqa: A001
    hub = cfg["hubs"].get(entry["hub"])
    if not hub:
        raise ValueError("Home Assistant isn't connected any more")
    return HassLight(entry, hub)


class HassLight(NetDevice):
    MAX_FPS, VENDOR, ASK_EVERY = 4.0, TITLE, 30.0

    def __init__(self, entry: dict, hub: dict) -> None:
        self.hub = hub
        super().__init__(entry, where=TITLE)
        self._web: net.Http | None = None

    def _open(self) -> None:
        self._hello()                                            # never looks for another address: the token stays here
        self._gone = None

    def _hello(self) -> None:
        web = _web(self.hub)
        try:
            now = web.json("GET", "/api/states/" + self.entry["entity"])
        except net.HttpError as e:
            web.close()
            raise OSError({401: "Home Assistant no longer accepts the token. Add it again.",
                           404: "Home Assistant no longer has this light."}.get(e.status, str(e))) from e
        a = now.get("attributes", {})
        before = {"on": now.get("state") == "on"}
        for k, as_ in (("brightness", "brightness"), ("color_temp_kelvin", "color_temp_kelvin"), ("rgb_color", "rgb_color")):
            if a.get(k) is not None and not (k == "rgb_color" and "color_temp_kelvin" in before):
                before[as_] = a[k]
        self.remember(before)
        self._web = web

    def _bye(self) -> None:
        if self._web:
            self._web.close()
            self._web = None

    def _call(self, service: str, **data) -> None:
        try:
            self._web.json("POST", "/api/services/light/" + service, {"entity_id": self.entry["entity"], **data})
        except net.HttpError as e:
            raise OSError("Home Assistant no longer accepts the token. Add it again." if e.status == 401 else str(e)) from e

    def _send(self, c) -> None:
        if self._web is None or not self._is_new(c):
            return
        if not c.any():
            self._call("turn_off", transition=0.2)
            return
        pure, level = split_level(c[0])
        data = {"transition": 0.3}
        if self.entry.get("dim", True):
            data["brightness"] = max(1, round(level * 255))
        if self.entry.get("color", True):
            data["rgb_color"] = [int(v) for v in (pure * 255).round()]
        elif self.entry.get("warm"):
            data["color_temp_kelvin"] = int(np.clip(2200 + 4300 * float(pure[2]), 2200, 6500))
        self._call("turn_on", **data)

    def _restore(self, before) -> None:
        if before:
            if before["on"]:
                self._call("turn_on", **{k: v for k, v in before.items() if k != "on"})
            else:
                self._call("turn_off")
            time.sleep(0.05)
