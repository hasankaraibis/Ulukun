"""Screen capture and edge sampling for Screen Sync.

  * DXGI desktop duplication at up to 60 fps (dxcam). Only every 9th pixel or so is read (see PixelPicker):
    converting whole pictures kept more than one processor core busy
  * automatic letterbox / pillarbox detection with a realistic threshold (video black is
    never 0) and hysteresis: bars must be stable before cropping more, while content
    appearing inside a bar un-crops quickly. Fades to black never trigger a crop.
  * every LED samples the screen region right next to its physical position, inside
    the picture (never the black bars)
  * averaging in linear light. The HUE comes from a weighted average that favors
    saturated pixels (colors stay vivid instead of turning grey/brown), but the
    BRIGHTNESS is the plain area average, so a mostly dark area gives dim light even
    if it contains a few bright pixels.
  * scene-cut detection, so smoothing never smears colors across a hard cut
"""
from __future__ import annotations

import ctypes
import logging
import re
import threading
import time
from dataclasses import dataclass

import numpy as np

from .colors import SRGB_TO_LINEAR
from .watchdog import dog
from .worker import OneAtATime

log = logging.getLogger("ulukun.screen")

TARGET_ROWS = 120  # downscaled analysis height (1080p -> 120x213)
LUMA = np.array([0.2126, 0.7152, 0.0722], np.float32)


def list_outputs() -> list[tuple[int, int, str]]:
    """[(device_idx, output_idx, label)] for every monitor, main screen first."""
    try:
        import dxcam
        info = dxcam.output_info()
    except Exception:
        return [(0, 0, "Main screen")]
    rows = []
    for d, o, w, h, prim in re.findall(r"Device\[(\d+)\] Output\[(\d+)\]: Res:\((\d+), (\d+)\) Rot:\d+ Primary:(\w+)", info):
        rows.append((int(d), int(o), int(w), int(h), prim == "True"))
    rows.sort(key=lambda r: (not r[4], r[0], r[1]))
    out = []
    for i, (d, o, w, h, prim) in enumerate(rows):
        name = "Main screen" if prim else ("Second screen" if i == 1 else f"Screen {i + 1}")
        out.append((d, o, f"{name} ({w}x{h})"))
    return out or [(0, 0, "Main screen")]


@dataclass
class Crop:
    top: int = 0
    bottom: int = 0  # rows cut at the bottom
    left: int = 0
    right: int = 0


