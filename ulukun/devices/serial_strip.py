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

from .base import Device, DeviceInfo
from .place import (CORNERS, DEFAULT_LAYOUT, DIRECTIONS, MAX_PER_SIDE, clean_layout,  # noqa: F401
                    strip_leds)

log = logging.getLogger("ulukun.device")

BAUD = 115200
USB_CHIPS = (0x1A86, 0x10C4)      # makers of the USB chips in these strips: CH340 and CP210x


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
