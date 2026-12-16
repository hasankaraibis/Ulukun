"""G213 gaming keyboard (USB 046D:C336): 5 light zones, left to right.

20-byte HID reports on the interface with usage page 0xFF43 / usage 0x0602:
    11 FF 0C 3A <zone 1..5, 0 = all> 01 <R> <G> <B> 02 00..00
The keyboard answers each command; the answer is read so its queue never fills.

The keyboard maker's own app may change the colors too; close it or switch off its lighting control.
"""
from __future__ import annotations

import time

import hid
import numpy as np

from .base import Device, DeviceInfo, Led

VID, PID = 0x046D, 0xC336
ZONES = 5
RESEND_EVERY = 5.0      # seconds; see _write


def find_path() -> bytes | None:
    for d in hid.enumerate(VID, PID):
        if d["usage_page"] == 0xFF43 and d["usage"] == 0x0602:
            return d["path"]
    return None


class G213Keyboard(Device):
    def __init__(self, path: bytes, serial_no: str = "") -> None:
        super().__init__()
        self.path = path
        # 5 zones across the keyboard; screen anchor = bottom strip of the screen
        self.leds = [Led(x=(i + 0.5) / ZONES, y=0.5, side="area", sx=(i + 0.5) / ZONES, sy=0.75,
                         name=f"Zone {i + 1}") for i in range(ZONES)]
        self.info = DeviceInfo(key=f"g213:{serial_no or 'default'}", name="G213 keyboard", vendor="USB",
                               kind="Keyboard", location="USB HID", experimental=True,
                               notes="If the colors don't follow, close the keyboard maker's own app.")
        self._dev = None
        self._last: np.ndarray | None = None
        self._full = 0.0

    def _open(self) -> None:
        self._dev = hid.device()
        self._dev.open_path(self.path)
        self._dev.set_nonblocking(False)
        self._last = None

    def _close(self) -> None:
        if self._dev:
            self._dev.close()
            self._dev = None

    def _send(self, zone: int, r: int, g: int, b: int) -> None:
        buf = bytes([0x11, 0xFF, 0x0C, 0x3A, zone, 0x01, r, g, b, 0x02]) + bytes(10)
        self._dev.write(buf)
        self._dev.read(20, 50)  # drain the acknowledgement (timeout ms)

    def _write(self, colors: np.ndarray) -> None:
        if self._dev is None:
            return
        c = np.asarray(colors, np.uint8)
        # a steady color is sent only once, so if another app or waking up from sleep changed the keyboard it would
        # stay wrong for good: send everything again now and then
        if time.monotonic() - self._full >= RESEND_EVERY:
            self._last, self._full = None, time.monotonic()
        if self._last is not None and np.array_equal(c, self._last):
            return  # nothing changed; HID commands are slow, skip
        if (c == c[0]).all():
            self._send(0, *map(int, c[0]))  # zone 0 = whole keyboard in one command
        else:
            for z in range(ZONES):
                if self._last is None or not np.array_equal(c[z], self._last[z]):
                    self._send(z + 1, *map(int, c[z]))
        self._last = c.copy()
