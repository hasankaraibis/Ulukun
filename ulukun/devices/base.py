"""Device abstraction shared by every light Ulukun drives."""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import numpy as np

log = logging.getLogger("ulukun.device")


@dataclass
class Led:
    """One addressable light.

    x, y      position in the device's own space, 0..1 (used by animated effects)
    side      where it sits relative to the screen: 'left' | 'top' | 'right' | 'bottom' | 'area' | 'whole'
    sx, sy    screen anchor 0..1 (used by Screen Sync)
    span      how much of that side it copies, 0..1; 0 = the side divided by the number of LEDs on it
    u         position along the chain 0..1; None = from its place in the list
    """
    x: float
    y: float
    side: str = "area"
    sx: float = 0.5
    sy: float = 0.5
    name: str = ""
    span: float = 0.0
    u: float | None = None


@dataclass
class DeviceInfo:
    key: str           # stable id used in config, e.g. "g213:default"
    name: str
    vendor: str
    kind: str          # "LED Strip" | "Keyboard" | "Lamp" | "Mouse" ...
    location: str = ""
    experimental: bool = False
    notes: str = ""
    extra: dict = field(default_factory=dict)


class Device:
    """Base class. Subclasses implement _open/_close/_write.

    write() is non-blocking: a per-device thread always sends the *latest* frame,
    so a slow link (serial / HID / Wi-Fi) never builds up a backlog or lag.
    """

    info: DeviceInfo
    leds: list[Led]

    MAX_FPS = 1000.0         # more frames than this are skipped. USB lights take what comes; many lamps can't
    REOPEN_EVERY = 3.0       # seconds between attempts to reconnect a device that stopped answering
    REOPEN_SLOWEST = 3.0     # ... growing up to this while it stays away
    OPENS_SLOWLY = False     # True: opening needs the network or Bluetooth, so the device's own thread does it
    HAS_OWN_LIGHT = False    # True: it is also used without Ulukun, so it can be put back as it was

    def __init__(self) -> None:
        self._latest: np.ndarray | None = None
        self._cv = threading.Condition()
        self._thread: threading.Thread | None = None
        self._running = False
        self.last_error: str | None = None
        self.frames_sent = 0
        self.connecting = False           # the first attempt to open it is still going on
        self._lost: str | None = None     # why the device can't be opened right now (None = it's open)
        self._sent: np.ndarray | None = None
        self._sent_at = 0.0
        self._opened = -1e9               # when opening it was tried last

    # --- lifecycle -------------------------------------------------------
    def start(self) -> None:
        if self.OPENS_SLOWLY:
            self._lost, self.connecting = "not connected yet", True
        else:
            self._open()
        self._running = True
        self._thread = threading.Thread(target=self._loop, name=f"dev-{self.info.key}", daemon=True)
        self._thread.start()

    def stop(self, blackout: bool = True, lamps: str = "dark") -> None:
        """blackout=False: just let go of it (it is opened again right away).
        lamps      what lights with HAS_OWN_LIGHT do now: "dark", "restore" (as before Ulukun) or "keep"."""
        if not self._running:
            return
        self._running = False
        with self._cv:
            self._cv.notify_all()
        if self._thread:
            self._thread.join(timeout=1.0)
        try:
            if blackout and not self._lost:
                self._goodbye(lamps if self.HAS_OWN_LIGHT else "dark")
        except Exception:
            pass
        try:
            self._close()
        except Exception:
            pass

    def _goodbye(self, how: str) -> None:
        """The last thing the light shows. Lamps that can be put back as they were override this."""
        if how == "dark":
            self._sent = None
            self._write(np.zeros((len(self.leds), 3), np.uint8))

    # --- frames ----------------------------------------------------------
    def write(self, colors: np.ndarray) -> None:
        """colors: (N, 3) uint8 RGB."""
        with self._cv:
            self._latest = colors
            self._cv.notify()

    def _next_frame(self, not_before: float) -> np.ndarray | None:
        # (time.sleep is exact; waiting on a lock takes steps of 1/64 s on Windows)
        while self._running and (wait := not_before - time.monotonic()) > 0:
            time.sleep(min(wait, 0.05))
        with self._cv:
            while self._running and self._latest is None:
                self._cv.wait(0.5)
            frame, self._latest = self._latest, None
            return frame

    def _loop(self) -> None:
        self._opened = -1e9 if self._lost else time.monotonic()
        wait, not_before = self.REOPEN_EVERY, 0.0
        while self._running:
            frame = self._next_frame(not_before)
            if frame is None or not self._running:
                continue
            try:
                if self._lost:
                    raise OSError(self._lost)
                not_before = time.monotonic() + 1.0 / self.MAX_FPS
                self._write(frame)
                self.frames_sent += 1
                self.last_error = None
                wait = self.REOPEN_EVERY
            except Exception as e:  # keep running; report in UI (and the log, once per new error)
                if self.last_error != str(e) and not self.connecting:
                    log.warning("%s: %s", self.info.name, e)
                if not self.connecting:
                    self.last_error = str(e)
                if self._running and time.monotonic() - self._opened >= wait:
                    self._reconnect()
                    self._opened = time.monotonic()
                    if self._lost:
                        self.connecting, self.last_error = False, self._lost
                        wait = min(wait * 1.6, self.REOPEN_SLOWEST) if self.OPENS_SLOWLY else wait

    def _reconnect(self) -> None:
        """Connections can go stale (sleep, a loose cable). Open the device again; _write retries after it."""
        first = self.connecting
        try:
            self._close()
        except Exception:
            pass
        try:
            self._open()
            if not self._running:                                # stopped while it was still connecting
                return self._close()
            self._lost, self._sent = None, None
            self.connecting = False
            if self.OPENS_SLOWLY:
                self.last_error = None
                log.info("%s: connected", self.info.name)
        except Exception as e:
            self._lost = str(e) if first or self.OPENS_SLOWLY else f"Could not reconnect: {e}"

    def hurry(self) -> None:
        """Try to reconnect now instead of waiting for the next attempt."""
        self._opened = -1e9

    # --- helpers for drivers ----------------------------------------------
    def _is_new(self, c: np.ndarray, again_after: float = 0.0) -> bool:
        """Does this frame differ from the last one sent? (Or is that longer than again_after seconds ago?)
        A lamp whose color doesn't change is left alone, so its own app and its switch keep working."""
        now = time.monotonic()
        if self._sent is not None and self._sent.shape == c.shape and np.array_equal(self._sent, c) \
                and not (again_after and now - self._sent_at >= again_after):
            return False
        self._sent, self._sent_at = c.copy(), now
        return True

    # --- to implement ----------------------------------------------------
    def _open(self) -> None: ...
    def _close(self) -> None: ...
    def _write(self, colors: np.ndarray) -> None: raise NotImplementedError


