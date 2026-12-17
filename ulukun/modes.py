"""Quick Modes: one click sets a whole lighting setup (effect, its settings, brightness, keyboards).

A mode can be applied to all devices (Linked) or to single devices (Separate). Every mode is
adjustable: the user's changes live in cfg["modes"][id] and override the defaults below.
Only data is stored (brightness / strip / keyboards); name, icon and colors are fixed.
"""
from __future__ import annotations

import copy

from .effects import BY_NAME, SHARED_CAPTURE, Param

SCREEN_SYNC = "Screen Sync"
KEEP_KEYS = {"screen", *SHARED_CAPTURE}   # never stored in a mode: these belong to the one screen capture

ORDER = ["cinema", "day", "rest", "gaming", "music", "focus"]   # also Ctrl+Alt+1 ... 6

DEFAULT_MODES: dict[str, dict] = {
    "cinema": dict(
        name="Cinema", icon="", colors=("#ff4d6d", "#7b2ff7"),
        desc="Screen sync tuned for movies. Keyboards dimmed.",
        brightness=0.85,
        strip=dict(effect=SCREEN_SYNC, values=dict(smoothing_ms=150, saturation=1.2, dark_scenes=2.2,
                                               scene_cut_snap=True)),
        keyboards=dict(effect=SCREEN_SYNC, values={}, level=0.15)),
    "day": dict(
        name="Day", icon="", colors=("#ffb000", "#ff7800"),
        desc="Bright warm orange light at full brightness.",
        brightness=1.0,
        strip=dict(effect="Solid Color", values=dict(color1="#ff7800")),
        keyboards=dict(effect="Solid Color", values={}, level=1.0)),
    "rest": dict(
        name="Rest", icon="", colors=("#ff7800", "#5a0a12"),
        desc="The same warm orange, dimmed down to relax.",
        brightness=0.3,
        strip=dict(effect="Solid Color", values=dict(color1="#ff7800")),
        keyboards=dict(effect="Solid Color", values={}, level=0.6)),
    "gaming": dict(
        name="Gaming", icon="", colors=("#00f5d4", "#7b2ff7"),
        desc="Fastest screen sync with vivid colors, keyboards included.",
        brightness=1.0,
        strip=dict(effect=SCREEN_SYNC, values=dict(smoothing_ms=30, saturation=1.4, dark_scenes=1.8)),
        keyboards=dict(effect=SCREEN_SYNC, values={}, level=1.0)),
    "music": dict(
        name="Music", icon="", colors=("#f72585", "#4361ee"),
        desc="Lights dance to whatever your PC plays.",
        brightness=1.0,
        strip=dict(effect="Music Bars", values={}),
        keyboards=dict(effect="Music Pulse", values=dict(sensitivity=1.0), level=1.0)),
    "focus": dict(
        name="Focus", icon="", colors=("#e9ecef", "#4cc9f0"),
        desc="Steady soft white on all lights. Meant to stay still: easier on the eyes.",
        brightness=0.25,
        strip=dict(effect="Solid Color", values=dict(color1="#fff1e0")),
        keyboards=dict(effect="Solid Color", values={}, level=1.0)),
}

DATA_KEYS = ("brightness", "strip", "keyboards")

# ---- the simple "Adjust this mode" controls --------------------------------------------------
_BRIGHT = Param("brightness", "Brightness", "float", 1.0, 0.05, 1.0, 0.01,
                help="How bright this mode is. Saved into the mode, so it stays this way next time you pick it.\n"
                     "(The slider at the top dims everything at once, whatever mode is on.)")
_KB = Param("keyboards.level", "Keyboard brightness", "float", 1.0, 0.0, 1.0, 0.05,
            help="How bright the keyboards are in this mode, compared with the strip. 0 = keyboards off.")
_SMOOTH = Param("strip.values.smoothing_ms", "Smoothness (ms)", "int", 120, 0, 600, 10,
                help="How quickly the lights follow the picture.\nLow (20-60) = instant, best for games. "
                     "Around 100-150 = smooth, best for movies. High = slow, dreamy fades.")
_SAT = Param("strip.values.saturation", "Color strength", "float", 1.25, 0.5, 2.0, 0.05,
             help="How strong the colors are. 1 = same as the screen; higher = more vivid on the wall.")
_DARK = Param("strip.values.dark_scenes", "Dark scenes", "float", 2.0, 1.0, 3.0, 0.1,
              help="How dark the lights get in dark scenes. Higher = darker in night scenes, "
                   "lower = the wall stays brighter.")
_COLOR = Param("strip.values.color1", "Color", "color", "#ff7800",
               help="The color of the light. Click to choose.")
_GLOW = Param("strip.values.floor", "Background glow", "float", 0.03, 0.0, 0.3, 0.01,
              help="A faint glow that stays on in quiet parts of the music, so the wall never goes fully dark.")
_SENS = Param("keyboards.values.sensitivity", "Keyboard sensitivity", "float", 1.0, 0.2, 3.0, 0.1,
              help="How strongly the keyboards pulse with the music. Raise it if your music is quiet.")

ADJUST: dict[str, list[Param]] = {
    "cinema": [_BRIGHT, _SMOOTH, _SAT, _DARK, _KB],
    "gaming": [_BRIGHT, _SMOOTH, _SAT, _DARK, _KB],
    "day": [_BRIGHT, _COLOR, _KB],
    "rest": [_BRIGHT, _COLOR, _KB],
    "focus": [_BRIGHT, _COLOR, _KB],
    "music": [_BRIGHT, _GLOW, _SENS, _KB],
}


