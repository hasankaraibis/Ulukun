"""Keyboard shortcuts that work anywhere in Windows, even when Ulukun is hidden.

A shortcut belongs to an *action*: "mode:<id>", "effect:<name>", "next", "toggle", "brighter" or "dimmer". Its keys are
(modifiers, virtual key code). cfg["hotkeys"] holds only what the user changed: action -> [modifiers, key],
or None for a removed shortcut; everything else keeps its default.

Registered on the main window's HWND with RegisterHotKey; WM_HOTKEY arrives in MainWindow.nativeEvent.
"""
from __future__ import annotations

import ctypes

from .effects import EFFECTS
from .modes import DEFAULT_MODES, ORDER

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
CTRL_ALT = MOD_CONTROL | MOD_ALT
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
MODIFIER_KEYS = {VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN, *range(0xA0, 0xA6)}
TEST_ID = 0xBFF0

Keys = tuple[int, int]

# action -> name shown to the user, in the order they are listed
ACTIONS: dict[str, str] = {
    **{f"mode:{mid}": f"{DEFAULT_MODES[mid]['name']} mode" for mid in ORDER},
    **{f"effect:{e.name}": f"{e.name} effect" for e in EFFECTS if e.name != "Off"},     # "Off" = lights on / off
    "next": "Next quick mode", "toggle": "Lights on / off", "brighter": "Brighter", "dimmer": "Dimmer"}

DEFAULTS: dict[str, Keys] = {
    **{f"mode:{mid}": (CTRL_ALT, ord(str(i + 1))) for i, mid in enumerate(ORDER)},
    "toggle": (CTRL_ALT, ord("L")), "brighter": (CTRL_ALT, 0x26), "dimmer": (CTRL_ALT, 0x28)}

KEY_NAMES = {0x20: "Space", 0x21: "Page Up", 0x22: "Page Down", 0x23: "End", 0x24: "Home", 0x25: "Left", 0x26: "Up",
             0x27: "Right", 0x28: "Down", 0x2D: "Insert", 0x2E: "Delete",
             0x6A: "Num *", 0x6B: "Num +", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /",
             **{0x30 + i: str(i) for i in range(10)}, **{0x41 + i: chr(0x41 + i) for i in range(26)},
             **{0x60 + i: f"Num {i}" for i in range(10)}, **{0x70 + i: f"F{i + 1}" for i in range(24)}}
SYMBOL_KEYS = {*range(0xBA, 0xC1), *range(0xDB, 0xE0), 0xE2}       # their characters depend on the keyboard


# ---- keys ------------------------------------------------------------------------------------------
def key_name(vk: int) -> str:
    if vk in KEY_NAMES:
        return KEY_NAMES[vk]
    ch = ctypes.windll.user32.MapVirtualKeyW(vk, 2) & 0x7FFFFFFF         # 2 = key -> the character on it
    return chr(ch).upper() if ch > 32 else f"Key {vk}"


