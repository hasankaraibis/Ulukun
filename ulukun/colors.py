"""Color helpers (vectorised numpy)."""
from __future__ import annotations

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
