"""LED strips on a USB board you built or flashed yourself (Arduino, ESP32 with WLED, ...). The board can't say what it is,
so the user picks the port, the number of LEDs and one of the two common languages:

  Adalight   "Ada" <count - 1: 2 bytes> <both bytes xor 55> R G B ...
  TPM2       C9 DA <size: 2 bytes> R G B ... 36
"""
from __future__ import annotations

import time

import numpy as np
import serial
from serial.tools import list_ports

from .base import DeviceInfo, PlacedDevice
from .pixels import ORDERS
from .serial_strip import USB_CHIPS, port_id  # noqa: F401

TYPE, TITLE = "usbleds", "USB LED controller (Adalight, TPM2)"
PROTOCOLS = ["Adalight", "TPM2"]
SPEEDS = ["115200", "230400", "460800", "500000", "921600", "1000000", "1500000", "2000000"]


def ports() -> list[tuple[str, str]]:
    """[(how to recognize it again, text for the user)] of all serial USB devices."""
    return [(port_id(p), f"{p.device}: {p.description}") for p in list_ports.comports() if p.vid is not None]


def entry_for(port: str, protocol: str, count: int, speed: int = 115200, order: str = "RGB") -> dict:
    if protocol not in PROTOCOLS or order not in ORDERS:
        raise ValueError("Unknown protocol or color order.")
    return {"type": TYPE, "id": "usbleds:" + port, "name": "USB LEDs", "port": port, "protocol": protocol,
            "count": int(count), "speed": int(speed), "order": order}


def open(entry: dict, cfg: dict) -> "UsbLeds":                   # noqa: A001
    return UsbLeds(entry)


class UsbLeds(PlacedDevice):
    OPENS_SLOWLY = True
    REOPEN_SLOWEST = 15.0

    def __init__(self, entry: dict) -> None:
        super().__init__("line", entry["count"])
        self.entry = entry
        self.order = [entry["order"].index(x) for x in "RGB"]
        self.info = DeviceInfo(key=entry["id"], name=entry["name"], vendor="USB", kind="LED Strip", location="USB",
                               experimental=True)
        # 10 bits travel per byte
        self.MAX_FPS = min(60.0, entry["speed"] / 10 / (6 + 3 * entry["count"]) * 0.9)
        self._ser: serial.Serial | None = None

    def _open(self) -> None:
        p = next((p for p in list_ports.comports() if port_id(p) == self.entry["port"]), None)
        if p is None:
            raise OSError("It isn't plugged in.")
        s = serial.Serial(baudrate=self.entry["speed"], timeout=0.1, write_timeout=2.0)
        s.dtr = s.rts = False                                    # don't restart the board
        s.port = p.device
        try:
            s.open()
        except serial.SerialException as e:
            raise OSError(f"Another app is using {p.device}." if "PermissionError" in str(e) else str(e)) from e
        time.sleep(0.2)
        s.reset_input_buffer()
        self._ser = s

    def _close(self) -> None:
        s, self._ser = self._ser, None
        if s:
            s.close()

    def frame(self, c: np.ndarray) -> bytes:
        out = np.empty_like(c)
        out[:, self.order] = c
        data = out.tobytes()
        if self.entry["protocol"] == "TPM2":
            return b"\xc9\xda" + len(data).to_bytes(2, "big") + data + b"\x36"
        hi, lo = (len(c) - 1) >> 8, (len(c) - 1) & 255
        return b"Ada" + bytes((hi, lo, hi ^ lo ^ 0x55)) + data

    def _write(self, colors) -> None:
        if self._ser is None:
            return
        c = self.fit(colors)
        if self._is_new(c, 0.5):                                 # many boards go dark when nothing comes
            self._ser.reset_input_buffer()
            self._ser.write(self.frame(c))
