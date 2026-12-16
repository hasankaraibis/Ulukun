"""Global hotkeys (work even when Ulukun is minimized). Fixed set, can be switched off in Settings.

Registered on the main window's HWND with RegisterHotKey; WM_HOTKEY arrives in MainWindow.nativeEvent.
"""
from __future__ import annotations

import ctypes

from .modes import ORDER

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
VK_UP, VK_DOWN = 0x26, 0x28
_MODS = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT

# (id, action, vk, label)
HOTKEYS: list[tuple[int, str, int, str]] = (
    [(i + 1, f"mode:{mid}", ord(str(i + 1)), f"Ctrl+Alt+{i + 1}") for i, mid in enumerate(ORDER)]
    + [(20, "toggle", ord("L"), "Ctrl+Alt+L"),
       (21, "brighter", VK_UP, "Ctrl+Alt+Up"),
       (22, "dimmer", VK_DOWN, "Ctrl+Alt+Down")]
)
BY_ID = {hid: action for hid, action, _vk, _l in HOTKEYS}
LABEL = {action: label for _hid, action, _vk, label in HOTKEYS}


def register(hwnd: int) -> list[str]:
    """Register all hotkeys. Returns labels Windows refused (already used by another app)."""
    failed = []
    for hid, _action, vk, label in HOTKEYS:
        if not ctypes.windll.user32.RegisterHotKey(ctypes.c_void_p(hwnd), hid, _MODS, vk):
            failed.append(label)
    return failed


def unregister(hwnd: int) -> None:
    for hid, *_ in HOTKEYS:
        ctypes.windll.user32.UnregisterHotKey(ctypes.c_void_p(hwnd), hid)
