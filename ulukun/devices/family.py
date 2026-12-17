"""Lights that the user adds: found in the home network, over Bluetooth or through another program.

Each kind of light ("family") speaks its own language and lives in its own module, for example wled.py. To add one,
write a module with these and list it in FAMILIES:

  TYPE, TITLE              its name in the settings file, and for people
  open(entry, cfg)         the Device for a light the user added
  probes(), reply(data, ip)      messages that make such lights answer, and the Found in an answer (or None)
  SERVICE, announced(service)    the same for lights that announce themselves in the network
  complete(found)          optional: ask the light for its real name and size. Runs in its own thread.

Families with HUB = True reach their lights through something else (a Hue Bridge, Home Assistant, OpenRGB). What a search
finds is that hub; it is kept in cfg["hubs"]. They also have
  pair(hub)                try to get access; False = the user hasn't pressed the button yet
  lights(hub)              a Found for every light behind it

An *entry* is all that Ulukun remembers about a light: a small dict in cfg["lights"] with at least type, id and name, and
"hub" for a light behind a hub.
"""
from __future__ import annotations

import importlib
import logging
import threading
from dataclasses import dataclass

import numpy as np

from . import net
from .base import Device, DeviceInfo, PlacedDevice

log = logging.getLogger("ulukun.lights")

FAMILIES = ("hue", "wled", "lifx", "nanoleaf", "govee", "yeelight", "wiz", "twinkly", "magichome", "elgato", "pixels",
            "hass", "openrgb", "bluetooth", "lamparray", "usbleds")


FAR_AWAY = -80                 # dBm: a Bluetooth light this faint is in another room, often a neighbor's


@dataclass
class Found:
    """A light (or a bridge with lights behind it) that answered a search."""
    type: str
    id: str                    # always the same for the same light, e.g. "wled:a1b2c3d4e5f6"
    name: str
    where: str                 # "Wi-Fi 192.168.1.20", "Bluetooth", "USB"
    entry: dict                # goes into cfg["lights"] (or cfg["hubs"]) when the user adds it
    step: str = ""             # what the user has to do first; see ui/add_light.py. "" = nothing
    note: str = ""
    strength: int | None = None      # Bluetooth only: signal in dBm

    @property
    def far_away(self) -> bool:
        return self.strength is not None and self.strength < FAR_AWAY


def family(type_: str):
    """The module for one kind of light."""
    if type_ not in FAMILIES:
        raise ValueError(f"This version of Ulukun doesn't know lights of the kind {type_!r}.")
    return importlib.import_module("." + type_, __package__)


def open_light(entry: dict, cfg: dict) -> Device:
    """The device for an entry of cfg["lights"], standing where the user put it."""
    d = family(entry["type"]).open(entry, cfg)
    if isinstance(d, PlacedDevice):
        d.place(cfg["places"].get(entry["id"], {}))
    return d


def locate(type_: str, id_: str, seconds: float = 4.0) -> str | None:
    """The address of a light we know. Routers sometimes give out new ones."""
    hit: list[str] = []
    done = threading.Event()

    def found(f: Found) -> None:
        if f.id == id_:
            hit.append(f.entry.get("address", ""))
            done.set()
    net.search([family(type_)], found, seconds, done)
    return hit[0] if hit else None


class NetDevice(PlacedDevice):
    """A light in the home network. Drivers implement _hello (raise OSError if it's not there), _send and _bye."""

    OPENS_SLOWLY = True
    REOPEN_SLOWEST = 30.0
    MAX_FPS = 60.0
    HAS_OWN_LIGHT = True
    ASK_EVERY = 10.0                 # seconds between "are you still there?"
    KIND = "Lamp"
    VENDOR = ""
    NOTES = ""

    def __init__(self, entry: dict, shape: str = "point", count: int = 1,
                 points: list[tuple[float, float]] | None = None, where: str = "Wi-Fi") -> None:
        super().__init__(shape, count, points)
        self.entry = entry
        self.info = DeviceInfo(key=entry["id"], name=entry["name"], vendor=self.VENDOR, kind=entry.get("kind", self.KIND),
                               location=where, experimental=True, notes=self.NOTES)
        self._gone: str | None = None
        self._failed = 0
        self._quiet = threading.Event()

    @property
    def host(self) -> dict:
        """What holds the network address: the light's own entry, or the bridge it is behind."""
        return self.entry

    @property
    def address(self) -> str:
        return self.host["address"]

    def _open(self) -> None:
        try:
            self._hello()
        except OSError:
            self._failed += 1
            new = locate(self.host["type"], self.host["id"]) if self._failed % 3 == 2 and self._running else None
            if not new or new == self.address:
                raise
            log.info("%s: has a new address", self.info.name)
            self.host["address"] = new
            self._hello()
        self._failed, self._gone = 0, None
        self._quiet = threading.Event()
        threading.Thread(target=self._keep_asking, args=(self._quiet,), name=f"ask-{self.info.key}", daemon=True).start()

    def _close(self) -> None:
        self._quiet.set()
        self._bye()

    def _keep_asking(self, stop: threading.Event) -> None:
        missed = 0
        while not stop.wait(self.ASK_EVERY):
            try:
                self._ping()
                missed = 0
            except OSError as e:
                missed += 1
                if missed >= 2 and not stop.is_set():
                    self._gone = str(e)
                    return

    def _write(self, colors: np.ndarray) -> None:
        if self._gone:
            raise OSError(self._gone)
        self._send(self.fit(colors))

    def _goodbye(self, how: str) -> None:
        used = self._sent is not None
        if how == "dark":
            self._sent = None
            self._send(np.zeros((self.count, 3), np.uint8))
        elif how == "restore" and used:
            self._restore(self.entry.get("before"))
        self.entry.pop("before", None)

    def remember(self, state) -> None:
        """How the lamp was before Ulukun took it over. Kept in the settings, so it survives a crash or a rescan."""
        self.entry.setdefault("before", state)

    # --- to implement ------------------------------------------------------------------------------------
    def _hello(self) -> None: ...
    def _ping(self) -> None: self._hello()
    def _send(self, c: np.ndarray) -> None: raise NotImplementedError
    def _bye(self) -> None: ...
    def _restore(self, before) -> None: ...
