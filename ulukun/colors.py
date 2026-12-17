"""Color helpers (vectorised numpy)."""
from __future__ import annotations

import colorsys

import numpy as np

# sRGB <-> linear lookup tables
_SRGB = np.arange(256, dtype=np.float32) / 255.0
SRGB_TO_LINEAR = np.where(_SRGB <= 0.04045, _SRGB / 12.92, ((_SRGB + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return np.where(x <= 0.0031308, x * 12.92, 1.055 * np.power(x, 1 / 2.4) - 0.055)


def hsv(h, s=1.0, v=1.0) -> np.ndarray:
    """h, s, v arrays (h in turns, wraps). Returns (..., 3) float RGB 0..1."""
    h = np.asarray(h, np.float32) % 1.0
    s = np.broadcast_to(np.asarray(s, np.float32), h.shape)
    v = np.broadcast_to(np.asarray(v, np.float32), h.shape)
    i = np.floor(h * 6).astype(np.int32) % 6
    f = h * 6 - np.floor(h * 6)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    r = np.choose(i, [v, q, p, p, t, v])
    g = np.choose(i, [t, v, v, q, p, p])
    b = np.choose(i, [p, p, t, v, v, q])
    return np.stack([r, g, b], axis=-1)


def hex_to_rgb(h: str) -> np.ndarray:
    h = h.lstrip("#")
    return np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], np.float32) / 255.0


def saturate(rgb: np.ndarray, amount: float) -> np.ndarray:
    """amount 1 = unchanged, >1 more saturated, 0 = grey."""
    luma = (rgb @ np.array([0.2126, 0.7152, 0.0722], np.float32))[..., None]
    return np.clip(luma + (rgb - luma) * amount, 0.0, 1.0)


# ---- one color for lamps (r, g, b as 0..255, the way LEDs are driven: twice the number = twice the light) ------
def to_hsv(rgb) -> tuple[float, float, float]:
    """Hue, saturation and value, all 0..1."""
    return colorsys.rgb_to_hsv(*(float(v) / 255 for v in rgb))


def split_level(rgb) -> tuple[np.ndarray, float]:
    """The pure color (its strongest part = 1) and how bright it is, 0..1."""
    c = np.asarray(rgb, np.float32) / 255
    top = float(c.max())
    return (c / top if top > 0 else np.ones(3, np.float32)), top


_TO_XYZ = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]], np.float32)


def to_xy(rgb) -> tuple[float, float]:
    """The color as a point in the CIE diagram, which is how Hue lamps are told a color."""
    x, y, z = _TO_XYZ @ split_level(rgb)[0]
    total = float(x + y + z)
    return float(x) / total, float(y) / total
