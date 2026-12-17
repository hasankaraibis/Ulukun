"""Where a light stands, seen from the front of the monitor.

Effects need to know where every LED is within its own light. Screen Sync needs to know which part of the picture an LED
copies. Both follow from the light's shape and the place the user picked for it:

  "point"   the whole light has one color (a bulb)
  "line"    LEDs in a row (a strip, a light bar, a lamp with several colors)
  "map"     LEDs whose positions are known (panels, a matrix, the keys of a keyboard)
"""
from __future__ import annotations

from .base import Led

MAX_PER_SIDE = 400
CORNERS = ["Bottom left", "Top left", "Top right", "Bottom right"]          # clockwise order
DIRECTIONS = ["Clockwise", "Counterclockwise"]
SIDES = ("left", "top", "right", "bottom")
DEFAULT_LAYOUT = {"left": 17, "top": 30, "right": 18, "bottom": 0,          # an SK0127 on a 24-27 inch monitor
                  "start": CORNERS[0], "direction": DIRECTIONS[0]}

PLACES = ["Around the screen", "Behind the screen", "Left of the screen", "Right of the screen", "Above the screen",
          "Below the screen", "Somewhere in the room"]
AROUND, BEHIND, LEFT, RIGHT, ABOVE, BELOW, ROOM = PLACES
RUNS = ["Bottom to top", "Top to bottom", "Left to right", "Right to left"]
UP, DOWN, EAST, WEST = RUNS
ENOUGH_FOR_AROUND = 8            # fewer LEDs than this can't go round a screen

SIDE_OF = {LEFT: "left", RIGHT: "right", ABOVE: "top", BELOW: "bottom"}
SPOT = {LEFT: (0.0, 0.5), RIGHT: (1.0, 0.5), ABOVE: (0.5, 0.0), BELOW: (0.5, 1.0)}
# where a one-color light sits on the way round the screen, so a rainbow reaches it together with the strip next to it
WAY = {LEFT: 0.13, RIGHT: 0.87}


def _count(v, fallback: int) -> int:
    try:
        return min(MAX_PER_SIDE, max(0, int(v)))
    except (TypeError, ValueError):
        return fallback


def clean_layout(layout: dict | None) -> dict:
    """A complete, valid strip layout whatever was stored."""
    out = {**DEFAULT_LAYOUT, **{k: v for k, v in (layout or {}).items() if k in DEFAULT_LAYOUT}}
    for side in SIDES:
        out[side] = _count(out[side], DEFAULT_LAYOUT[side])
    if not any(out[s] for s in SIDES):
        out["top"] = 1                                # a strip has at least one light
    if out["start"] not in CORNERS:
        out["start"] = CORNERS[0]
    if out["direction"] not in DIRECTIONS:
        out["direction"] = DIRECTIONS[0]
    return out


def guess_layout(n: int) -> dict:
    """LED counts for a strip of n LEDs round a wide monitor, without the bottom: a start for the user to correct."""
    side = round(n * 9 / 34)                          # 9 : 16 : 9
    return {"left": side, "top": max(0, n - 2 * side), "right": side, "bottom": 0}


def strip_leds(left: int, top: int, right: int, bottom: int = 0, start: str = CORNERS[0],
               direction: str = DIRECTIONS[0]) -> list[Led]:
    """LED positions for a strip around a monitor, in the order of the strip.

    start      the corner (seen from the front) where the first LED is
    direction  which way the strip runs from there. Sides with 0 LEDs are skipped."""
    corner = {"Bottom left": (0.0, 1.0), "Top left": (0.0, 0.0), "Top right": (1.0, 0.0), "Bottom right": (1.0, 1.0)}
    # side i runs from corner i to the next one, clockwise
    sides = [("left", left), ("top", top), ("right", right), ("bottom", bottom)]
    i = CORNERS.index(start)
    if direction == DIRECTIONS[0]:
        walk = [(sides[(i + k) % 4], CORNERS[(i + k) % 4], CORNERS[(i + k + 1) % 4]) for k in range(4)]
    else:
        walk = [(sides[(i - 1 - k) % 4], CORNERS[(i - k) % 4], CORNERS[(i - 1 - k) % 4]) for k in range(4)]
    leds: list[Led] = []
    for (side, n), a, b in walk:
        (x0, y0), (x1, y1) = corner[a], corner[b]
        for j in range(n):
            t = (j + 0.5) / n
            x, y = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t
            leds.append(Led(x=x, y=y, side=side, sx=x, sy=y, name=f"{side} {j + 1}"))
    return leds