# ---- helpers -----------------------------------------------------------------------------------
def get_mode(cfg: dict, mid: str) -> dict:
    """Default mode merged with the user's saved adjustments."""
    m = copy.deepcopy(DEFAULT_MODES[mid])
    saved = cfg.get("modes", {}).get(mid)
    if saved:
        for k in DATA_KEYS:
            if k in saved:
                m[k] = copy.deepcopy(saved[k])
    return m


def get_value(mode: dict, path: str, default=None):
    cur = mode
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _effect_default(mode, path, default)
        cur = cur[part]
    return cur


def _effect_default(mode: dict, path: str, default):
    """A value the mode doesn't set explicitly -> the effect's own default."""
    parts = path.split(".")
    if len(parts) == 3 and parts[1] == "values":
        cls = BY_NAME.get(mode.get(parts[0], {}).get("effect"))
        for p in (cls.params if cls else []):
            if p.key == parts[2]:
                return p.default
    return default


def _set_path(mode: dict, path: str, value) -> None:
    parts = path.split(".")
    cur = mode
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value


def _store(cfg: dict, mid: str, mode: dict) -> None:
    cfg.setdefault("modes", {})[mid] = {k: copy.deepcopy(mode[k]) for k in DATA_KEYS}


def part_for(mode: dict, kind: str) -> tuple[str, dict, float]:
    """(effect, values, level) a device of this kind gets from the mode."""
    strip, kb = mode["strip"], mode["keyboards"]
    if kind == "Keyboard":
        vals = dict(strip.get("values", {})) if kb["effect"] == strip["effect"] else {}
        vals.update(kb.get("values", {}))
        return kb["effect"], vals, float(kb.get("level", 1.0))
    return strip["effect"], dict(strip.get("values", {})), 1.0


def apply_mode(engine, mid: str, keys: list[str] | None = None, fresh: bool = False,
               power_on: bool = True) -> None:
    """Put the given devices (default: all) into this mode. fresh=True restarts its effects.
    Picking a mode switches the lights on; merely changing its settings must not (power_on=False)."""
    m = get_mode(engine.cfg, mid)
    with engine._lock:
        for d in engine.devices:
            if keys is not None and d.info.key not in keys:
                continue
            eff, vals, level = part_for(m, d.info.kind)
            engine.assign(d.info.key, eff, vals, float(m["brightness"]) * level, mid, fresh=fresh)
        if power_on:
            engine.cfg["power"] = True
    engine.save()


def devices_in(engine, mid: str) -> list[str]:
    return [k for k in engine.keys() if engine.mode_for(k) == mid]


def adjust(engine, mid: str, path: str, value) -> None:
    """Change one setting of a mode, save it, and update every device currently in that mode."""
    m = get_mode(engine.cfg, mid)
    _set_path(m, path, value)
    _store(engine.cfg, mid, m)
    keys = devices_in(engine, mid)
    if keys:
        apply_mode(engine, mid, keys, power_on=False)
    else:
        engine.save()


def reset_mode(engine, mid: str) -> None:
    engine.cfg.setdefault("modes", {}).pop(mid, None)
    keys = devices_in(engine, mid)
    if keys:
        apply_mode(engine, mid, keys, power_on=False)
    else:
        engine.save()


def snapshot_into(engine, mid: str, keys: list[str] | None = None) -> None:
    """Save what the given devices (default: all) currently show as this mode."""
    keys = keys or engine.keys()
    devs = [engine.device(k) for k in keys if engine.device(k)]
    strip = next((d for d in devs if d.info.kind != "Keyboard"), None)
    kb = next((d for d in devs if d.info.kind == "Keyboard"), None)
    m = get_mode(engine.cfg, mid)
    if strip:
        a = engine.assignment(strip.info.key)
        m["brightness"] = float(a["brightness"])
        m["strip"] = dict(effect=a["effect"], values=_clean(engine.device_effect(strip.info.key).v))
    if kb:
        a = engine.assignment(kb.info.key)
        base = float(m["brightness"]) or 1.0
        same = a["effect"] == m["strip"]["effect"]
        level = 0.0 if not engine.device_enabled(kb.info.key) else min(1.0, float(a["brightness"]) / base)
        m["keyboards"] = dict(effect=a["effect"], values={} if same else _clean(engine.device_effect(kb.info.key).v),
                              level=level)
    _store(engine.cfg, mid, m)
    apply_mode(engine, mid, [*keys, *devices_in(engine, mid)], power_on=False)   # others in this mode follow too


def _clean(values: dict) -> dict:
    return {k: v for k, v in values.items() if k not in KEEP_KEYS}


def common_mode(engine, keys: list[str] | None = None) -> str | None:
    """The mode all these devices are in, or None if they differ / use hand-picked effects."""
    ms = {engine.mode_for(k) for k in (keys or engine.keys())}
    return ms.pop() if len(ms) == 1 else None


def label_for(engine, keys: list[str] | None = None) -> str:
    keys = keys or engine.keys()
    mid = common_mode(engine, keys)
    if mid in DEFAULT_MODES:
        return DEFAULT_MODES[mid]["name"]
    names = {engine.effect_name_for(k) for k in keys}
    if len(names) == 1 and not any(engine.mode_for(k) for k in keys):
        return names.pop()
    return "Mixed"
