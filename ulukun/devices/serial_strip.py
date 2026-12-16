"""USB LED strips for the edges of a monitor (model numbers SK0xxx, tested with SK0127).

They show up as a USB serial port (CH340 / CP210x chip), 115200 baud, 8N1:
  * the strip says who it is:  send "Moni-A" -> "SK0127," + 7 serial number bytes + CR LF
  * colors:  "Ada" + 00 + LED count (high byte, low byte) + count x (R, G, B)
    This looks like the common Adalight format, but the three bytes after "Ada" are different: here the last one
    is the number of LEDs. With Adalight's own bytes only the first part of the strip lights up.
"""
from __future__ import annotations

import logging
import time

import numpy as np
import serial
from serial.tools import list_ports

from .base import Device, DeviceInfo, Led

log = logging.getLogger("ulukun.device")

BAUD = 115200
USB_CHIPS = (0x1A86, 0x10C4)      # makers of the USB chips in these strips: CH340 and CP210x
MAX_PER_SIDE = 200

CORNERS = ["Bottom left", "Top left", "Top right", "Bottom right"]          # clockwise order
DIRECTIONS = ["Clockwise", "Counterclockwise"]
DEFAULT_LAYOUT = {"left": 17, "top": 30, "right": 18, "bottom": 0,          # an SK0127 on a 24-27 inch monitor
                  "start": CORNERS[0], "direction": DIRECTIONS[0]}


def _open_port(port: str, timeout: float) -> serial.Serial:
    s = serial.Serial(baudrate=BAUD, timeout=timeout, write_timeout=1.0)
    # set before opening: a pulse on these lines restarts some other USB devices (development boards, 3D printers)
    s.dtr = False
    s.rts = False
    s.port = port
    s.open()
    return s


def probe_port(port: str, timeout: float = 0.6) -> tuple[str, str] | None:
    """Return (model, serial_hex) if a strip answers on this port. Raises PermissionError if it's in use."""
    try:
        with _open_port(port, timeout) as s:
            time.sleep(0.05)
            s.reset_input_buffer()
            s.write(b"Moni-A")
            reply = s.read_until(b"\r\n", 64)
    except (serial.SerialException, OSError) as e:
        if isinstance(e, PermissionError) or "PermissionError" in str(e):
            raise PermissionError(port) from e
        return None
    if not reply.startswith(b"SK") or b"," not in reply:
        return None
    model, rest = reply.split(b",", 1)
    return model.decode("ascii", "replace"), rest.rstrip(b"\r\n").hex().upper()


def port_id(p) -> str:
    """Recognizes the same USB device in the same USB socket again."""
    return f"{p.vid or 0:04X}:{p.pid or 0:04X}:{p.serial_number or p.location or p.device}"


def detect(memory: dict) -> tuple[list[tuple[str, str, str]], list[str]]:
    """Look for strips. Returns ([(port, model, serial)], [ports another app is using]).

    Only ports with a matching USB chip are asked. Other things use the same chips, so a port that didn't
    answer like a strip is remembered in memory["other"] and left alone until the user presses Rescan."""
    found, busy = [], []
    strips, other = memory.setdefault("strips", []), memory.setdefault("other", [])
    for p in list_ports.comports():
        if p.vid not in USB_CHIPS:
            continue
        pid = port_id(p)
        if pid in other and pid not in strips:
            continue
        try:
            r = probe_port(p.device)
        except PermissionError:
            busy.append(p.device)
            continue
        if r:
            found.append((p.device, r[0], r[1]))
            if pid not in strips:
                strips.append(pid)
        elif pid not in strips:
            other.append(pid)
            log.info("%s isn't an LED strip; leaving it alone from now on", p.device)
    return found, busy


def clean_layout(layout: dict | None) -> dict:
    """A complete, valid layout whatever was stored."""
    out = {**DEFAULT_LAYOUT, **(layout or {})}
    for side in ("left", "top", "right", "bottom"):
        try:
            out[side] = min(MAX_PER_SIDE, max(0, int(out[side])))
        except (TypeError, ValueError):
            out[side] = DEFAULT_LAYOUT[side]
    if not any(out[s] for s in ("left", "top", "right", "bottom")):
        out["top"] = 1                                # a strip has at least one light
    if out["start"] not in CORNERS:
        out["start"] = CORNERS[0]
    if out["direction"] not in DIRECTIONS:
        out["direction"] = DIRECTIONS[0]
    return out


def strip_leds(left: int, top: int, right: int, bottom: int = 0, start: str = CORNERS[0],
               direction: str = DIRECTIONS[0]) -> list[Led]:
    """LED positions for a strip around a monitor, in the order of the strip.

    start      the corner (seen from the front) where the first LED is
    direction  which way the strip runs from there. Sides with 0 LEDs are skipped."""
    corner = {"Bottom left": (0.0, 1.0), "Top left": (0.0, 0.0), "Top right": (1.0, 0.0), "Bottom right": (1.0, 1.0)}
    # side i runs from corner i to the next one, clockwise
    sides = [("left", left), ("top", top), ("right", right), ("bottom", bottom)]
    i = CORNERS.index(start)
    if direction == DIRECTIONS[0]:
        walk = [(sides[(i + k) % 4], CORNERS[(i + k) % 4], CORNERS[(i + k + 1) % 4]) for k in range(4)]
    else:
        walk = [(sides[(i - 1 - k) % 4], CORNERS[(i - k) % 4], CORNERS[(i - 1 - k) % 4]) for k in range(4)]
    leds: list[Led] = []
    for (side, n), a, b in walk:
        (x0, y0), (x1, y1) = corner[a], corner[b]
        for j in range(n):
            t = (j + 0.5) / n
            x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            leds.append(Led(x=x, y=y, side=side, sx=x, sy=y, name=f"{side} {j + 1}"))
    return leds


class SerialStrip(Device):
    def __init__(self, port: str, model: str, serial_no: str, layout: dict) -> None:
        super().__init__()
        self.port, self.serial_no = port, serial_no
        self._ser: serial.Serial | None = None
        self._longest = 0         # most LEDs ever lit; see _write
        self.info = DeviceInfo(key=f"strip:{serial_no}", name=f"LED strip {model}", vendor="USB",
                               kind="LED Strip", location=port,
                               notes="Set its LED counts under 'LED layout' so every light matches your screen.")
        self.set_layout(layout)

    def set_layout(self, layout: dict) -> None:
        self.layout = clean_layout(layout)
        self.leds = strip_leds(*(self.layout[k] for k in ("left", "top", "right", "bottom", "start", "direction")))

    def _open(self) -> None:
        self._ser = _open_port(self.port, 0.2)

    def _close(self) -> None:
        if self._ser:
            self._ser.close()
            self._ser = None

    def _write(self, colors: np.ndarray) -> None:
        if self._ser is None:
            return
        c = np.ascontiguousarray(colors, np.uint8)
        if len(c) < self._longest:       # fewer LEDs chosen in the layout: switch the extra ones off
            c = np.vstack([c, np.zeros((self._longest - len(c), 3), np.uint8)])
        self._longest = len(c)
        self._ser.write(b"Ada\x00" + len(c).to_bytes(2, "big") + c.tobytes())