class PlacedDevice(Device):
    """A light that can stand anywhere; the user says where (see place.py)."""

    def __init__(self, shape: str, count: int, points: list[tuple[float, float]] | None = None) -> None:
        super().__init__()
        self.shape, self.count, self.points = shape, max(1, int(count)), points
        self.placement: dict = {}
        self.leds = []
        self.place({})

    def place(self, placement: dict) -> None:
        from .place import clean_placement, make_leds
        kind = self.info.kind if hasattr(self, "info") else ""
        self.placement = clean_placement(placement, self.shape, self.count, kind)
        self.leds = make_leds(self.shape, self.count, self.placement, self.points)

    def resize(self, count: int, points: list[tuple[float, float]] | None = None) -> bool:
        """The light turned out to have another number of LEDs. Returns whether anything changed."""
        if count == self.count and points == self.points:
            return False
        self.count, self.points = max(1, int(count)), points
        self.place(self.placement)
        return True

    def fit(self, colors: np.ndarray) -> np.ndarray:
        """Exactly one color per LED the light really has (the layout can have more or fewer)."""
        c = np.asarray(colors, np.uint8)
        if len(c) == self.count:
            return c
        out = np.zeros((self.count, 3), np.uint8)
        out[:min(len(c), self.count)] = c[:self.count]
        return out
