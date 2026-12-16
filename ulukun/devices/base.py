"""Device abstraction shared by every RGB device Ulukun drives."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Led:
    """One addressable light.

    x, y      position in the device's own space, 0..1 (used by animated effects)
    side      where it sits relative to the screen: 'left' | 'top' | 'right' | 'bottom' | 'area'
    sx, sy    screen anchor 0..1 (used by Screen Sync)
    """
    x: float
    y: float
    side: str = "area"
    sx: float = 0.5
    sy: float = 0.5
    name: str = ""


@dataclass
class DeviceInfo:
    key: str           # stable id used in config, e.g. "g213:default"
    name: str
    vendor: str
    kind: str          # "LED Strip" | "Keyboard" | "Mouse" ...
    location: str = ""
    experimental: bool = False
    notes: str = ""
    extra: dict = field(default_factory=dict)


class Device:
    """Base class. Subclasses implement _open/_close/_write.

    write() is non-blocking: a per-device thread always sends the *latest* frame,
    so a slow link (serial / HID) never builds up a backlog or lag.
    """

    info: DeviceInfo
    leds: list[Led]

    def __init__(self) -> None:
        self._latest: np.ndarray | None = None
        self._cv = threading.Condition()
        self._thread: threading.Thread | None = None
        self._running = False
        self.last_error: str | None = None
        self.frames_sent = 0
        self._lost: str | None = None     # why the device can't be opened right now (None = it's open)

    # --- lifecycle -------------------------------------------------------
    def start(self) -> None:
        self._open()
        self._running = True
        self._thread = threading.Thread(target=self._loop, name=f"dev-{self.info.key}", daemon=True)
        self._thread.start()

    def stop(self, blackout: bool = True) -> None:
        if not self._running:
            return
        self._running = False
        with self._cv:
            self._cv.notify_all()
        if self._thread:
            self._thread.join(timeout=1.0)
        try:
            if blackout:
                self._write(np.zeros((len(self.leds), 3), np.uint8))
        except Exception:
            pass
        try:
            self._close()
        except Exception:
            pass

    # --- frames ----------------------------------------------------------
    def write(self, colors: np.ndarray) -> None:
        """colors: (N, 3) uint8 RGB."""
        with self._cv:
            self._latest = colors
            self._cv.notify()

    REOPEN_EVERY = 3.0       # seconds between attempts to reconnect a device that stopped answering

    def _loop(self) -> None:
        reopened = time.monotonic()
        while self._running:
            with self._cv:
                while self._running and self._latest is None:
                    self._cv.wait(0.5)
                frame, self._latest = self._latest, None
            if frame is None:
                continue
            try:
                if self._lost:
                    raise OSError(self._lost)
                self._write(frame)
                self.frames_sent += 1
                self.last_error = None
            except Exception as e:  # keep running; report in UI (and the log, once per new error)
                if self.last_error != str(e):
                    logging.getLogger("ulukun.device").warning("%s: %s", self.info.name, e)
                self.last_error = str(e)
                if self._running and time.monotonic() - reopened >= self.REOPEN_EVERY:
                    reopened = time.monotonic()
                    self._reconnect()

    def _reconnect(self) -> None:
        """Connections can go stale (sleep, a loose cable). Open the device again; _write retries after it."""
        try:
            self._close()
        except Exception:
            pass
        try:
            self._open()
            self._lost = None
        except Exception as e:
            self._lost = f"Could not reconnect: {e}"

    # --- to implement ----------------------------------------------------
    def _open(self) -> None: ...
    def _close(self) -> None: ...
    def _write(self, colors: np.ndarray) -> None: raise NotImplementedError
