"""Any LED controller that understands one of the open network protocols for LEDs and stage light, by its address:

  DDP      UDP port 4048. 41 <counter 1..15> 0B 01 <first byte: 4> <length: 2> R G B ...     (3waylabs.com/ddp)
  sACN     ANSI E1.31, UDP port 5568: packets for a "universe" of 512 values = 170 LEDs
  Art-Net  UDP port 6454 (art-net.org.uk): the same idea with another header

Such controllers (Falcon, ESPixelStick, Pixelblaze, ESPHome, DMX boxes ...) don't say how many LEDs they have, so the
user enters that.
"""
from __future__ import annotations

import socket
import struct
import uuid

import numpy as np

from .family import NetDevice

TYPE, TITLE = "pixels", "LED controller (DDP, sACN, Art-Net)"
PROTOCOLS = ["DDP", "sACN (E1.31)", "Art-Net"]
ORDERS = ["RGB", "GRB", "BGR", "RBG", "GBR", "BRG"]
PORTS = {"DDP": 4048, "sACN (E1.31)": 5568, "Art-Net": 6454}
PER_UNIVERSE = 170             # LEDs; 510 of the 512 values
PER_DDP = 480
KEEP_ALIVE = 0.8               # these controllers go dark (or back to their own show) when nothing comes


def entry_for(protocol: str, address: str, count: int, order: str = "RGB", universe: int = 1) -> dict:
    if protocol not in PROTOCOLS or order not in ORDERS:
        raise ValueError("Unknown protocol or color order.")
    return {"type": TYPE, "id": f"pixels:{address}:{PORTS[protocol]}:{int(universe)}", "name": f"LEDs at {address}",
            "address": address, "protocol": protocol, "count": int(count), "order": order, "universe": int(universe)}


def open(entry: dict, cfg: dict) -> "Pixels":                    # noqa: A001
    return Pixels(entry)


def ddp(n: int, first: int, data: bytes, last: bool) -> bytes:
    return struct.pack(">4BIH", 0x41 if last else 0x40, n % 15 + 1, 0x0B, 1, first, len(data)) + data


def sacn(n: int, universe: int, data: bytes, sender: bytes, name: bytes = b"Ulukun") -> bytes:
    dmp = struct.pack(">HBBHHH", 0x7000 | 11 + len(data), 2, 0xA1, 0, 1, len(data) + 1) + b"\0" + data
    frame = struct.pack(">HI64sBHBBH", 0x7000 | 77 + len(dmp), 2, name, 100, 0, n & 255, 0, universe) + dmp
    return (struct.pack(">HH12sHI16s", 16, 0, b"ASC-E1.17", 0x7000 | 22 + len(frame), 4, sender) + frame)


def artnet(n: int, universe: int, data: bytes) -> bytes:
    data += b"\0" * (len(data) % 2)                              # the length must be even
    return b"Art-Net\0" + struct.pack("<H", 0x5000) + struct.pack(">HBB", 14, n % 255 + 1, 0) \
        + struct.pack("<H", universe) + struct.pack(">H", len(data)) + data


class Pixels(NetDevice):
    KIND, VENDOR, HAS_OWN_LIGHT = "LED Strip", "DDP / sACN / Art-Net", False

    def __init__(self, entry: dict) -> None:
        super().__init__(entry, "line", entry["count"])
        self.protocol = entry["protocol"]
        self.order = [entry["order"].index(x) for x in "RGB"]    # where red, green and blue go
        self._s: socket.socket | None = None
        self._n = 0
        self._me = uuid.uuid4().bytes

    def _hello(self) -> None:
        """These protocols have no answers, so all we can check is the address."""
        try:
            self._s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._s.connect((self.address, PORTS[self.protocol]))
        except OSError as e:
            raise OSError(f"{self.address} isn't an address in your network.") from e

    def _ping(self) -> None: ...

    def _bye(self) -> None:
        if self._s:
            self._s.close()
            self._s = None

    def _send(self, c) -> None:
        if self._s is None or not self._is_new(c, KEEP_ALIVE):
            return
        out = np.empty_like(c)
        out[:, self.order] = c
        data = out.tobytes()
        self._n += 1
        try:
            if self.protocol == "DDP":
                step = PER_DDP * 3
                for first in range(0, len(data), step):
                    self._s.send(ddp(self._n, first, data[first:first + step], first + step >= len(data)))
                return
            step = PER_UNIVERSE * 3
            for i, first in enumerate(range(0, len(data), step)):
                u = self.entry["universe"] + i
                part = data[first:first + step]
                self._s.send(sacn(self._n, u, part, self._me) if self.protocol.startswith("sACN")
                             else artnet(self._n, u, part))
        except ConnectionError as e:                             # "nobody listens there"
            raise OSError(f"Nothing at {self.address} listens for {self.protocol}.") from e
