"""Device discovery."""
from __future__ import annotations

import logging

from . import g213, ite8291, serial_strip
from .base import Device, DeviceInfo, Led, PlacedDevice  # noqa: F401
from .family import open_light

# what appears by itself when it is plugged in, and what the user adds
PLUG_IN = ("USB LED strips for monitors with a model number like SK0127",
           "G213 gaming keyboard (5 light zones)",
           "Laptop keyboards with an ITE 8291 light controller and 4 zones")
ADDED = ("Philips Hue, with a Hue Bridge or over Bluetooth",
         "Wi-Fi lights: WLED, LIFX, Nanoleaf, Govee, Yeelight, WiZ, Twinkly, Magic Home, Elgato",
         "Bluetooth strips and bulbs: ELK / Lotus Lantern, Happy Lighting, Magic Lantern, Govee and others",
         "Keyboards, mice and more with Windows Dynamic Lighting",
         "PC parts and hundreds of other devices through OpenRGB",
         "Every light in Home Assistant",
         "LED controllers with DDP, sACN, Art-Net, Adalight or TPM2")


def discover(config: dict, have: dict[str, Device] | None = None) -> tuple[list[Device], list[str]]:
    """The USB lights that are plugged in, and the lights the user added. Returns (devices, problems).
    have: added lights that are in use already and stay as they are."""
    devices: list[Device] = []
    problems: list[str] = []
    layouts = config.setdefault("strip_layouts", {})

    try:
        strips, busy = serial_strip.detect(config.setdefault("serial_ports", {}))
        for port, model, serial_no in strips:
            devices.append(serial_strip.SerialStrip(port, model, serial_no, layouts.get(serial_no)))
        if busy and not strips:
            problems.append(f"Another app is using {', '.join(busy)}. If your LED strip is connected there, close "
                            "the other lighting app and press Rescan: only one app can use a strip at a time.")
    except Exception as e:
        problems.append(f"Looking for LED strips failed: {e}")

    for enabled, module, cls in ((config.get("enable_g213", True), g213, g213.G213Keyboard),
                                 (config.get("enable_ite8291", True), ite8291, ite8291.FourZoneKeyboard)):
        try:
            p = module.find_path() if enabled else None
            if p:
                devices.append(cls(p))
        except Exception as e:
            problems.append(f"Looking for keyboards failed: {e}")

    for entry in config.get("lights", []):
        try:
            devices.append((have or {}).get(entry["id"]) or open_light(entry, config))
        except Exception as e:
            logging.getLogger("ulukun.lights").exception("can't use a saved light")
            problems.append(f"{entry.get('name', 'A light')} can't be used: {e}")
    return devices, problems
