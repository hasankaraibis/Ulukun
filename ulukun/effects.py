"""Effects.

Every effect is computed from LED *positions*, not LED indexes, so the same effect looks
right on a 65-LED screen strip, a 5-zone keyboard and a 6x21 per-key keyboard at once.
render() returns (N, 3) float sRGB 0..1; brightness, gamma and white balance are applied
afterwards by the engine.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .colors import hex_to_rgb, hsv, linear_to_srgb, saturate
from .screen import list_outputs

SCREENS = list_outputs()   # [(device_idx, output_idx, label)], main screen first
SHARED_CAPTURE = ("auto_crop", "bar_threshold")   # the screen is captured once: one value for every device


@dataclass
class Param:
    key: str
    label: str
    kind: str                 # float | int | color | bool | choice
    default: Any
    min: float = 0
    max: float = 1
    step: float = 0.01
    choices: list = field(default_factory=list)
    help: str = ""


@dataclass
class Geo:
    """Per-device geometry handed to effects."""
    xy: np.ndarray            # (N, 2) positions 0..1
    u: np.ndarray             # (N,) position along the LED chain 0..1
    leds: list                # Led objects (for Screen Sync)
    key: str


def help_for(p: Param) -> str:
    return p.help or HELP.get(p.key, "")


class Effect:
    name = "?"
    category = "Basic"
    description = ""
    params: list[Param] = []
    uses_screen = False
    uses_audio = False
    still = False             # True: shows the same until a setting (or the screen) changes
    independent = False       # True: random, and each device does its own thing (stars, raindrops)

    def __init__(self, values: dict | None = None) -> None:
        self.v = {p.key: p.default for p in self.params}
        if values:
            for p in self.params:
                if p.key in values and (p.kind != "choice" or values[p.key] in p.choices):
                    self.v[p.key] = values[p.key]
        self.state: dict[str, dict] = {}   # per-device scratch state

    def st(self, geo: Geo) -> dict:
        return self.state.setdefault(geo.key, {})

    def color(self, key: str) -> np.ndarray:
        return hex_to_rgb(self.v[key])

    def clock(self, ctx, geo: Geo, rate: float | None = None) -> float:
        """Animation time that runs `rate` times as fast as real time (default: the Speed setting).

        Moving the Speed slider only changes how fast the animation goes *from now on*. (Using
        "seconds since Ulukun started x speed" made the picture jump, since after an hour a tiny speed
        change moves the animation thousands of steps.) It starts at time x rate, so devices showing
        the same effect move in step, also one that is switched on later."""
        rate = self.v["speed"] if rate is None else rate
        st = self.st(geo)
        c = st.get("_clock")
        if c is None:
            c = st["_clock"] = [ctx.t, ctx.t * rate]
        c[1] += (ctx.t - c[0]) * rate
        c[0] = ctx.t
        return c[1]

    def render(self, ctx, geo: Geo) -> np.ndarray:  # pragma: no cover
        raise NotImplementedError


# Plain-language explanations shown behind the (i) icon. Param.help overrides these.
HELP = {
    "speed": "How fast the animation moves. 1 is normal, lower is slower, higher is faster.",
    "color1": "The main color of the effect. Click to choose a color.",
    "color2": "The second color the effect blends or switches to.",
    "background": "Color of LEDs that are not part of the moving light. Black means off.",
    "size": "How long one full rainbow / wave is. Small = many repeats around the screen, large = one long, slow fade.",
    "direction": "Which way the colors travel. 'Along strip' follows the LED order (around your screen); "
                 "'Left to right' / 'Top to bottom' use the physical position, so keyboards and the strip line up.",
    "saturation": "How strong the colors are. 0 = grey/white, 1 = normal, above 1 = extra vivid.",
    "min": "How dark the light gets at the lowest point of the breath. 0 = fully off.",
    "cx": "Horizontal center of the wheel (0 = left edge, 1 = right edge).",
    "cy": "Vertical center of the wheel (0 = top, 1 = bottom).",
    "reverse": "Spin the other way.",
    "twist": "How tightly the spiral is wound. 0 = plain color wheel.",
    "waves": "How many waves fit along the strip.",
    "tail": "Length of the fading tail behind the comet (as a fraction of the strip).",
    "rainbow": "Use changing rainbow colors instead of the fixed color.",
    "count": "How many moving points there are.",
    "minutes": "How long the sunrise takes to reach full brightness.",
    "loop": "Start again from dark when it finishes.",
    "density": "How many stars twinkle at the same time.",
    "drops": "How many raindrops fall at once.",
    "rate": "Average number of lightning strikes per minute.",
    "mode": "How sound frequencies are placed on the LEDs. Mirrored puts bass at both bottom ends and treble at "
            "the top of the screen.",
    "color_turn": "Rotates all colors of the spectrum (e.g. make bass blue instead of red).",
    "floor": "Faint glow that stays on when it's quiet, so the LEDs never go fully dark.",
    "mirror": "Grow the meter from both ends of the strip towards the middle (top of the screen).",
    "base": "Color shown with the general loudness of the music.",
    "beat": "Color that flashes on each bass beat (kick drum).",
    "sensitivity": "How strongly the light reacts to sound. Raise it if your music is quiet.",
}

SPEED = Param("speed", "Speed", "float", 1.0, 0.05, 5.0, 0.05)
COLOR1 = Param("color1", "Color", "color", "#ff2a00")
COLOR2 = Param("color2", "Second color", "color", "#0066ff")


# ---------------------------------------------------------------- basic ----
class Off(Effect):
    name = "Off"
    still = True

    def render(self, ctx, geo):
        return np.zeros((len(geo.u), 3), np.float32)


class SolidColor(Effect):
    name = "Solid Color"
    still = True
    params = [Param("color1", "Color", "color", "#ff5500")]

    def render(self, ctx, geo):
        return np.tile(self.color("color1"), (len(geo.u), 1))


class CalmBreath(Effect):
    name = "Calm Breath"
    params = [COLOR1, SPEED, Param("min", "Lowest level", "float", 0.05, 0, 0.8)]

    def render(self, ctx, geo):
        k = 0.5 - 0.5 * math.cos(self.clock(ctx, geo) * 2.0)
        k = self.v["min"] + (1 - self.v["min"]) * k * k
        return np.tile(self.color("color1") * k, (len(geo.u), 1))


class TwoColorFade(Effect):
    name = "Two-Color Fade"
    params = [COLOR1, COLOR2, SPEED]

    def render(self, ctx, geo):
        k = 0.5 + 0.5 * math.sin(self.clock(ctx, geo) * 3.0)
        c = self.color("color1") * k + self.color("color2") * (1 - k)
        return np.tile(c, (len(geo.u), 1))


class ColorDrift(Effect):
    name = "Color Drift"
    params = [SPEED, Param("saturation", "Saturation", "float", 1.0)]

    def render(self, ctx, geo):
        return np.tile(hsv(self.clock(ctx, geo) * 0.05, self.v["saturation"]), (len(geo.u), 1))


# -------------------------------------------------------------- rainbow ----
class RainbowRiver(Effect):
    name = "Rainbow River"
    category = "Rainbow"
    params = [SPEED, Param("size", "Rainbow size", "float", 1.0, 0.2, 4.0),
              Param("direction", "Direction", "choice", "Along strip", choices=["Along strip", "Left to right", "Top to bottom"])]

    def render(self, ctx, geo):
        d = self.v["direction"]
        pos = geo.u if d == "Along strip" else (geo.xy[:, 0] if d == "Left to right" else geo.xy[:, 1])
        return hsv(pos / self.v["size"] - self.clock(ctx, geo) * 0.15)


class ColorCarousel(Effect):
    name = "Color Carousel"
    category = "Rainbow"
    params = [SPEED, Param("cx", "Middle, left-right", "float", 0.5), Param("cy", "Middle, up-down", "float", 0.5),
              Param("reverse", "Turn around", "bool", False)]

    def render(self, ctx, geo):
        a = np.arctan2(geo.xy[:, 1] - self.v["cy"], geo.xy[:, 0] - self.v["cx"]) / (2 * np.pi)
        s = -1 if self.v["reverse"] else 1       # part of the rate, so Reverse turns around smoothly
        return hsv(a + self.clock(ctx, geo, s * self.v["speed"]) * 0.15)


class RainbowRings(Effect):
    name = "Rainbow Rings"
    category = "Rainbow"
    params = [SPEED, Param("size", "Ring size", "float", 0.6, 0.1, 3.0)]

    def render(self, ctx, geo):
        d = np.hypot(geo.xy[:, 0] - 0.5, geo.xy[:, 1] - 0.5)
        return hsv(d / self.v["size"] - self.clock(ctx, geo) * 0.2)


class Twister(Effect):
    name = "Twister"
    category = "Rainbow"
    params = [SPEED, Param("twist", "Twist", "float", 2.0, 0, 8)]

    def render(self, ctx, geo):
        dx, dy = geo.xy[:, 0] - 0.5, geo.xy[:, 1] - 0.5
        a = np.arctan2(dy, dx) / (2 * np.pi)
        return hsv(a + np.hypot(dx, dy) * self.v["twist"] - self.clock(ctx, geo) * 0.2)


class BlendWave(Effect):
    name = "Blend Wave"
    category = "Rainbow"
    params = [COLOR1, COLOR2, SPEED, Param("size", "Wave size", "float", 1.0, 0.2, 4.0)]

    def render(self, ctx, geo):
        k = 0.5 + 0.5 * np.sin((geo.u / self.v["size"] - self.clock(ctx, geo) * 0.2) * 2 * np.pi)
        return self.color("color1") * k[:, None] + self.color("color2") * (1 - k[:, None])


# ---------------------------------------------------------------- motion ---
class Swell(Effect):
    name = "Swell"
    category = "Motion"
    params = [COLOR1, COLOR2, SPEED, Param("waves", "Waves", "float", 3, 1, 10, 1)]

    def render(self, ctx, geo):
        k = 0.5 + 0.5 * np.sin(geo.u * self.v["waves"] * 2 * np.pi) * math.sin(self.clock(ctx, geo))
        return self.color("color1") * k[:, None] + self.color("color2") * (1 - k[:, None])


class ShootingStar(Effect):
    name = "Shooting Star"
    category = "Motion"
    params = [COLOR1, SPEED, Param("tail", "Tail length", "float", 0.25, 0.02, 1.0),
              Param("rainbow", "Rainbow head", "bool", False)]

    def render(self, ctx, geo):
        head = (self.clock(ctx, geo) * 0.25) % 1.0
        d = (head - geo.u) % 1.0
        k = np.clip(1 - d / self.v["tail"], 0, 1) ** 2
        c = hsv(np.full_like(geo.u, ctx.t * 0.1)) if self.v["rainbow"] else self.color("color1")
        return c * k[:, None]


class Glider(Effect):
    name = "Glider"
    category = "Motion"
    params = [COLOR1, Param("background", "Background", "color", "#000000"), SPEED,
              Param("size", "Size", "float", 0.08, 0.02, 0.5)]

    def render(self, ctx, geo):
        p = 0.5 - 0.5 * math.cos(self.clock(ctx, geo))
        k = np.clip(1 - np.abs(geo.u - p) / self.v["size"], 0, 1)[:, None]
        return self.color("color1") * k + self.color("background") * (1 - k)


class Fireflies(Effect):
    name = "Fireflies"
    category = "Motion"
    params = [COLOR1, COLOR2, SPEED, Param("count", "Dots", "int", 4, 1, 12, 1)]

    def render(self, ctx, geo):
        out = np.zeros((len(geo.u), 3), np.float32)
        n = int(self.v["count"])
        ph = self.clock(ctx, geo)
        for i in range(n):
            p = (ph * 0.1 * (1 + 0.37 * i) + i / n) % 1.0
            k = np.clip(1 - np.abs((geo.u - p + 0.5) % 1.0 - 0.5) / 0.05, 0, 1)[:, None]
            out = np.maximum(out, (self.color("color1") if i % 2 == 0 else self.color("color2")) * k)
        return out


class ColorPush(Effect):
    name = "Color Push"
    category = "Motion"
    params = [COLOR1, COLOR2, SPEED]

    def render(self, ctx, geo):
        p = (self.clock(ctx, geo) * 0.2) % 2.0
        first = (geo.u < p) if p < 1 else (geo.u >= p - 1)
        return np.where(first[:, None], self.color("color1"), self.color("color2"))


class FillUp(Effect):
    name = "Fill Up"
    category = "Motion"
    params = [SPEED, Param("rainbow", "New color each fill", "bool", True), COLOR1]

    def render(self, ctx, geo):
        cyc = self.clock(ctx, geo) * 0.3
        p, n = cyc % 1.0, math.floor(cyc)
        c = hsv(n * 0.17) if self.v["rainbow"] else self.color("color1")
        prev = hsv((n - 1) * 0.17) if self.v["rainbow"] else np.zeros(3, np.float32)
        return np.where((geo.u <= p)[:, None], c, prev)


class FirstLight(Effect):
    name = "First Light"
    category = "Motion"
    params = [Param("minutes", "Duration (minutes)", "float", 10, 1, 60, 1), Param("loop", "Loop", "bool", False)]

    def render(self, ctx, geo):
        st = self.st(geo)
        # progress 0..1 grows by elapsed time / duration, so a new duration keeps the current light and
        # only changes how long the rest takes (it used to jump, e.g. back to dark when made longer)
        k = st.get("k", 0.0) + max(0.0, ctx.t - st.get("t", ctx.t)) / (self.v["minutes"] * 60)
        k = k % 1.0 if self.v["loop"] else min(1.0, k)
        st["k"], st["t"] = k, ctx.t
        # deep red -> orange -> warm white, rising from the bottom
        col = np.array([1.0, 0.15 + 0.75 * k, 0.02 + 0.6 * k * k], np.float32) * (0.05 + 0.95 * k)
        rise = np.clip((1 - geo.xy[:, 1]) * 0.6 + k * 1.2 - 0.2, 0, 1)
        return col * rise[:, None]


# ------------------------------------------------------------- particles ---
class NightSky(Effect):
    name = "Night Sky"
    category = "Particles"
    params = [COLOR1, Param("density", "How many stars", "float", 0.3, 0.02, 1.0), SPEED,
              Param("rainbow", "Many colors", "bool", True)]
    independent = True

    def render(self, ctx, geo):
        st = self.st(geo)
        n = len(geo.u)
        if "lvl" not in st or len(st["lvl"]) != n:     # first frame, or the device now has more/fewer LEDs
            st["lvl"], st["hue"] = np.zeros(n, np.float32), np.random.rand(n).astype(np.float32)
        lvl, hue = st["lvl"], st["hue"]
        lvl *= math.exp(-ctx.dt * 1.5 * self.v["speed"])
        spawn = np.random.rand(n) < self.v["density"] * ctx.dt * self.v["speed"]
        lvl[spawn] = 1.0
        hue[spawn] = np.random.rand(int(spawn.sum()))
        c = hsv(hue) if self.v["rainbow"] else np.tile(self.color("color1"), (n, 1))
        return c * lvl[:, None]


class Rain(Effect):
    name = "Rain"
    category = "Particles"
    params = [COLOR1, SPEED, Param("drops", "Drops", "int", 8, 1, 40, 1), Param("rainbow", "Many colors", "bool", False)]
    independent = True

    def render(self, ctx, geo):
        st = self.st(geo)
        drops = st.setdefault("drops", [])
        del drops[int(self.v["drops"]):]          # fewer drops chosen: remove the extra ones
        while len(drops) < self.v["drops"]:
            drops.append([np.random.rand(), -np.random.rand(), np.random.rand(), 0.4 + np.random.rand()])
        out = np.zeros((len(geo.u), 3), np.float32)
        for d in drops:
            d[1] += ctx.dt * 0.5 * self.v["speed"] * d[3]
            if d[1] > 1.2:
                d[:] = [np.random.rand(), -0.1, np.random.rand(), 0.4 + np.random.rand()]
            dist = np.hypot((geo.xy[:, 0] - d[0]) * 3, np.clip(d[1] - geo.xy[:, 1], -1, 1) * 1.0)
            k = np.clip(1 - dist / 0.25, 0, 1) * (geo.xy[:, 1] <= d[1] + 0.03)
            c = hsv(np.array([d[2]]))[0] if self.v["rainbow"] else self.color("color1")
            out = np.maximum(out, c * k[:, None])
        return out


class Thunderstorm(Effect):
    name = "Thunderstorm"
    category = "Particles"
    params = [Param("color1", "Color", "color", "#bcd4ff"), Param("rate", "Strikes per minute", "float", 12, 1, 60, 1)]

    SLOTS = 20                 # strikes are decided 20 times a second ...

    def render(self, ctx, geo):
        # ... by dice that depend only on the time, not on the device, so the strip and the keyboards
        # flash together like one storm (each device used to roll its own dice and flash on its own)
        st = self.st(geo)
        slot = int(ctx.t * self.SLOTS)
        last = st.get("slot", slot)
        lvl = st.get("lvl", 0.0) * math.exp(-max(0.0, ctx.t - st.get("t", ctx.t)) * 6)
        for s in range(max(last + 1, slot - self.SLOTS), slot + 1):
            if _dice(s, 0) < self.v["rate"] / 60 / self.SLOTS:
                lvl, st["where"] = 1.0, _dice(s, 1)
        st.update(slot=slot, lvl=lvl, t=ctx.t)
        near = np.clip(1.2 - np.abs(geo.xy[:, 0] - st.get("where", 0.5)) * 2, 0.2, 1)
        flick = 0.6 + 0.4 * _dice(int(ctx.t * 30), 2)
        return self.color("color1") * (lvl * flick * near)[:, None]


_SALT = int.from_bytes(os.urandom(4), "little")     # a different storm every time Ulukun starts


def _dice(n: int, k: int) -> float:
    """A random number 0..1 that is the same for the same (n, k) on every device."""
    x = (n * 0x9E3779B1 + k * 0x85EBCA77 + _SALT) & 0xFFFFFFFF
    x ^= x >> 16
    x = (x * 0x7FEB352D) & 0xFFFFFFFF
    x ^= x >> 15
    x = (x * 0x846CA68B) & 0xFFFFFFFF
    x ^= x >> 16
    return x / 2**32


# ------------------------------------------------------------------ audio ---
class MusicBars(Effect):
    name = "Music Bars"
    category = "Audio"
    uses_audio = True
    params = [Param("mode", "Map frequencies", "choice", "Along strip (mirrored)",
                    choices=["Along strip (mirrored)", "Along strip", "Left to right"]),
              Param("color_turn", "Turn the colors", "float", 0.0, 0, 1),
              Param("floor", "Background glow", "float", 0.03, 0, 0.3)]

    def render(self, ctx, geo):
        bands = ctx.audio.bands
        m = self.v["mode"]
        pos = geo.xy[:, 0] if m == "Left to right" else geo.u
        if m.endswith("(mirrored)"):
            pos = 1 - np.abs(pos * 2 - 1)    # bass at both ends, treble in the middle (top of screen)
        i = np.clip((pos * (len(bands) - 1)).astype(int), 0, len(bands) - 1)
        lvl = bands[i]
        c = hsv(self.v["color_turn"] + pos * 0.75, 1.0, 1.0)
        return c * np.maximum(lvl, self.v["floor"])[:, None]


class LoudnessMeter(Effect):
    name = "Loudness Meter"
    category = "Audio"
    uses_audio = True
    params = [Param("mirror", "From both ends", "bool", True)]

    def render(self, ctx, geo):
        pos = 1 - np.abs(geo.u * 2 - 1) if self.v["mirror"] else geo.u
        lit = pos <= ctx.audio.level * 1.1
        c = hsv(0.33 - pos * 0.33)          # green -> yellow -> red
        return c * lit[:, None]


class MusicPulse(Effect):
    name = "Music Pulse"
    category = "Audio"
    uses_audio = True
    params = [Param("base", "Base color", "color", "#3000ff"), Param("beat", "Beat flash color", "color", "#ff2000"),
              Param("sensitivity", "Sensitivity", "float", 1.0, 0.2, 3.0)]

    def render(self, ctx, geo):
        a = ctx.audio
        s = self.v["sensitivity"]
        k = min(1.0, a.level * s)
        c = self.color("base") * (0.15 + 0.85 * k) + self.color("beat") * min(1.0, a.beat * s)
        return np.tile(np.clip(c, 0, 1), (len(geo.u), 1))


# ---------------------------------------------------------------- screen ---
class ScreenSync(Effect):
    name = "Screen Sync"
    category = "Screen"
    uses_screen = still = True
    description = ("Copies the colors at the edges of your screen onto the lights behind it, so the picture seems "
                   "to extend onto the wall. Black bars of movies are detected and skipped automatically.")
    params = [
        Param("smoothing_ms", "Smoothing (ms)", "int", 120, 0, 1000, 10,
              help="How long the lights take to catch up with the picture, in milliseconds.\n"
                   "0 = instant (can flicker on busy scenes). 80-150 = smooth but responsive (recommended).\n"
                   "Above 400 = slow, dreamy fades."),
        Param("scene_cut_snap", "Snap on scene cuts", "bool", True,
              help="When the movie cuts to a completely different shot, jump to the new colors immediately "
                   "instead of slowly fading. Keeps the light in sync with the picture."),
        Param("saturation", "Saturation", "float", 1.25, 0.0, 2.5, 0.05,
              help="How strong the colors are. LEDs on a wall look paler than the screen, so a little extra "
                   "(1.2-1.4) usually matches the picture best. 1 = exact screen colors, 0 = white light only."),
        Param("vivid", "Favor vivid colors", "float", 0.6, 0.0, 1.0, 0.05,
              help="When an area has mixed colors, give more weight to the bright and colorful pixels.\n"
                   "0 = plain average (tends to grey/brown). 0.5-0.8 = keeps colors alive (recommended)."),
        Param("depth", "Edge depth", "float", 0.12, 0.03, 0.5, 0.01,
              help="How far into the picture each LED looks, as a part of the screen size.\n"
                   "Small (0.05-0.1) = only the very edge, quick and precise. Large (0.3+) = more of the picture, "
                   "calmer, more like the overall mood."),
        Param("spread", "LED overlap", "float", 1.4, 0.5, 3.0, 0.1,
              help="How wide the area for each LED is compared to the space between LEDs.\n"
                   "1 = each LED only sees its own slice. Higher = neighbouring LEDs share pixels, giving softer, "
                   "smoother gradients along the wall."),
        Param("auto_crop", "Detect black bars (cinema)", "bool", True,
              help="Finds the black bars above/below (letterbox) or left/right (pillarbox) of a movie and "
                   "samples only the real picture, so the lights don't go dark at the top. Works on its own; "
                   "no need to set a crop by hand. The preview shows when bars are detected.\n"
                   "One setting for all devices (the screen is captured once): changing it on one device "
                   "changes it on all."),
        Param("bar_threshold", "Black bar threshold", "int", 18, 2, 60, 1,
              help="How dark a row of pixels must be (0-255) to count as a black bar.\n"
                   "Video black is never perfectly 0, so this must be above 0. Raise it (25-35) if bars are not "
                   "detected; lower it if dark movie scenes get cropped by mistake.\n"
                   "One setting for all devices (the screen is captured once)."),
        Param("dark_scenes", "Dark scenes", "float", 2.0, 1.0, 3.0, 0.1,
              help="How dark the lights get when the picture is dark.\n"
                   "A screen shows dark colors much dimmer than an LED does at the same value, so without this a "
                   "dark-blue night scene lights the wall bright blue.\n"
                   "1 = no correction (dark scenes look too bright). 2 = matches the screen (recommended). "
                   "3 = only bright scenes light up the wall."),
        Param("min_brightness", "Minimum brightness", "float", 0.0, 0.0, 0.3, 0.01,
              help="Keeps a faint glow during very dark scenes instead of switching the lights fully off. "
                   "0 = off in black scenes."),
        Param("screen", "Screen", "choice", SCREENS[0][2], choices=[s[2] for s in SCREENS],
              help="Which monitor to copy colors from. 'Main screen' is the one Windows marks as main display."),
    ]

    def render(self, ctx, geo):
        sc = ctx.screen
        # the screen is captured once for all devices; if each device pushed its own capture settings,
        # two devices with different values would switch them back and forth every frame
        if getattr(ctx, "capture_owner", geo.key) == geo.key:
            sc.auto_crop = self.v["auto_crop"]
            sc.bar_threshold = int(self.v["bar_threshold"])
            dev, out_i = next(((d, o) for d, o, label in SCREENS if label == self.v["screen"]), SCREENS[0][:2])
            if (sc.device_idx, sc.output_idx) != (dev, out_i):
                sc.device_idx, sc.output_idx = dev, out_i
                sc.restart()
        st = self.st(geo)
        lin = sc.sample(geo.leds, self.v["depth"], self.v["spread"], self.v["vivid"])
        if lin is None:
            out = st.get("out")
            return out if out is not None and len(out) == len(geo.u) else np.zeros((len(geo.u), 3), np.float32)
        tgt = saturate(linear_to_srgb(lin).astype(np.float32), self.v["saturation"])
        tgt = tgt ** self.v["dark_scenes"]          # LED response: dark picture -> dim light
        mb = self.v["min_brightness"]
        if mb > 0:
            tgt = np.maximum(tgt, mb)
        prev = st.get("out")
        if prev is not None and prev.shape != tgt.shape:   # the device now has more/fewer LEDs
            prev = None
        tau = self.v["smoothing_ms"] / 1000
        if prev is None or tau <= 0 or (self.v["scene_cut_snap"] and sc.scene_cut_at > st.get("cut_seen", 0)):
            st["cut_seen"] = sc.scene_cut_at
            out = tgt
        else:
            a = 1 - math.exp(-ctx.dt / tau)
            out = prev + (tgt - prev) * a      # values are ~linear light here, so a plain blend fades naturally
        st["out"] = out
        return out


EFFECTS: list[type[Effect]] = [
    ScreenSync, SolidColor, CalmBreath, TwoColorFade, ColorDrift,
    RainbowRiver, ColorCarousel, RainbowRings, Twister, BlendWave,
    Swell, ShootingStar, Glider, Fireflies, ColorPush, FillUp, FirstLight,
    NightSky, Rain, Thunderstorm,
    MusicBars, LoudnessMeter, MusicPulse,
    Off,
]
BY_NAME = {e.name: e for e in EFFECTS}

_DESCRIPTIONS = {
    "Solid Color": "One steady color on every light.",
    "Calm Breath": "One color slowly fades in and out, like breathing.",
    "Two-Color Fade": "Smoothly fades back and forth between two colors.",
    "Color Drift": "All lights show the same color, slowly moving through the whole rainbow.",
    "Rainbow River": "A rainbow that travels around your screen and across your keyboards.",
    "Color Carousel": "A rainbow spinning around a center point.",
    "Rainbow Rings": "Rainbow rings that grow outward from the middle.",
    "Twister": "A rotating rainbow spiral.",
    "Blend Wave": "A wave that blends between your two chosen colors and moves along the lights.",
    "Swell": "Two colors that ripple back and forth like a standing wave.",
    "Shooting Star": "A bright dot with a fading tail racing around the strip.",
    "Glider": "A single soft dot gliding back and forth.",
    "Fireflies": "Several dots moving at different speeds.",
    "Color Push": "One color pushes the other along the strip, then they swap.",
    "Fill Up": "The lights fill up one by one with a color, then refill with the next.",
    "First Light": "A slow sunrise from deep red to warm white. Nice as a wake-up or evening light.",
    "Night Sky": "Random lights twinkle like stars.",
    "Rain": "Drops of light falling from top to bottom.",
    "Thunderstorm": "Random flashes like a thunderstorm.",
    "Music Bars": "Music visualizer. Each part of the strip shows a different pitch (bass to treble) and "
                      "lights up with its loudness. Uses whatever your PC is playing; no microphone needed.",
    "Loudness Meter": "A volume meter: the louder the sound, the further the lights fill (green to red).",
    "Music Pulse": "All lights pulse with the music and flash on bass beats.",
    "Off": "All lights off on this device.",
}
for _e in EFFECTS:
    _e.description = _e.description or _DESCRIPTIONS.get(_e.name, "")
