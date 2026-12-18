"""Bluetooth lamps and strips: Philips Hue lamps without a bridge, and the many cheap strips and bulbs.

Every maker has its own language, but nearly all work the same way: connect, then write a few bytes for a color. The
languages are in LANGUAGES. Most lights are recognized by their name; for the others Ulukun can try one language after the
other while the user watches, like a universal remote control does.

Only one program or phone can be connected to such a light at a time. Hue lamps also have to be paired once: new ones are
ready for that, others after "make discoverable" in the Hue app.

Bluetooth runs in one thread of its own (Radio), because Windows wants that.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import re
import struct
import threading
import time
from dataclasses import dataclass
from functools import reduce
from typing import Callable

import numpy as np

from ..colors import to_xy
from .family import Found, NetDevice
from .hue import felt, spread

TYPE, TITLE = "bluetooth", "Bluetooth light"
log = logging.getLogger("ulukun.bluetooth")


def _uuid(short: str) -> str:
    return f"0000{short}-0000-1000-8000-00805f9b34fb"


# ---- languages ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Language:
    title: str
    char: str                                    # the characteristic that takes the commands
    color: Callable[[int, int, int], bytes]
    on: bytes = b""
    off: bytes = b""
    names: str = ""                              # how such lights call themselves (regular expression)
    start: tuple = ()                            # written once after connecting: bytes, or (other characteristic, bytes)
    again: tuple[float, bytes] | None = None     # repeated every so many seconds, or the light ends the connection


def h(text: str) -> bytes:
    return bytes.fromhex(text)


def govee(*b: int) -> bytes:
    """20 bytes; the last one is all others combined with xor."""
    b = [*b, *[0] * (19 - len(b))]
    return bytes([*b, reduce(lambda x, y: x ^ y, b)])


def zengge(payload: bytes) -> bytes:
    return bytes((0, 1, 0x80, 0, 0, len(payload) + 1, len(payload) + 2, 0x0B)) + payload + bytes([sum(payload) & 255])


def _zengge_color(r: int, g: int, b: int) -> bytes:
    import colorsys
    hue, sat, val = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
    return zengge(bytes((0x3B, 0xA1, round(hue * 180), round(sat * 100), round(val * 100))) + bytes(7))


FFF3, FFE1, FFD9, FF01 = map(_uuid, ("fff3", "ffe1", "ffd9", "ff01"))
GOVEE = "00010203-0405-0607-0809-0a0b0c0d2b11"
HUE, HUE_SERVICE = "932c32bd-0007-47a2-835a-a8d455b859dd", _uuid("fe0f")
MODEL = _uuid("2a24")
_GOVEE = dict(char=GOVEE, on=govee(0x33, 1, 1), off=govee(0x33, 1, 0), start=(govee(0x33, 4, 0xFE),),
              again=(2.0, govee(0xAA, 1)))

LANGUAGES: dict[str, Language] = {
    "hue": Language("Philips Hue", HUE, lambda r, g, b: hue_message(np.array([[r, g, b]], np.uint8)),
                    names=r"^hue ", on=h("010101"), off=h("010100")),
    "elk": Language("ELK / Lotus Lantern", FFF3, lambda r, g, b: bytes((0x7E, 7, 5, 3, r, g, b, 0x10, 0xEF)),
                    h("7e0404f00001ff00ef"), h("7e0404000000ff00ef"), r"^(ELK|LED LIGHT STRIP|XSL-)",
                    (h("7e04016401ffff00ef"),)),
    "melk": Language("Magic Lantern", FFF3, lambda r, g, b: bytes((0x7E, 7, 5, 3, r, g, b, 0x10, 0xEF)),
                     h("7e0704ff00010201ef"), h("7e07040000000201ef"), r"^MELK",
                     (h("7e0783"), h("7e0404"), h("7e04016401ffff00ef"))),
    "elk2": Language("ELK, older form", FFF3, lambda r, g, b: bytes((0x7E, 0, 5, 3, r, g, b, 0, 0xEF)),
                     h("7e0004f00001ff00ef"), h("7e0004000000ff00ef"), "", (h("7e00016400000000ef"),)),
    "triones": Language("Happy Lighting", FFD9, lambda r, g, b: bytes((0x56, r, g, b, 0, 0xF0, 0xAA)),
                        h("cc2333"), h("cc2433"), r"^(Triones|LEDBlue|Dream~|QHM-|Flash)"),
    "ledlamp": Language("LED LAMP", FFE1, lambda r, g, b: bytes((0x7E, 0xFF, 5, 3, r, g, b, 0xFF, 0xEF)),
                        h("7eff0401ffffffffef"), h("7eff0400ffffffffef"), r"^LEDBLE", (h("7eff016400ffffffef"),)),
    "jacky": Language("JACKYLED", FFE1, lambda r, g, b: bytes((0x7E, 7, 5, 3, r, b, g, 0, 0xEF)),
                      h("7e040401ffffff00ef"), h("7e04040000000000ef"), r"^(JACKYLED|LED-)", (h("7e040164ffffff00ef"),)),
    "leddmx": Language("LED DMX", FFE1, lambda r, g, b: bytes((0x7B, 0xFF, 5, 3, r, g, b, 0xFF, 0xBF)),
                       h("7bff0401ffffffffbf"), h("7bff0400ffffffffbf"), r"^(XROCKER|LEDDMX)", (h("7b040164ffffffffbf"),)),
    "sp110e": Language("SP110E pixel controller", FFE1, lambda r, g, b: bytes((r, g, b, 0x1E)),
                       h("fa0ec7aa"), h("b04fc2ab"), r"^SP1\d\dE", ((_uuid("ffe2"), h("0100")), h("01b7e3d5"), h("ffed292a"))),
    "zengge": Language("Zengge / LEDnetWF", FF01, _zengge_color, zengge(h("3b2300000000000000320000")),
                       zengge(h("3b2400000000000000320000")), r"^(LEDnetWF|IOTB)"),
    "govee": Language("Govee", color=lambda r, g, b: govee(0x33, 5, 2, r, g, b), names=r"^(ihoment|Govee|GBK|GVH)_?H6", **_GOVEE),
    "govee2": Language("Govee, second form", color=lambda r, g, b: govee(0x33, 5, 0x0D, r, g, b), **_GOVEE),
    "govee3": Language("Govee, light with sections", **_GOVEE, color=lambda r, g, b: govee(
        0x33, 5, 0x15, 1, r, g, b, 0, 0, 0, 0, 0, 0xFF, 0x7F)),
    "uart": Language("DMRRBA", "6e400002-b5a3-f393-e0a9-e50e24dcca9e", lambda r, g, b: bytes((0x5A, 7, 1, r, g, b)),
                     h("5a010201"), h("5a010200"), r"^DMRRBA", (h("5a03016400"),)),
}
LIKELY = re.compile(r"led|light|lamp|strip|bulb|rgb|neon", re.I)                  # names of lights nobody has taught us yet


def language_for(name: str, services: list[str]) -> str:
    """Which language this light speaks, or "" if its name doesn't tell."""
    if HUE_SERVICE in services:
        return "hue"
    return next((k for k, v in LANGUAGES.items() if v.names and re.search(v.names, name, re.I)), "")