# ---- any other light ---------------------------------------------------------------------------------------
def places_for(shape: str, n: int) -> list[str]:
    """The places that make sense for this light."""
    return PLACES if shape == "line" and n >= ENOUGH_FOR_AROUND else PLACES[1:]


def natural_run(place: str) -> str:
    """How a straight light usually lies there."""
    return UP if place in (LEFT, RIGHT, ROOM) else EAST


def usual_place(shape: str, n: int, kind: str) -> str:
    """Where such a light probably stands, until the user says it."""
    if kind in ("Keyboard", "Mouse", "Mouse mat", "Gamepad", "Headset stand"):
        return BELOW
    return AROUND if shape == "line" and n >= 20 and kind == "LED Strip" else ROOM


def clean_placement(placement: dict | None, shape: str, n: int, kind: str = "") -> dict:
    """A complete, valid placement whatever was stored."""
    p = dict(placement or {})
    if p.get("place") not in places_for(shape, n):
        p["place"] = usual_place(shape, n, kind)
    if p.get("runs") not in RUNS:
        p["runs"] = natural_run(p["place"])
    if shape == "line":
        p = {**guess_layout(n), **p}
    return {"place": p["place"], "runs": p["runs"], **clean_layout(p)}


def make_leds(shape: str, n: int, placement: dict, points: list[tuple[float, float]] | None = None) -> list[Led]:
    """The LEDs of a light of this shape, standing there. Their order is the order of the light itself."""
    place, runs = placement["place"], placement["runs"]
    side = SIDE_OF.get(place)
    if shape == "line" and place == AROUND:
        return strip_leds(*(placement[k] for k in (*SIDES, "start", "direction")))
    if shape == "point":
        x, y = SPOT.get(place, (0.5, 0.5))
        return [Led(x=x, y=y, side=side or "whole", sx=x, sy=y, span=1.0, u=WAY.get(place, 0.5), name="Light")]
    if shape == "line":
        upright = runs in (UP, DOWN)
        points = []
        for i in range(n):
            t = (i + 0.5) / n
            t = 1 - t if runs in (UP, WEST) else t
            points.append((0.5, t) if upright else (t, 0.5))
    n = max(1, len(points))
    leds = []
    for i, (x, y) in enumerate(points):
        led = Led(x=x, y=y, name=f"Light {i + 1}")
        if side in ("left", "right"):                 # next to the screen: each LED copies the edge at its own height
            level = shape == "line" and runs in (EAST, WEST)
            led.side, led.sx, led.sy = side, SPOT[place][0], 0.5 if level else y
            led.span = 1.0 if level else max(1 / n, 0.05)
        elif side:                                    # above or below: ... at its own distance from the left
            level = shape == "line" and runs in (UP, DOWN)
            led.side, led.sx, led.sy = side, 0.5 if level else x, SPOT[place][1]
            led.span = 1.0 if level else max(1 / n, 0.05)
        elif place == ROOM and shape == "line":
            led.side, led.span = "whole", 1.0
        else:                                         # the picture itself, in small
            led.side, led.sx, led.sy = "area", x, y
            led.span = min(0.4, max(0.06, 1.5 / n ** 0.5))
        leds.append(led)
    return leds


def normalize(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Positions in any unit -> 0..1 in both directions, proportions kept, centered."""
    if not points:
        return []
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    w, h = max(xs) - min(xs), max(ys) - min(ys)
    size = max(w, h) or 1.0
    x0, y0 = min(xs) - (size - w) / 2, min(ys) - (size - h) / 2
    pad = 0.5 / max(2.0, len(points) ** 0.5)          # LEDs are never exactly on the border
    return [(pad + (x - x0) / size * (1 - 2 * pad), pad + (y - y0) / size * (1 - 2 * pad)) for x, y in points]