def mod_names(mods: int) -> list[str]:
    return [n for m, n in ((MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift")) if mods & m]


def text(keys: Keys | None) -> str:
    """(3, 82) -> "Ctrl+Alt+R"."""
    return "+".join([*mod_names(keys[0]), key_name(keys[1])]) if keys else ""


def parse(s: str) -> Keys | None:
    """"ctrl+alt+r" -> (3, 82), or None if it can't be read. The opposite of text()."""
    mods, rest = 0, s.strip()
    while "+" in rest[1:]:
        first, after = rest.split("+", 1)
        m = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT, "win": MOD_WIN,
             "windows": MOD_WIN, "altgr": CTRL_ALT}.get(first.strip().casefold())
        if m is None:
            break                                            # "Num +" has a plus of its own
        mods, rest = mods | m, after.strip()
    key = rest.casefold()
    vk = next((k for k, n in KEY_NAMES.items() if n.casefold() == key), None)
    if vk is None and len(rest) == 1:                        # a symbol, wherever it is on this keyboard
        vk = next((k for k in SYMBOL_KEYS if key_name(k).casefold() == key), None)
    return (mods, vk) if vk else None


def problem(mods: int, vk: int) -> str:
    """Why these keys can't be a shortcut ("" = they can)."""
    if mods & MOD_WIN or vk in (VK_LWIN, VK_RWIN):
        return "Shortcuts with the Windows key belong to Windows. Use Ctrl, Alt and Shift instead."
    if vk not in KEY_NAMES and vk not in SYMBOL_KEYS:
        return "This key can't be used. Pick a letter, a number, an arrow or an F key."
    if len(mod_names(mods)) < 2:
        return ("Hold at least two of Ctrl, Alt and Shift, for example Ctrl+Alt+R. "
                "Simpler ones, like Ctrl+C, are needed by other apps.")
    return ""


def valid(keys) -> Keys | None:
    """Keys from the settings file, or None if they make no sense."""
    if (isinstance(keys, (list, tuple)) and len(keys) == 2
            and all(isinstance(x, int) and not isinstance(x, bool) for x in keys) and not problem(*keys)):
        return keys[0], keys[1]
    return None


def typed_character(keys: Keys) -> str:
    """The character these keys type on the user's keyboard. AltGr counts as Ctrl+Alt in Windows, so on many
    keyboards a Ctrl+Alt shortcut takes a character away (AltGr+3 is # on a Turkish one)."""
    mods, vk = keys
    if mods & CTRL_ALT != CTRL_ALT:
        return ""
    u = ctypes.windll.user32
    u.GetKeyboardLayout.restype = ctypes.c_void_p
    down = (ctypes.c_ubyte * 256)()
    for k in (VK_CONTROL, 0xA2, VK_MENU, 0xA5) + ((VK_SHIFT, 0xA0) if mods & MOD_SHIFT else ()):
        down[k] = 0x80
    buf = ctypes.create_unicode_buffer(8)
    n = u.ToUnicodeEx(vk, 0, down, buf, 8, 4, ctypes.c_void_p(u.GetKeyboardLayout(0)))    # 4 = change nothing
    ch = buf.value[:1]
    return ch if n and ch.isprintable() and not ch.isspace() else ""


# ---- which action has which keys -------------------------------------------------------------------
def bindings(cfg: dict) -> dict[str, Keys]:
    """Every action that has a shortcut -> its keys. No two actions share the same keys."""
    saved = cfg.get("hotkeys") or {}
    out: dict[str, Keys] = {}
    for action in ACTIONS:                                   # the user's own choices come first
        keys = valid(saved.get(action))
        if keys and keys not in out.values():
            out[action] = keys
    for action, keys in DEFAULTS.items():
        removed = action in saved and saved[action] is None
        if action not in out and not removed and keys not in out.values():
            out[action] = keys
    return {a: out[a] for a in ACTIONS if a in out}


def action_for(cfg: dict, keys: Keys) -> str | None:
    return next((a for a, k in bindings(cfg).items() if k == keys), None)


def set_binding(cfg: dict, action: str, keys: Keys | None) -> None:
    """Give an action these keys (None = no shortcut). Another action that had them loses them."""
    saved = dict(cfg.get("hotkeys") or {})
    changes = {action: keys}
    other = action_for(cfg, keys) if keys else None
    if other and other != action:
        changes[other] = None
    for a, k in changes.items():
        if k == DEFAULTS.get(a):                             # nothing special any more
            saved.pop(a, None)
        else:
            saved[a] = list(k) if k else None
    cfg["hotkeys"] = saved


# ---- Windows ---------------------------------------------------------------------------------------
def _register(hwnd: int, hid: int, keys: Keys) -> bool:
    return bool(ctypes.windll.user32.RegisterHotKey(ctypes.c_void_p(hwnd), hid, keys[0] | MOD_NOREPEAT, keys[1]))


def register(hwnd: int, active: dict[str, Keys]) -> list[str]:
    """Switch these shortcuts on. Returns the actions Windows refused (another app uses the same keys)."""
    ids = list(ACTIONS)
    return [a for a, keys in active.items() if not _register(hwnd, ids.index(a) + 1, keys)]


def unregister(hwnd: int) -> None:
    for i in range(len(ACTIONS)):
        ctypes.windll.user32.UnregisterHotKey(ctypes.c_void_p(hwnd), i + 1)


def is_free(hwnd: int, keys: Keys) -> bool:
    """Can these keys be registered right now, or does another app already use them?"""
    ok = _register(hwnd, TEST_ID, keys)
    if ok:
        ctypes.windll.user32.UnregisterHotKey(ctypes.c_void_p(hwnd), TEST_ID)
    return ok


def keys_from_message(lparam: int) -> Keys:
    """WM_HOTKEY says which keys were pressed."""
    return lparam & 0xF, (lparam >> 16) & 0xFFFF


def held_modifiers() -> int:
    """Ctrl / Alt / Shift / Windows keys that are down right now."""
    down = ctypes.windll.user32.GetKeyState
    pairs = ((VK_CONTROL, MOD_CONTROL), (VK_MENU, MOD_ALT), (VK_SHIFT, MOD_SHIFT), (VK_LWIN, MOD_WIN),
             (VK_RWIN, MOD_WIN))
    return sum({m for vk, m in pairs if down(vk) & 0x8000})