# --- Hue: parts of <kind> <length> <value>. 1 on/off, 2 brightness, 3 white tone, 4 color, 5 blend time, 7 + 9 gradient
def hue_message(c: np.ndarray, points: int = 1) -> bytes:
    if not c.any():
        return h("010100")
    level = max(1, min(254, round(254 * felt(int(c.max()) / 255))))
    out = h("010101") + bytes((2, 1, level))

    def xy(rgb) -> tuple[float, float]:
        return to_xy(rgb)
    if points > 1 and (c != c[0]).any():
        colors = b""
        for rgb in spread(c, points):
            x, y = xy(rgb)
            a, b = round(min(1, x / 0.7347) * 4095), round(min(1, y / 0.8264) * 4095)       # 12 bits each
            colors += bytes((a & 255, a >> 8 | (b & 15) << 4, b >> 4))
        body = bytes((points << 4, 0, 0, 0)) + colors
        out += bytes((5, 2, 1, 0, 7, 2, points << 3, 0, 9, len(body) + 1, len(body))) + body
    else:
        x, y = xy(c.mean(axis=0))
        out += bytes((4, 4)) + struct.pack("<2H", round(x * 65535), round(y * 65535)) + bytes((5, 2, 1, 0))
    return out


def hue_parts(message: bytes) -> dict[int, bytes]:
    out, i = {}, 0
    while i + 1 < len(message):
        out[message[i]] = message[i + 2:i + 2 + message[i + 1]]
        i += 2 + message[i + 1]
    return out


# ---- the radio -----------------------------------------------------------------------------------------------
def _scanner(callback):
    from bleak import BleakScanner
    return BleakScanner(callback)


def _client(device, gone, pair: bool):
    from bleak import BleakClient
    return BleakClient(device, gone, pair=pair, timeout=15)


async def _find(address: str):
    from bleak import BleakScanner
    return await BleakScanner.find_device_by_address(address, timeout=7)


