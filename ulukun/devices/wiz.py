"""WiZ lamps (also sold as "Philips Smart LED" with Wi-Fi). They talk JSON over UDP port 38899.

  {"method": "setPilot", "params": {"state": true, "r": 255, "g": 120, "b": 0, "dimming": 80}}      dimming 10..100
Lamps with the newest firmware accept changes only with a signature made from a key that the WiZ app can export.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import socket
import time

import numpy as np

from .. import secret
from ..colors import split_level
from . import net
from .family import Found, NetDevice

TYPE, TITLE, PORT = "wiz", "WiZ", 38899
SIGNATURE = ("This lamp accepts changes only with its home's key. In the WiZ app, export your home for local integration "
             "and enter the \"udp_signing_key\" from that file on the Devices page.")
STATE = ("state", "sceneId", "r", "g", "b", "c", "w", "temp", "dimming", "speed")


def command(method: str, params: dict, key: str = "") -> bytes:
    msg = {"method": method, "params": params}
    if key:
        params = {**params, "sigTs": int(time.time())}
        text = json.dumps(params, separators=(",", ":")).encode()
        sign = hmac.new(bytes.fromhex(key), text, hashlib.sha256).digest()
        msg = {"method": method, "env": "pro", "params": params, "hmac": base64.b64encode(sign).decode()}
    return json.dumps(msg, separators=(",", ":")).encode()


def probes() -> list[net.Probe]:
    """"register": false = only say hello; the lamp sends nothing afterwards. (phoneIp and phoneMac must be there.)"""
    hello = command("registration", {"phoneIp": "1.2.3.4", "phoneMac": "AAAAAAAAAAAA", "register": False, "id": "1"})
    return [net.Probe(hello, net.EVERYONE, PORT)]


def reply(data: bytes, ip: str) -> Found | None:
    msg = json.loads(data)
    if msg.get("method") != "registration":
        return None
    mac = str(msg["result"]["mac"])
    entry = {"type": TYPE, "id": f"wiz:{mac}", "name": f"WiZ lamp {mac[-4:].upper()}", "address": ip, "color": True}
    return Found(TYPE, entry["id"], entry["name"], f"Wi-Fi {ip}", entry)


def complete(f: Found) -> None:
    answer = net.ask(f.entry["address"], PORT, command("getSystemConfig", {}), lambda d: b"getSystemConfig" in d)
    model = str(json.loads(answer).get("result", {}).get("moduleName", ""))
    f.entry["color"] = "RGB" in model or not model
    if "SOCKET" in model:
        f.note = "this is a plug, not a light"
    elif not f.entry["color"]:
        f.note = "white light only"


def open(entry: dict, cfg: dict) -> "Wiz":                       # noqa: A001
    return Wiz(entry)


def pilot(rgb, color: bool = True) -> dict:
    """The parameters that make the lamp show this color."""
    if not np.any(rgb):
        return {"state": False}
    pure, level = split_level(rgb)
    percent = max(10, round(level * 100))                        # it can't dim below 10 %: darker colors do the rest
    if not color:
        return {"state": True, "dimming": percent, "temp": int(np.clip(2200 + 4300 * float(pure[2]), 2200, 6500))}
    r, g, b = (int(round(v)) for v in pure * 255 * min(1.0, level * 10))
    return {"state": True, "r": r, "g": g, "b": b, "dimming": percent}


class Wiz(NetDevice):
    MAX_FPS, VENDOR = 12.0, TITLE

    def __init__(self, entry: dict) -> None:
        super().__init__(entry)
        self._s: socket.socket | None = None

    @property
    def key(self) -> str:
        return secret.show(self.entry["key"]) if self.entry.get("key") else ""

    def _hello(self) -> None:
        now = self._ask_state()
        self.remember({k: now[k] for k in STATE if k in now})
        self._key = self.key
        self._s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._s.connect((self.address, PORT))
        self._s.setblocking(False)

    def _ask_state(self) -> dict:
        msg = json.loads(net.ask(self.address, PORT, command("getPilot", {}), lambda d: b"getPilot" in d))
        return msg.get("result") or {}

    def _ping(self) -> None:
        self._ask_state()

    def _bye(self) -> None:
        if self._s:
            self._s.close()
            self._s = None

    def _send(self, c) -> None:
        if self._s is None:
            return
        self._listen()
        if self._is_new(c, 10.0 if c.any() else 0):
            self._s.send(command("setPilot", pilot(c[0], self.entry.get("color", True)), self._key))

    def _listen(self) -> None:
        """The lamp answers every message; look whether it refused one."""
        while True:
            try:
                code = (json.loads(self._s.recv(2048)).get("error") or {}).get("code")
            except (BlockingIOError, ConnectionError):
                return
            except (ValueError, AttributeError):
                continue
            if code in (-32602, -32605):
                raise OSError(SIGNATURE)

    def _restore(self, before) -> None:
        if before:
            before = {k: v for k, v in before.items() if not (k == "sceneId" and not v)}
            self._s.send(command("setPilot", before, self._key))
