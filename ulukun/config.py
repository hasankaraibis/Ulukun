"""Settings stored as JSON in %USERPROFILE%\\.ulukun\\config.json."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .automation_defaults import AUTOMATION_DEFAULTS

# Kept in the user folder, not AppData: when Ulukun is started from a sandboxed (MSIX) app, Windows
# silently redirects AppData writes into that app's private storage. The user folder is never redirected.
PATH = Path.home() / ".ulukun" / "config.json"

DEFAULTS = {
    "power": True,
    "brightness": 1.0,            # overall dimmer for everything (slider at the top)
    "fps": 60,
    # What each device shows. device key -> {"effect", "values", "brightness", "mode"}.
    # "mode" = Quick Mode id the device is in, or None for a hand-picked effect.
    "assign": {},
    "linked": True,               # True: every choice applies to all devices together
    "screen": "",                 # monitor that Screen Sync copies (label from screen.list_outputs)
    "effect_values": {},          # effect name -> last used {param: value} (start values for quick effects)
    "effect_brightness": {},      # effect name -> last used brightness
    "device_enabled": {},         # device key -> bool
    "device_tuning": {},          # device key -> {"gamma":..,"r":..,"g":..,"b":..,"brightness":..,"warmth":..}
    "strip_layouts": {},          # strip serial -> LED counts etc. (place.DEFAULT_LAYOUT); missing = not set up
    "lights": [],                 # lights the user added (Wi-Fi, Bluetooth, ...): see devices/family.py
    "hubs": {},                   # what they are reached through: a Hue Bridge, Home Assistant, OpenRGB
    "places": {},                 # device key -> where it stands in the room (place.py)
    "lamps_on_quit": "restore",   # when Ulukun closes, lamps go: "restore" (as before) | "dark" | "keep"
    "serial_ports": {},           # {"strips": [..], "other": [..]}: USB serial devices already asked once
    "enable_g213": True,
    "enable_ite8291": True,
    "ui_view": "basic",           # "basic" | "advanced"
    "modes": {},                  # mode id -> user's adjusted copy (see modes.py)
    "hotkeys_enabled": True,
    "hotkeys": {},                # only changed shortcuts: action -> [modifiers, key] or null (see hotkeys.py)
    "ai_control": False,          # may the `ulukun` command and AI apps change the lights? (see control.py)
    "claude_waiting": {},         # part of Claude that hasn't opened Ulukun yet -> until when to keep its entry there
    "close_behavior": "tray",     # "tray" (next to the clock) | "minimize" (taskbar) | "quit"
    "tray_hint_shown": False,     # the "still running next to the clock" note, shown once ever
    "start_minimized": True,      # when started with Windows
    "accent": "#7c5cff",
    "automation": dict(AUTOMATION_DEFAULTS),
}


def load() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        saved = json.loads(PATH.read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    for k, v in saved.items():           # one-level merge keeps new default keys in settings dicts
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def save(cfg: dict) -> None:
    for _ in range(20):
        try:
            text = json.dumps(cfg, indent=2)
            break
        except RuntimeError:                 # a light that is just connecting added something to its entry: once more
            time.sleep(0.005)
    else:
        return
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(text, "utf-8")
    os.replace(tmp, PATH)