class Radio:
    """Runs everything Bluetooth in its own thread, whoever asks."""

    _loop: asyncio.AbstractEventLoop | None = None
    _one = threading.Lock()
    _connecting: asyncio.Lock | None = None

    @classmethod
    def loop(cls) -> asyncio.AbstractEventLoop:
        with cls._one:
            if cls._loop is None:
                cls._loop = asyncio.new_event_loop()
                cls._connecting = asyncio.Lock()
                threading.Thread(target=cls._loop.run_forever, name="bluetooth", daemon=True).start()
            return cls._loop

    @classmethod
    def run(cls, coroutine, seconds: float):
        """Wait for a coroutine from any other thread. Every Bluetooth problem becomes an OSError with a clear text."""
        f = asyncio.run_coroutine_threadsafe(coroutine, cls.loop())
        try:
            return f.result(seconds)
        except concurrent.futures.TimeoutError:
            f.cancel()
            raise OSError("No answer over Bluetooth. Is the light switched on and near the PC?") from None
        except (OSError, asyncio.CancelledError) as e:
            raise OSError(_explain(str(e))) from e
        except Exception as e:                                                         # noqa: BLE001 (bleak's own errors)
            raise OSError(_explain(str(e) or type(e).__name__)) from e


def _explain(text: str) -> str:
    low = text.lower()
    if "not turned on" in low or "radio" in low or "adapter" in low or "powered" in low:
        return "Bluetooth is switched off on this PC."
    if "pair" in low or "access denied" in low or "insufficient" in low or "authentication" in low:
        return ("The lamp refused to pair. Make it discoverable first: in the Hue app under Settings → Voice assistants → "
                "Make discoverable, or reset the lamp there.")
    return text


SETTINGS_URL = "ms-settings:bluetooth"      # Windows' own Bluetooth page


async def _radio_state() -> str:
    from winrt.windows.devices.bluetooth import BluetoothAdapter
    from winrt.windows.devices.radios import RadioState
    adapter = await BluetoothAdapter.get_default_async()
    if adapter is None or not adapter.is_low_energy_supported:
        return "missing"
    radio = await adapter.get_radio_async()
    if radio is None:
        return "unknown"
    return {RadioState.ON: "on", RadioState.OFF: "off", RadioState.DISABLED: "off"}.get(radio.state, "unknown")


def radio_state() -> str:
    """Is this PC's Bluetooth on? "on", "off", "missing" (no Bluetooth that can talk to lamps) or "unknown".
    Asks Windows only: no light is contacted."""
    try:
        return Radio.run(_radio_state(), 5)
    except Exception:                                                                    # noqa: BLE001
        return "unknown"


def search(found, seconds: float, stop) -> None:
    """Listen for lights nearby. Connects to nothing."""
    seen: set[str] = set()

    def heard(device, adv) -> None:
        name = adv.local_name or device.name or ""
        lang = language_for(name, list(adv.service_uuids or []))
        if device.address in seen or not (lang or LIKELY.search(name)):
            return
        if lang == "hue" and not name and device.address not in waiting:      # its name comes in a second message
            waiting.add(device.address)
            return
        seen.add(device.address)
        name = name.strip() or (LANGUAGES[lang].title + " lamp" if lang else "Light")
        entry = {"type": TYPE, "id": "bt:" + device.address.lower(), "name": name, "address": device.address, "language": lang}
        found(Found(TYPE, entry["id"], name, "Bluetooth", entry, step={"hue": "pair", "": "try"}.get(lang, ""),
                    note="" if lang else "unknown kind", strength=adv.rssi))
    waiting: set[str] = set()

    async def listen() -> None:
        async with _scanner(heard):
            end = time.monotonic() + seconds
            while time.monotonic() < end and not stop.is_set():
                await asyncio.sleep(0.2)
    Radio.run(listen(), seconds + 10)


def open(entry: dict, cfg: dict) -> "BluetoothLight":            # noqa: A001
    return BluetoothLight(entry)


