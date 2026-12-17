"""Nanoleaf light panels (Light Panels, Canvas, Shapes, Elements, Lines; Nanoleaf "OpenAPI").

  * finding:  mDNS _nanoleafapi._tcp, port 16021
  * a key:    hold the power button of the panels for 5 to 7 seconds, then POST /api/v1/new gives one
  * colors:   after PUT .../effects {"write": {"animType": "extControl", ...}} over UDP port 60222:
              <number of panels: 2> then per panel <panel id: 2> R G B W <blend time, 1/10 s: 2>
The oldest panels (model NL22) use a shorter form with one byte each.
"""
from __future__ import annotations

import socket
import struct

from .. import secret
from . import net, place
from .family import Found, NetDevice

TYPE, TITLE, SERVICE, PORT, LIVE_PORT = "nanoleaf", "Nanoleaf", "_nanoleafapi._tcp.local", 16021, 60222
NO_LIGHT = (1, 12, 16, 19, 20)            # parts without light: the Rhythm module, controllers, connectors
OLD_MODEL = "NL22"


def announced(s: net.Service) -> Found | None:
    id_ = "nanoleaf:" + (s.txt.get("id") or s.name).lower().replace(":", "")
    entry = {"type": TYPE, "id": id_, "name": s.name, "address": s.ip, "port": s.port or PORT}
    return Found(TYPE, id_, s.name, f"Wi-Fi {s.ip}", entry, step="hold")


def pair(entry: dict) -> bool:
    """Get a key. Works only while the panels are in pairing mode; returns whether it did."""
    try:
        answer = net.Http(entry["address"], entry["port"]).json("POST", "/api/v1/new")
    except net.HttpError as e:
        if e.status in (401, 403):
            return False                                         # the button wasn't held yet
        raise
    entry["key"] = secret.hide(answer["auth_token"])
    info = _info(entry)
    entry.update(name=str(info.get("name") or entry["name"]), model=info.get("model", ""), panels=_panels(info))
    return True


def _info(entry: dict) -> dict:
    return net.Http(entry["address"], entry["port"]).json("GET", f"/api/v1/{secret.show(entry['key'])}/")


def _panels(info: dict) -> list:
    """[[panel id, x, y]] for every panel with light. Up is positive there."""
    rows = info["panelLayout"]["layout"]["positionData"]
    return [[int(r["panelId"]), r["x"], r["y"]] for r in rows if r.get("shapeType") not in NO_LIGHT and r["panelId"]]


def open(entry: dict, cfg: dict) -> "Nanoleaf":                  # noqa: A001
    return Nanoleaf(entry)


class Nanoleaf(NetDevice):
    MAX_FPS, VENDOR = 20.0, TITLE
    KIND = "Light panels"

    def __init__(self, entry: dict) -> None:
        pts = self._points(entry["panels"])
        super().__init__(entry, "map", len(pts), pts)
        self._s: socket.socket | None = None

    @staticmethod
    def _points(panels: list) -> list[tuple[float, float]]:
        return place.normalize([(x, -y) for _id, x, y in panels])

    def _put(self, what: str, body: dict) -> dict:
        return net.Http(self.address, self.entry["port"]).json(
            "PUT", f"/api/v1/{secret.show(self.entry['key'])}/{what}", body)

    def _hello(self) -> None:
        try:
            info = _info(self.entry)
        except net.HttpError as e:
            if e.status in (401, 403):
                raise OSError("The panels no longer know Ulukun. Remove them here and add them again.") from e
            raise
        self.entry["panels"] = _panels(info)
        self.resize(len(self.entry["panels"]), self._points(self.entry["panels"]))
        state = info.get("state", {})
        self.remember({"on": state.get("on", {}).get("value", True), "brightness": state.get("brightness", {}).get("value", 100),
                       "effect": info.get("effects", {}).get("select", "")})
        self._put("state", {"on": {"value": True}, "brightness": {"value": 100, "duration": 0}})
        old = self.entry.get("model") == OLD_MODEL
        answer = self._put("effects", {"write": {"command": "display", "animType": "extControl",
                                                 "extControlVersion": "v1" if old else "v2"}})
        self._s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._s.connect((self.address, int(answer.get("streamControlPort") or LIVE_PORT)))

    def _ping(self) -> None:
        _info(self.entry)

    def _bye(self) -> None:
        if self._s:
            self._s.close()
            self._s = None

    def _send(self, c) -> None:
        if self._s is None or not self._is_new(c, 2.0):
            return
        panels = self.entry["panels"]
        if self.entry.get("model") == OLD_MODEL:
            rows = b"".join(struct.pack("<7B", p[0] & 255, 1, *map(int, rgb), 0, 1) for p, rgb in zip(panels, c))
            self._s.send(bytes([len(panels)]) + rows)
        else:
            rows = b"".join(struct.pack(">H4BH", p[0], *map(int, rgb), 0, 1) for p, rgb in zip(panels, c))
            self._s.send(struct.pack(">H", len(panels)) + rows)

    def _restore(self, before) -> None:
        if not before:
            return
        if before["effect"] and not before["effect"].startswith("*"):      # "*Static*" and the like can't be picked
            self._put("effects", {"select": before["effect"]})
        self._put("state", {"on": {"value": before["on"]}, "brightness": {"value": before["brightness"], "duration": 0}})
