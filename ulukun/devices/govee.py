"""Govee lights with a "LAN Control" switch in the Govee Home app (it must be on).

  * finding:  {"msg": {"cmd": "scan", ...}} to 239.255.255.250:4001; lights answer to our port 4002
  * control:  JSON to port 4003 of the light: turn, brightness (1..100), colorwc
  * several colors at once: the "razer" message, a small binary packet in base64. It isn't documented by Govee and not
    every light knows it, so it is used only if the user says the light has several sections.
"""
from __future__ import annotations

import base64
import json
import socket
from functools import reduce

from ..colors import split_level
from . import net
from .family import Found, NetDevice

TYPE, TITLE = "govee", "Govee"
GROUP, ASK_PORT, MY_PORT, PORT = "239.255.255.250", 4001, 4002, 4003


def msg(cmd: str, **data) -> bytes:
    return json.dumps({"msg": {"cmd": cmd, "data": data}}).encode()


def probes() -> list[net.Probe]:
    return [net.Probe(msg("scan", account_topic="reserve"), GROUP, ASK_PORT, MY_PORT)]


def reply(data: bytes, ip: str) -> Found | None:
    m = json.loads(data)["msg"]
    if m["cmd"] != "scan":
        return None
    d = m["data"]
    sku = str(d.get("sku") or "light")
    entry = {"type": TYPE, "id": "govee:" + d["device"].replace(":", "").lower(), "name": f"Govee {sku}",
             "address": str(d.get("ip") or ip), "sections": 1}
    return Found(TYPE, entry["id"], entry["name"], f"Wi-Fi {entry['address']}", entry)


def open(entry: dict, cfg: dict) -> "Govee":                     # noqa: A001
    return Govee(entry)


def packet(*body: int) -> str:
    """BB <length hi lo> <body> <xor of everything before>, as text"""
    b = [0xBB, (len(body) - 1) >> 8, (len(body) - 1) & 255, *body]
    return base64.b64encode(bytes([*b, reduce(lambda x, y: x ^ y, b)])).decode()


class Govee(NetDevice):
    MAX_FPS, VENDOR = 10.0, TITLE
    LIVE_AGAIN = 20.0                                            # it forgets the live mode after a minute

    def __init__(self, entry: dict) -> None:
        n = int(entry.get("sections") or 1)
        super().__init__(entry, "line" if n > 1 else "point", n)
        self.MAX_FPS = 25.0 if n > 1 else 10.0
        self._s: socket.socket | None = None
        self._on, self._level, self._live_at = None, None, -1e9

    def _hello(self) -> None:
        self._s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._s.connect((self.address, PORT))
        self._on = self._level = None
        self._live_at = -1e9
        self._ping()

    def _ping(self) -> None:
        """Ask for its state. The answer goes to our port 4002, whichever port the question came from."""
        mine = self._s.getsockname()[0]
        try:
            s = net.udp(mine, MY_PORT)
        except OSError:
            return                                               # another program or search uses the port: ask later
        with s:
            s.settimeout(0.7)
            for _ in range(3):
                s.sendto(msg("devStatus"), (self.address, PORT))
                try:
                    while True:
                        data, (ip, _p) = s.recvfrom(8192)
                        if ip != self.address:
                            continue
                        m = json.loads(data)["msg"]
                        if m["cmd"] == "devStatus":
                            d = m["data"]
                            self.remember({"on": d.get("onOff", 1), "level": d.get("brightness", 100), "color": d.get("color"),
                                           "kelvin": d.get("colorTemInKelvin", 0)})
                            return
                except (TimeoutError, ConnectionError, ValueError, KeyError, TypeError):
                    continue
        raise OSError("It doesn't answer. Is it plugged in, and LAN Control on in the Govee Home app?")

    def _bye(self) -> None:
        if self._s:
            self._s.close()
            self._s = None

    def _tell(self, cmd: str, **data) -> None:
        self._s.send(msg(cmd, **data))

    def _send(self, c) -> None:
        if self._s is None or not self._is_new(c, self.LIVE_AGAIN if c.any() else 0):
            return
        on = bool(c.any())
        if on != self._on:
            self._on = on
            self._tell("turn", value=int(on))
        if not on:
            self._live_at = -1e9
            return
        if self.count > 1:
            if self._sent_at - self._live_at > self.LIVE_AGAIN - 1:
                self._live_at = self._sent_at
                self._tell("brightness", value=100)
                self._tell("razer", pt=packet(0xB1, 1))
            self._tell("razer", pt=packet(0xB0, 1, self.count, *c.tobytes()))
            return
        pure, level = split_level(c[0])
        percent = max(1, round(level * 100))
        if percent != self._level:
            self._level = percent
            self._tell("brightness", value=percent)
        r, g, b = (int(v) for v in (pure * 255).round())
        self._tell("colorwc", color={"r": r, "g": g, "b": b}, colorTemInKelvin=0)

    def _restore(self, before) -> None:
        if self.count > 1:
            self._tell("razer", pt=packet(0xB1, 0))
        if before:
            if before.get("color"):
                self._tell("colorwc", color=before["color"], colorTemInKelvin=before.get("kelvin") or 0)
            self._tell("brightness", value=before["level"])
            self._tell("turn", value=before["on"])