class PixelPicker:
    """Takes the place of dxcam's converter, which turns the whole picture into RGB first. Reads only the pixels that
    are needed, straight from the copy the graphics card made: (about TARGET_ROWS, ..., 3) RGB."""

    def process(self, rect, width: int, height: int, region, rotation_angle: int) -> np.ndarray:
        rows, cols = (height, width) if rotation_angle in (0, 180) else (width, height)
        raw = np.ctypeslib.as_array(ctypes.cast(rect.pBits, ctypes.POINTER(ctypes.c_ubyte)), shape=(rows * rect.Pitch,))
        step = max(1, height // TARGET_ROWS)
        small = raw.reshape(rows, rect.Pitch // 4, 4)[::step, :cols:step, 2::-1]            # BGRA -> RGB
        return np.ascontiguousarray(np.rot90(small, -(rotation_angle // 90)))              # a screen on its side


class ScreenSampler:
    def __init__(self) -> None:
        self.device_idx = 0
        self.output_idx = 0
        self.fps = 60
        self.auto_crop = True
        self.bar_threshold = 18       # 0..255: pixels darker than this count as "black bar"
        self.manual_crop: Crop | None = None
        self.error: str | None = None
        self.frame_id = 0
        self.capture_fps = 0.0
        self.crop = Crop()
        self.scene_cut_at = 0.0       # time of the last detected hard cut
        self._small: np.ndarray | None = None  # the last picture, downscaled
        self._small_with: tuple = ()          # ... and the settings and black bars it was read with
        self._lin: np.ndarray | None = None   # (3, h, w) linear float32, downscaled
        self._shape = (0, 0)
        self._thumb: np.ndarray | None = None
        self._cand: Crop | None = None
        self._cand_since = 0.0
        self._sat_cache: dict = {}            # vivid -> (frame_id, sums)
        self.on_frame = None                  # called after every new picture
        self._box_cache: dict[int, tuple] = {}
        self._lock = threading.Lock()
        self._worker = OneAtATime("screen", self._loop)

    # -- lifecycle: capture only runs while Screen Sync uses it (never two threads at once, see worker.py)
    @property
    def running(self) -> bool:
        return self._worker.running

    def acquire(self) -> None:
        self._worker.acquire()

    def release(self) -> None:
        self._worker.release()

    def restart(self) -> None:
        self._worker.restart()

    # -- capture thread -----------------------------------------------------
    def _loop(self, halt: threading.Event) -> None:
        began = time.perf_counter()
        try:
            import dxcam
            cam = dxcam.create(device_idx=self.device_idx, output_idx=self.output_idx, output_color="RGB")
            if cam is None:
                raise RuntimeError(f"screen {self.device_idx}/{self.output_idx} not available")
            cam._processor = PixelPicker()
        except Exception as e:
            self.error = f"Screen capture failed: {e}"
            log.warning("Screen capture couldn't start on screen %d/%d: %s", self.device_idx, self.output_idx, e)
            return
        self.error = None
        log.info("Screen capture started: screen %d/%d, %dx%d, ready in %.0f ms", self.device_idx, self.output_idx,
                 cam.width, cam.height, (time.perf_counter() - began) * 1000)
        dog.resume("screen capture")
        frames, t_count, total, why = 0, time.perf_counter(), 0, "turned off"
        try:
            while not halt.is_set():
                t0 = time.perf_counter()
                dog.beat("screen capture")
                frame = cam.grab_view()
                took = time.perf_counter() - t0
                if took > 0.5:
                    log.warning("Reading the screen took %.1f s (Windows was busy, or the screen changed mode)", took)
                if frame is not None:  # None = screen unchanged since last grab
                    self._process(frame)
                    frames += 1
                    total += 1
                now = time.perf_counter()
                if now - t_count >= 1.0:
                    self.capture_fps, frames, t_count = frames / (now - t_count), 0, now
                sleep = 1.0 / self.fps - (time.perf_counter() - t0)
                if sleep > 0:
                    halt.wait(sleep)
        except Exception as e:
            self.error = f"Screen capture error: {e}"
            why = f"error: {e}"
            log.warning("Screen capture stopped by an error: %s", e)
        finally:
            dog.pause("screen capture")
            t0 = time.perf_counter()
            try:
                cam.release()
                del cam
            except Exception as e:
                log.warning("Closing the screen reader failed: %s", e)
            log.info("Screen capture stopped (%s) after %.1f s, %d new pictures; closed in %.0f ms", why,
                     t0 - began, total, (time.perf_counter() - t0) * 1000)

    def _process(self, frame: np.ndarray) -> None:
        step = max(1, frame.shape[0] // TARGET_ROWS)
        small = frame[::step, ::step]
        h, w = small.shape[:2]
        now = time.perf_counter()
        how = (self.crop, self.manual_crop, self.auto_crop, self.bar_threshold)
        if self._cand is None and how == self._small_with and np.array_equal(small, self._small):
            return                    # only the mouse moved, or something between the pixels read here
        mx = np.maximum(np.maximum(small[..., 0], small[..., 1]), small[..., 2])     # (much faster than max(axis=2))

        # scene cut: compare 16x9 thumbnails
        th = small[:: max(1, h // 9), :: max(1, w // 16)][:9, :16].astype(np.float32) / 255
        if self._thumb is not None and self._thumb.shape == th.shape:
            if np.abs(th - self._thumb).mean() > 0.10:
                self.scene_cut_at = now
        self._thumb = th

        crop = self.manual_crop if self.manual_crop else (self._detect_bars(mx, now) if self.auto_crop else Crop())
        lin = SRGB_TO_LINEAR[small.transpose(2, 0, 1)]
        self._small, self._small_with = small, (crop, *how[1:])
        with self._lock:
            self._lin, self._shape, self.crop = lin, (h, w), crop
            self.frame_id += 1
        if self.on_frame:
            self.on_frame()

    def _detect_bars(self, mx: np.ndarray, now: float) -> Crop:
        h, w = mx.shape
        if mx.max() < 40:            # (near) black frame: fade / loading -> keep current crop
            return self.crop
        bright = mx > self.bar_threshold
        rows = np.count_nonzero(bright, axis=1) > 0.01 * w
        cols = np.count_nonzero(bright, axis=0) > 0.01 * h
        if not rows.any() or not cols.any():
            return self.crop
        top = int(np.argmax(rows))
        bottom = int(np.argmax(rows[::-1]))
        left = int(np.argmax(cols))
        right = int(np.argmax(cols[::-1]))
        v = min(top, bottom)          # symmetric: subtitles inside a bar don't break it
        hb = min(left, right)
        # ignore tiny bars (<1.5%) and absurd ones (>35%)
        v = v if 0.015 * h < v < 0.35 * h else 0
        hb = hb if 0.015 * w < hb < 0.35 * w else 0
        cand = Crop(v, v, hb, hb)

        cur = self.crop
        same = lambda a, b: abs(a.top - b.top) <= 2 and abs(a.left - b.left) <= 2  # noqa: E731
        if same(cand, cur):
            self._cand = None
            return cur
        if self._cand is None or not same(cand, self._cand):
            self._cand, self._cand_since = cand, now
            return cur
        growing = cand.top > cur.top + 2 or cand.left > cur.left + 2
        needed = 1.2 if growing else 0.15   # crop more: be sure. crop less: react fast
        return cand if now - self._cand_since >= needed else cur

    # -- sampling ------------------------------------------------------------
    @staticmethod
    def _boxes(leds, h: int, w: int, c: Crop, depth: float, spread: float) -> np.ndarray:
        """Pixel box (ya, yb, xa, xb) on an h x w frame that each LED reads."""
        y0, y1 = c.top, h - c.bottom
        x0, x1 = c.left, w - c.right
        ch, cw = max(1, y1 - y0), max(1, x1 - x0)
        counts: dict[str, int] = {}
        for led in leds:
            counts[led.side] = counts.get(led.side, 0) + 1
        boxes = np.zeros((len(leds), 4), np.int64)
        dpx_y = max(2, int(depth * ch))
        dpx_x = max(2, int(depth * cw))
        for i, led in enumerate(leds):
            side = led.side
            if side == "whole":                # a lamp somewhere in the room: the mood of the whole picture
                ya, yb, xa, xb = y0, y1, x0, x1
            elif side in ("left", "right"):
                half = max(1, int(ch * spread / 2 * (led.span or 1 / counts[side])))
                cy = y0 + int(led.sy * ch)
                ya, yb = max(y0, cy - half), min(y1, cy + half + 1)
                xa, xb = (x0, x0 + dpx_x) if side == "left" else (x1 - dpx_x, x1)
            elif side in ("top", "bottom"):
                half = max(1, int(cw * spread / 2 * (led.span or 1 / counts[side])))
                cx = x0 + int(led.sx * cw)
                xa, xb = max(x0, cx - half), min(x1, cx + half + 1)
                ya, yb = (y0, y0 + dpx_y) if side == "top" else (y1 - dpx_y, y1)
            else:  # 'area' (keyboards, light panels): a box around the anchor
                hx = max(2, int(cw * (led.span / 2 or 0.12)))
                hy = max(2, int(ch * (led.span / 2 or 0.2)))
                cx, cy = x0 + int(led.sx * cw), y0 + int(led.sy * ch)
                xa, xb = max(x0, cx - hx), min(x1, cx + hx)
                ya, yb = max(y0, cy - hy), min(y1, cy + hy)
            boxes[i] = (ya, max(ya + 1, yb), xa, max(xa + 1, xb))
        boxes[:, 0:2] = np.clip(boxes[:, 0:2], 0, h)
        boxes[:, 2:4] = np.clip(boxes[:, 2:4], 0, w)
        return boxes

    def _cached_boxes(self, leds, h: int, w: int, c: Crop, depth: float, spread: float) -> np.ndarray:
        """_boxes, worked out again only when something about it changed."""
        sig = (h, w, c.top, c.bottom, c.left, c.right, depth, spread)
        old = self._box_cache.get(id(leds))
        if old is None or old[0] is not leds or old[1] != sig:
            if len(self._box_cache) > 64:
                self._box_cache.clear()                    # lists of lights that no longer exist
            old = self._box_cache[id(leds)] = (leds, sig, self._boxes(leds, h, w, c, depth, spread))
        return old[2]

    def regions(self, leds, depth: float, spread: float):
        """Normalised (x0, y0, x1, y1) screen rectangles each LED reads, plus the picture area
        inside detected black bars. For the on-screen overlay and the preview."""
        with self._lock:
            (h, w), c = self._shape, self.crop
        if not h:
            return None, None
        b = self._cached_boxes(leds, h, w, c, depth, spread).astype(np.float32)
        rects = np.stack([b[:, 2] / w, b[:, 0] / h, b[:, 3] / w, b[:, 1] / h], axis=1)
        picture = (c.left / w, c.top / h, (w - c.right) / w, (h - c.bottom) / h)
        return rects, picture

    def sample(self, leds, depth: float = 0.12, spread: float = 1.0, vivid: float = 0.6) -> np.ndarray | None:
        """Linear RGB (N, 3) for the given LEDs, or None if no frame yet."""
        with self._lock:
            lin, (h, w), c, fid = self._lin, self._shape, self.crop, self.frame_id
        if lin is None:
            return None
        key = round(vivid, 3)
        made, acc = self._sat_cache.get(key, (None, None))
        if made != fid:
            # Hue weight: colorful (and not near-black) pixels count more, so hues stay vivid.
            r, g, bl = lin
            mxc = np.maximum(np.maximum(r, g), bl)
            sat = (mxc - np.minimum(np.minimum(r, g), bl)) / (mxc + 1e-4)
            wgt = 0.02 + mxc * (1.0 + vivid * 3.0 * sat)
            # Summed-area tables (built once per captured frame): any rectangle's sum in O(1).
            # one layer each: weighted rgb (3), weight, plain brightness
            if acc is None or acc.shape != (5, h + 1, w + 1):
                acc = np.zeros((5, h + 1, w + 1), np.float32)
            for i, layer in enumerate((r * wgt, g * wgt, bl * wgt, wgt, r * LUMA[0] + g * LUMA[1] + bl * LUMA[2])):
                np.cumsum(layer, axis=0, out=acc[i, 1:, 1:])
                np.cumsum(acc[i, 1:, 1:], axis=1, out=acc[i, 1:, 1:])
            if len(self._sat_cache) > 8:                  # values the slider passed on its way
                self._sat_cache = {}
            self._sat_cache[key] = (fid, acc)

        b = self._cached_boxes(leds, h, w, c, 0.12 if depth is None else depth, spread)
        ya, yb, xa, xb = b[:, 0], b[:, 1], b[:, 2], b[:, 3]
        s = (acc[:, yb, xb] - acc[:, ya, xb] - acc[:, yb, xa] + acc[:, ya, xa]).T
        area = np.maximum(((yb - ya) * (xb - xa)).astype(np.float32), 1)
        hue = s[:, 0:3] / np.maximum(s[:, 3:4], 1e-9)      # vivid color, too bright
        mean = s[:, 4] / area                                # true average, correct brightness
        # Keep the vivid hue but give it the area's real brightness.
        scale = mean / np.maximum(hue @ LUMA, 1e-6)
        out = hue * scale[:, None]
        peak = out.max(axis=1, keepdims=True)
        out = np.where(peak > 1, out / np.maximum(peak, 1e-6), out)   # no clipping: keep hue
        return out.astype(np.float32)