class BluetoothLight(NetDevice):
    VENDOR = "Bluetooth"
    REOPEN_SLOWEST = 120.0                                       # searching disturbs Bluetooth headphones: not too often
    NOTES = "Bluetooth is slower than Wi-Fi, so quick scenes look softer. Keep the lamp within a few meters of the PC."

    def __init__(self, entry: dict) -> None:
        n = entry.get("points", 1)
        super().__init__(entry, "line" if n > 1 else "point", n, where="Bluetooth")
        self.lang = LANGUAGES[entry["language"]]
        self.is_hue = entry["language"] == "hue"
        self.MAX_FPS = 8.0 if self.is_hue else 12.0
        self._con = None
        self._on: bool | None = None
        self._quick = False
        self._again_at = 0.0

    # --- in the radio's thread
    async def _connect(self) -> None:
        async with Radio._connecting:                            # Windows can't look for two lights at once
            device = await _find(self.entry["address"])
            if device is None:
                raise OSError("The light isn't in range, is switched off, or a phone is connected to it.")
            con = _client(device, self._lost_it, self.is_hue)
            await con.connect()
        try:
            char = con.services.get_characteristic(self.lang.char)
            if char is None:
                raise OSError("This light speaks another language. Remove it and add it again.")
            self._quick = "write-without-response" in char.properties and not self.is_hue
            if self.is_hue:
                now = hue_parts(bytes(await con.read_gatt_char(self.lang.char)))
                self.entry["points"] = 5 if 9 in now or 7 in now else 1
                keep = b"".join(bytes((k, len(now[k]))) + now[k] for k in (1, 2, 3, 4) if k in now
                                and not (k == 3 and 4 in now and now[4] != b"\xff" * 4))
                self.remember(keep.hex())
            for step in self.lang.start:
                char, data = step if isinstance(step, tuple) else (self.lang.char, step)
                await con.write_gatt_char(char, data)
                await asyncio.sleep(0.05)
        except BaseException:
            await con.disconnect()
            raise
        self._con, self._on = con, None

    def _lost_it(self, _client) -> None:
        self._gone = "The light went out of range or was switched off."

    async def _tell(self, *messages: bytes) -> None:
        for m in messages:
            await self._con.write_gatt_char(self.lang.char, m, response=not self._quick)

    # --- in the light's thread
    def _open(self) -> None:
        self._gone = None
        Radio.run(self._connect(), 45)
        self.shape = "line" if self.entry.get("points", 1) > 1 else "point"
        self.resize(self.entry.get("points", 1))

    def _close(self) -> None:
        con, self._con = self._con, None
        if con:
            Radio.run(con.disconnect(), 5)

    def _send(self, c) -> None:
        if self._con is None:
            return
        now = time.monotonic()
        if self.lang.again and now >= self._again_at:
            self._again_at = now + self.lang.again[0]
            Radio.run(self._tell(self.lang.again[1]), 4)
        if not self._is_new(c):
            return
        if self.is_hue:
            Radio.run(self._tell(hue_message(c, self.count)), 4)
            return
        on = bool(c.any())
        color = self.lang.color(*(int(v) for v in c[0]))
        if on and not self._on:
            messages = [self.lang.on, color]
        elif not on and self._on is not False:
            messages = [color, self.lang.off]                    # black first: some lights understand only that
        else:
            messages = [color] if on else []
        self._on = on
        if messages:
            Radio.run(self._tell(*filter(None, messages)), 4)

    def _restore(self, before) -> None:
        if before and self.is_hue:
            Radio.run(self._tell(bytes.fromhex(before)), 4)


# ---- trying languages ------------------------------------------------------------------------------------------
class Trial:
    """Find out by trying which language an unknown light speaks. Used by the "Add a light" window."""

    def __init__(self, address: str) -> None:
        self.address, self._con = address, None
        self.languages: list[str] = []

    def connect(self) -> list[str]:
        """The languages that could fit: those whose characteristic this light has."""
        async def work():
            async with Radio._connecting:
                device = await _find(self.address)
                if device is None:
                    raise OSError("The light isn't in range, is switched off, or a phone is connected to it.")
                con = _client(device, lambda _c: None, False)
                await con.connect()
            self._con = con
            return [k for k, v in LANGUAGES.items() if k != "hue" and con.services.get_characteristic(v.char)]
        Radio.loop()
        self.languages = Radio.run(work(), 45)
        return self.languages

    def show(self, language: str) -> None:
        """Make it red, green and blue, half a second each, in this language."""
        lang = LANGUAGES[language]

        async def work():
            char = self._con.services.get_characteristic(lang.char)
            answer = "write-without-response" not in char.properties
            for step in lang.start:
                where, data = step if isinstance(step, tuple) else (lang.char, step)
                if self._con.services.get_characteristic(where):
                    await self._con.write_gatt_char(where, data)
            for m in filter(None, (lang.on, lang.color(255, 0, 0), None, lang.color(0, 255, 0), None, lang.color(0, 0, 255))):
                await self._con.write_gatt_char(lang.char, m, response=answer)
                await asyncio.sleep(0.6 if m != lang.on else 0.05)
        Radio.run(work(), 15)

    def close(self) -> None:
        con, self._con = self._con, None
        if con:
            try:
                Radio.run(con.disconnect(), 5)
            except OSError:
                pass
