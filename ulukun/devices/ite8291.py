"""Laptop keyboards with an ITE 8291 light controller, revision 2 (USB 048D:CE00): 4 zones, left to right.

Every command is a 9-byte HID feature report that starts with report id 0x00:
  * direct mode:  00 08 02 01 00 <brightness 0..0x32> 08 00 00
  * zone color:   00 14 00 <zone 1..4> <R> <G> <B> 00 00      (applies immediately)
  * which mode?   00 88 00 ..  then read a feature report: 00 88 <02> <effect> <speed> <brightness> ..
                  effect 01 = direct mode, anything else = one of the keyboard's own effects
The direct mode and zone color commands were learned from the OpenRGB project (GPL-2.0-or-later), openrgb.org.

The keyboard ignores zone colors unless it is in direct mode. It leaves direct mode when the laptop sleeps or
when the laptop's own control center starts and applies its own effect. So Ulukun asks every few seconds and
takes the keyboard back when needed.

Other revisions of this chip share the USB id but speak a different language (e.g. one light per key), so
only revision 2 is used.
"""
from __future__ import annotations

import logging
import time

import hid
import numpy as np

from .base import Device, DeviceInfo, Led

VID, PID, REVISION = 0x048D, 0xCE00, 0x0002
ZONES = 4
MAX_BRIGHTNESS = 0x32
DIRECT = 0x01
CHECK_EVERY = 2.0       # seconds between "are you still in direct mode?" questions (takes about 2 ms)


def find_path() -> bytes | None:
    for d in hid.enumerate(VID, PID):
        if d["usage_page"] == 0xFF12 and d["release_number"] == REVISION:
            return d["path"]
    return None


class FourZoneKeyboard(Device):
    def __init__(self, path: bytes) -> None:
        super().__init__()
        self.path = path
        self.leds = [Led(x=(i + 0.5) / ZONES, y=0.5, side="area", sx=(i + 0.5) / ZONES, sy=0.8,
                         name=f"Zone {i + 1}") for i in range(ZONES)]
        self.info = DeviceInfo(key="ite8291:laptop", name="Laptop keyboard", vendor="ITE 8291",
                               kind="Keyboard", location="USB HID 048D:CE00",
                               notes="Ulukun takes the keyboard back if the laptop's "
                                     "own control center changes it.")
        self._dev = None
        self._last: np.ndarray | None = None
        self._checked = 0.0
        self._logged = -1e9

    def _report(self, *b: int) -> None:
        self._dev.send_feature_report(bytes((0,) + b + (0,) * (8 - len(b))))

    def _open(self) -> None:
        self._dev = hid.device()
        self._dev.open_path(self.path)
        self._take_control()

    def _take_control(self) -> None:
        self._report(0x08, 0x02, DIRECT, 0x00, MAX_BRIGHTNESS, 0x08)  # direct mode, full brightness
        self._last = None                                             # send every zone again
        self._checked = time.monotonic()

    def _effect(self) -> int | None:
        """The effect the keyboard is running (DIRECT = it shows our colors), None if it didn't say."""
        self._report(0x88)
        r = self._dev.get_feature_report(0, 9)
        # another program's command can land in between; then this isn't the answer to our question
        return r[3] if len(r) >= 4 and r[1] == 0x88 else None

    def _keep_control(self) -> None:
        now = time.monotonic()
        if now - self._checked < CHECK_EVERY:
            return
        self._checked = now
        effect = self._effect()
        if effect in (None, DIRECT):
            return
        self._take_control()
        if now - self._logged > 60:
            self._logged = now
            logging.getLogger("ulukun.device").info(
                "%s: was running its own effect (%d), took it back", self.info.name, effect)

    def _close(self) -> None:
        if self._dev:
            self._dev.close()
            self._dev = None

    def _write(self, colors: np.ndarray) -> None:
        if self._dev is None:
            return
        self._keep_control()
        c = np.asarray(colors, np.uint8)
        for z in range(ZONES):
            if self._last is None or not np.array_equal(c[z], self._last[z]):
                self._report(0x14, 0x00, z + 1, int(c[z, 0]), int(c[z, 1]), int(c[z, 2]))
        self._last = c.copy()
