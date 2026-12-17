"""Wi-Fi LED controllers and bulbs for the "Magic Home" app, sold under dozens of names (Zengge / LEDENET).

  * finding:  "HF-A11ASSISTHREAD" to everyone on UDP port 48899; the answer is "<ip>,<MAC>,<model>"
  * control:  TCP port 5577. 81 8A 8B asks for its state; the second byte of the answer is the kind of controller,
              and each kind wants colors in its own form. Messages end with the sum of all bytes before.
The first byte 41 means "don't store this color", so the memory of the lamp doesn't wear out.
"""
from __future__ import annotations

import socket

from . import net
from .family import Found, NetDevice

TYPE, TITLE, PORT, ASK_PORT = "magichome", "Magic Home", 5577, 48899
FIRST = (0x01,)                                                  # the very first controllers: no sums
FIVE_COLORS = (0x07, 0x0E, 0x1E, 0x25, 0x35, 0xA1)               # red, green, blue, warm and cold white: one byte more
WITH_WHITE = (0x04, 0x08, 0x33, 0x81)                            # 00 = color and white together, F0 = color only
EFFECTS = (0xA2,)                                                # controllers for strips with a chip in every LED ...
WRAPPED = (0xA3, 0xA4, 0xA6, 0xA7)                               # ... the newer ones want it in an envelope
NO_COLOR = (0x02, 0x03, 0x09, 0x16, 0x17, 0x18, 0x19, 0x1C, 0x1D, 0x21, 0x41, 0x52, 0x62, 0x93, 0x94, 0x95, 0x96, 0x97,
            0xE1, 0xE2)


def probes() -> list[net.Probe]:
    return [net.Probe(b"HF-A11ASSISTHREAD", net.EVERYONE, ASK_PORT)]


def reply(data: bytes, ip: str) -> Found | None:
    parts = data.decode("ascii").strip().split(",")
    if len(parts) < 2 or len(parts[1]) != 12:
        return None
    mac = parts[1].lower()
    entry = {"type": TYPE, "id": f"magichome:{mac}", "name": f"LED controller {mac[-4:].upper()}", "address": ip}
    return Found(TYPE, entry["id"], entry["name"], f"Wi-Fi {ip}", entry, note=", ".join(p for p in parts[2:] if p))


def complete(f: Found) -> None:
    model = _ask(f.entry["address"])[1]
    f.entry["model"] = model
    if model in NO_COLOR:
        f.note = "has no colors"


def open(entry: dict, cfg: dict) -> "MagicHome":                 # noqa: A001
    return MagicHome(entry)


def summed(*b: int) -> bytes:
    return bytes([*b, sum(b) & 255])


def _ask(ip: str) -> bytes:
    """The state: 81 <kind> <23 = on, 24 = off> <effect> <..> <speed> R G B W <version> ..."""
    with socket.create_connection((ip, PORT), 3) as s:
        s.settimeout(1.5)
        for question, size in ((summed(0x81, 0x8A, 0x8B), 14), (bytes((0xEF, 0x01, 0x77)), 11)):
            s.sendall(question)
            got = b""
            try:
                while len(got) < size and (part := s.recv(64)):
                    got += part
            except TimeoutError:
                continue
            if got[:1] == b"\x81" and len(got) >= 10:
                return got
            if got[:1] == b"\x66":                               # the first generation answers the second question
                return bytes((0x81, 0x01)) + got[2:]
    raise OSError("It doesn't answer. Is it switched on?")


class MagicHome(NetDevice):
    MAX_FPS, VENDOR = 15.0, TITLE

    def __init__(self, entry: dict) -> None:
        super().__init__(entry)
        self._s: socket.socket | None = None
        self._n, self._on = 0, None

    def _hello(self) -> None:
        state = _ask(self.address)
        self.model = self.entry["model"] = state[1]
        self.remember({"on": state[2] == 0x23, "rgb": list(state[6:9])})
        self._s = socket.create_connection((self.address, PORT), 3)
        self._s.settimeout(2)
        self._s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._on = None

    def _ping(self) -> None:
        _ask(self.address)

    def _bye(self) -> None:
        if self._s:
            self._s.close()
            self._s = None

    def _power(self, on: bool) -> bytes:
        if self.model in FIRST:
            return bytes((0xCC, 0x23 if on else 0x24, 0x33))
        return self._wrap(summed(0x71, 0x23 if on else 0x24, 0x0F))

    def _color(self, r: int, g: int, b: int) -> bytes:
        if self.model in FIRST:
            return bytes((0x56, r, g, b, 0xAA))
        if self.model in EFFECTS + WRAPPED:
            return self._wrap(summed(0x41, 0x01, r, g, b, 0, 0, 0, 0x60, 0xFF, 0, 0))
        if self.model in FIVE_COLORS:
            return summed(0x41, r, g, b, 0, 0, 0xF0, 0x0F)
        return summed(0x41, r, g, b, 0, 0 if self.model in WITH_WHITE else 0xF0, 0x0F)

    def _wrap(self, b: bytes) -> bytes:
        if self.model not in WRAPPED:
            return b
        self._n = (self._n + 1) & 255
        return summed(0xB0, 0xB1, 0xB2, 0xB3, 0, 1, 1, self._n, len(b) >> 8, len(b) & 255, *b)

    def _send(self, c) -> None:
        if self._s is None:
            return
        self._s.setblocking(False)                               # it answers now and then; nobody needs that
        try:
            if self._s.recv(1024) == b"":
                raise OSError("The controller closed the connection.")
        except BlockingIOError:
            pass
        self._s.settimeout(2)
        if not self._is_new(c):
            return
        on = bool(c.any())
        if on:
            self._s.sendall(self._color(*map(int, c[0])))
        if on != self._on:
            self._on = on
            self._s.sendall(self._power(on))

    def _restore(self, before) -> None:
        if before:
            self._s.sendall(self._color(*before["rgb"]))
            self._s.sendall(self._power(before["on"]))
