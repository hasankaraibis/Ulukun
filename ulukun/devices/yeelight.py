"""Yeelight lamps (Yeelight "Inter-Operation Specification"). "LAN Control" must be on in the Yeelight app.

  * finding:  an SSDP-like question to 239.255.255.250:1982; the answer lists id, address, model and name
  * colors:   JSON lines over TCP: {"id": 1, "method": "set_scene", "params": ["color", 0xRRGGBB, 1..100]}
A lamp takes only about one such command a second. In "music mode" it connects to us and takes as many as we like.
For that, Windows must let the lamp through; if it doesn't, colors change once a second.
"""
from __future__ import annotations

import json
import logging
import socket
import time

from ..colors import split_level
from . import net
from .family import Found, NetDevice

TYPE, TITLE = "yeelight", "Yeelight"
GROUP, GROUP_PORT = "239.255.255.250", 1982
log = logging.getLogger("ulukun.lights")


def probes() -> list[net.Probe]:
    text = f'M-SEARCH * HTTP/1.1\r\nHOST: {GROUP}:{GROUP_PORT}\r\nMAN: "ssdp:discover"\r\nST: wifi_bulb\r\n'
    return [net.Probe(text.encode(), GROUP, GROUP_PORT)]


def reply(data: bytes, ip: str) -> Found | None:
    head = {k.strip().lower(): v.strip() for k, _c, v in
            (line.partition(":") for line in data.decode("utf-8", "replace").splitlines())}
    if not head.get("location", "").startswith("yeelight://"):
        return None
    host, _c, port = head["location"][11:].partition(":")
    color = "set_rgb" in head.get("support", "")
    name = head.get("name") or f"Yeelight {head.get('model', 'lamp')}"
    entry = {"type": TYPE, "id": f"yeelight:{head['id']}", "name": name, "address": host, "port": int(port or 55443),
             "color": color}
    return Found(TYPE, entry["id"], name, f"Wi-Fi {host}", entry, note="" if color else "white light only")


def open(entry: dict, cfg: dict) -> "Yeelight":                  # noqa: A001
    return Yeelight(entry)


class Yeelight(NetDevice):
    VENDOR = TITLE
    FAST, SLOW = 20.0, 0.9                                      # colors per second with and without music mode

    def __init__(self, entry: dict) -> None:
        super().__init__(entry)
        self._c: socket.socket | None = None                    # our connection to the lamp
        self._music: socket.socket | None = None                # the lamp's connection to us
        self._n = 0

    def _call(self, method: str, *params) -> None:
        self._n += 1
        line = json.dumps({"id": self._n, "method": method, "params": list(params)}).encode() + b"\r\n"
        (self._music or self._c).sendall(line)

    def _answer(self, timeout: float = 2.0) -> dict:
        """The answer to the last command; status messages in between are skipped."""
        self._c.settimeout(timeout)
        text = b""
        while True:
            try:
                part = self._c.recv(4096)
            except TimeoutError:
                part = b""
            if not part:
                raise OSError("The lamp doesn't answer. Is LAN Control on in the Yeelight app?")
            text += part
            *lines, text = text.split(b"\r\n")
            for line in lines:
                msg = json.loads(line)
                if msg.get("id") == self._n:
                    return msg

    def _hello(self) -> None:
        try:
            self._c = socket.create_connection((self.address, self.entry["port"]), 3)
        except OSError as e:
            raise OSError("No connection. Is the lamp switched on, and LAN Control on in the Yeelight app?") from e
        keys = ("power", "bright", "color_mode", "rgb", "ct")
        self._call("get_prop", *keys)
        self.remember(dict(zip(keys, self._answer().get("result") or [])))
        self._start_music()
        if self._music:                                          # the lamp drops this one now
            self._c.close()
        self.MAX_FPS = self.FAST if self._music else self.SLOW

    def _start_music(self) -> None:
        mine = self._c.getsockname()[0]
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((mine, 0))
                s.listen(1)
                s.settimeout(2.5)
                self._call("set_music", 1, mine, s.getsockname()[1])
                while True:
                    c, (ip, _port) = s.accept()
                    if ip == self._c.getpeername()[0]:
                        break
                    c.close()
                c.settimeout(2)
                c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                self._music = c
            except OSError as e:
                log.info("%s: no fast mode (%s), so colors change about once a second", self.info.name, e or "refused")

    def _ping(self) -> None:
        if self._music is None:                                  # in music mode a lost connection shows by itself
            with socket.create_connection((self.address, self.entry["port"]), 3):
                pass

    def _drain(self) -> None:
        """The lamp reports every change. Throw that away, or the connection gets stuck."""
        s = self._music or self._c
        s.setblocking(False)
        try:
            while s.recv(4096):
                pass
            raise OSError("The lamp closed the connection.")
        except BlockingIOError:
            s.settimeout(2)

    def _bye(self) -> None:
        for s in (self._music, self._c):
            if s:
                s.close()
        self._music = self._c = None

    def _send(self, c) -> None:
        if self._c is None:
            return
        self._drain()
        if not self._is_new(c):
            return
        if not c.any():
            self._call("set_power", "off", "smooth", 100)
            return
        pure, level = split_level(c[0])
        bright = max(1, round(level * 100))
        if self.entry.get("color", True):
            r, g, b = (int(v) for v in (pure * 255).round())
            self._call("set_scene", "color", max(1, r << 16 | g << 8 | b), bright)
        else:
            self._call("set_scene", "ct", 2700 + int(3800 * float(pure[2])), bright)

    def _restore(self, before) -> None:
        if not before:
            return
        bright = int(before.get("bright") or 50)
        if before.get("power") == "off":
            self._call("set_power", "off", "smooth", 300)
        elif before.get("color_mode") == "1":
            self._call("set_scene", "color", int(before.get("rgb") or 0xFFFFFF), bright)
        else:
            self._call("set_scene", "ct", int(before.get("ct") or 4000), bright)
        time.sleep(0.1)                                          # let it arrive before the connection closes
