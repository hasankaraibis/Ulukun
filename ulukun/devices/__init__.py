"""Device discovery."""
from __future__ import annotations

from . import g213, ite8291, serial_strip
from .base import Device, DeviceInfo, Led  # noqa: F401

SUPPORTED = ("USB LED strips for monitors with a model number like SK0127",
             "G213 gaming keyboard (5 light zones)",
             "Laptop keyboards with an ITE 8291 light controller and 4 zones")


def discover(config: dict) -> tuple[list[Device], list[str]]:
    """Find all supported devices. Returns (devices, problems)."""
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
    return devices, problems
