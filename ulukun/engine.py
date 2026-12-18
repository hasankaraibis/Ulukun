"""The render loop: each device's own effect -> per-device tuning -> device.

Every device has an *assignment* (cfg["assign"][key]): which effect it shows, that effect's settings,
its brightness and which Quick Mode it came from. Devices are independent, so the strip can run Cinema
while the keyboards run Rest. "Linked" in the UI simply applies the same choice to all of them.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from dataclasses import dataclass

import numpy as np

from . import config as cfgmod
from .audio import AudioAnalyzer
from .devices import Device, PlacedDevice, discover, open_light
from .devices.family import family
from .devices.place import AROUND, CORNERS, DIRECTIONS, MAX_PER_SIDE, PLACES, RUNS, clean_layout
from .devices.serial_strip import SerialStrip
from .effects import BY_NAME, SCREENS, SHARED_CAPTURE, Effect, Geo, Param
from .screen import ScreenSampler
from .watchdog import dog

SCREEN_SYNC = "Screen Sync"
DEFAULT_TUNING = {"gamma": 1.0, "r": 1.0, "g": 1.0, "b": 1.0, "brightness": 1.0, "warmth": 0.0}
# LED strips render "white" cold/bluish; start them slightly warm.
KIND_TUNING = {"LED Strip": {"warmth": 0.5}}

TUNING_PARAMS = [
    Param("brightness", "Device brightness", "float", 1.0, 0.0, 1.0, 0.01,
          help="Brightness of this device only, on top of everything else. Use it to balance "
               "a very bright strip against dimmer keyboards."),
    Param("warmth", "Warmth (white balance)", "float", 0.0, -1.0, 1.0, 0.05,
          help="Makes white look warmer (positive, more yellow like a bulb) or colder (negative, more blue).\n"
               "LED strips usually show white as bluish/lavender; +0.3 to +0.5 makes it look neutral. "
               "Adjust while 'Show white on this device' is on, until white on the wall looks white."),
    Param("r", "Red level", "float", 1.0, 0.0, 1.0, 0.01,
          help="Fine-tune how strong red is on this device (1 = full). Lower it if everything looks too red/pink."),
    Param("g", "Green level", "float", 1.0, 0.0, 1.0, 0.01,
          help="Fine-tune how strong green is on this device (1 = full). Lower it if whites look greenish."),
    Param("b", "Blue level", "float", 1.0, 0.0, 1.0, 0.01,
          help="Fine-tune how strong blue is on this device (1 = full). Lower it if whites look blue/purple."),
    Param("gamma", "Gamma (contrast)", "float", 1.0, 0.5, 2.5, 0.05,
          help="How dark tones are shown. LEDs make dark colors look too bright and washed out; a gamma above 1 "
               "(1.2-1.8) keeps dark colors richer. 1 = no change."),
]

_COUNT = ("How many LEDs are on this side of your monitor, seen from the front. Count an LED on a corner for only one "
          "side. 0 = no LEDs there.")
LAYOUT_PARAMS = [
    Param("left", "LEDs on the left", "int", 17, 0, MAX_PER_SIDE, 1, help=_COUNT),
    Param("top", "LEDs on the top", "int", 30, 0, MAX_PER_SIDE, 1, help=_COUNT),
    Param("right", "LEDs on the right", "int", 18, 0, MAX_PER_SIDE, 1, help=_COUNT),
    Param("bottom", "LEDs on the bottom", "int", 0, 0, MAX_PER_SIDE, 1, help=_COUNT),
    Param("start", "First LED is at", "choice", CORNERS[0], choices=CORNERS,
          help="The corner where the strip begins, seen from the front: usually where its cable is. "
               "The first LED is white in the test picture."),
    Param("direction", "Strip runs", "choice", DIRECTIONS[0], choices=DIRECTIONS,
          help="Which way the strip goes from the first LED, seen from the front. Clockwise = up the left side, "
               "along the top, down the right side."),
]
PLACE_PARAMS = [
    Param("place", "Where is it?", "choice", PLACES[-1], choices=PLACES,
          help="Where this light stands when you look at your monitor from the front. With Screen Sync (Cinema and Gaming) "
               "it copies that part of the picture: a lamp on the left follows the left edge. 'Behind the screen' and "
               "'Somewhere in the room' follow the mood of the whole picture."),
    Param("runs", "It goes from", "choice", RUNS[0], choices=RUNS,
          help="Lights with several colors in a row have a beginning and an end. Tell Ulukun where the first color is and "
               "which way it goes, so the colors match the picture. If they are upside down, pick the opposite."),
]
REST_AFTER = 0.5         # seconds without any change until the render loop slows down
REST_STEP = 0.1          # ... to one picture per this many seconds
SIDE_COLORS = {"left": (1, 0, 0), "top": (0, 1, 0), "right": (0, 0, 1), "bottom": (1, 0.75, 0)}


@dataclass
class Ctx:
    t: float
    dt: float
    screen: ScreenSampler
    audio: AudioAnalyzer
    capture_owner: str | None = None    # the device whose settings drive the shared screen capture


class Engine:
    STATE_KEYS = ("power", "brightness", "assign", "linked", "effect_values", "screen")

    def __init__(self) -> None:
        self.cfg = cfgmod.load()
        if not self.cfg.get("screen") or self.cfg["screen"] not in [s[2] for s in SCREENS]:
            self.cfg["screen"] = SCREENS[0][2]
        self.screen = ScreenSampler()
        self.audio = AudioAnalyzer()
        self.devices: list[Device] = []
        self.problems: list[str] = []
        self.geo: dict[str, Geo] = {}
        self.dev_effects: dict[str, Effect] = {}     # device key -> its live effect instance
        self.last_colors: dict[str, np.ndarray] = {}
        self.render_fps = 0.0
        self._running = False
        self._thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._acquired: set[str] = set()
        self.test_white: set[str] = set()            # devices showing plain white for white-balance tuning
        self.test_layout: set[str] = set()           # strips showing one color per side for the LED layout
        self.auto_off_reasons: set[str] = set()      # "lock" / "sleep" / "monitor": lights off by automation
        self._blink: dict[str, float] = {}           # devices that flash so the user can find them -> until when
        self._wake = threading.Event()               # something changed: stop resting
        self._sent: dict[str, np.ndarray] = {}       # what each device was told to show last
        self._still_since: float | None = None       # since when nothing has changed; None = something is moving
        self.screen.on_frame = self._wake.set

    # ------------------------------------------------------------ devices --
    def scan(self) -> None:
        with self._lock:
            # added lights look after their connection themselves; they only get a push if something is wrong
            added = {d.info.key: d for d in self.devices if self.is_added(d.info.key)}
            for d in self.devices:
                if d.info.key not in added:
                    d.stop(blackout=False)
                elif d.last_error:
                    d.hurry()
            self.devices, self.problems = discover(self.cfg, added)
            for d in self.devices:
                if d.info.key in added:
                    continue
                try:
                    d.start()
                except Exception as e:
                    d.last_error = f"Could not open: {e}"
            log = logging.getLogger("ulukun.engine")
            for d in self.devices:
                log.info("device: %s (%s)%s", d.info.name, d.info.kind if d.info.kind == "Lamp" else d.info.location,
                         f" {d.last_error}" if d.last_error else "")
            for prob in self.problems:
                log.warning(prob)
            self.geo = {d.info.key: self._make_geo(d) for d in self.devices}
            for d in self.devices:
                self.assignment(d.info.key)
            self.save()

    @staticmethod
    def _make_geo(d: Device) -> Geo:
        n = len(d.leds)
        xy = np.array([[led.x, led.y] for led in d.leds], np.float32)
        u = np.array([(i + 0.5) / n if led.u is None else led.u for i, led in enumerate(d.leds)], np.float32)
        return Geo(xy=xy, u=u, leds=d.leds, key=d.info.key)

    def device(self, key: str) -> Device | None:
        return next((d for d in self.devices if d.info.key == key), None)

    def keys(self) -> list[str]:
        return [d.info.key for d in self.devices]

    def device_enabled(self, key: str) -> bool:
        return self.cfg["device_enabled"].get(key, True)

    def tuning(self, key: str) -> dict:
        d = self.device(key)
        kind = d.info.kind if d else ""
        return {**DEFAULT_TUNING, **KIND_TUNING.get(kind, {}), **self.cfg["device_tuning"].get(key, {})}

    def set_tuning(self, key: str, name: str, value) -> None:
        self.cfg["device_tuning"].setdefault(key, {})[name] = value

    # ------------------------------------------------- lights the user added --
    def add_light(self, entry: dict) -> Device:
        """Remember a light and start using it. An entry with the same id is replaced (connected again)."""
        with self._lock:
            self.cfg["lights"] = [e for e in self.cfg["lights"] if e["id"] != entry["id"]] + [entry]
            old = self.device(entry["id"])
            if old:
                old.stop(blackout=False)
            d = open_light(entry, self.cfg)
            self.devices = [x for x in self.devices if x is not old] + [d]
            d.start()
            self.geo[d.info.key] = self._make_geo(d)
            self.assignment(d.info.key)
        self.save()
        return d

    def remove_light(self, key: str) -> None:
        """Forget an added light: it goes back to how it was, and its settings here are dropped."""
        with self._lock:
            d = self.device(key)
            self.cfg["lights"] = [e for e in self.cfg["lights"] if e["id"] != key]
            used, hubs = {e.get("hub") for e in self.cfg["lights"]}, self.cfg["hubs"]
            self.cfg["hubs"] = {k: v for k, v in self.cfg["hubs"].items() if k in used}
            self.devices = [x for x in self.devices if x is not d]
            self.dev_effects.pop(key, None)
            for part in ("assign", "device_enabled", "device_tuning", "places"):
                self.cfg[part].pop(key, None)
        gone = {k: v for k, v in hubs.items() if k not in self.cfg["hubs"]}

        def let_go() -> None:
            if d:
                d.stop(lamps="restore")
            for hub in gone.values():
                forget = getattr(family(hub["type"]), "forget", None)
                if forget:
                    forget(hub)
        threading.Thread(target=let_go, daemon=True).start()
        self.save()

    def is_added(self, key: str) -> bool:
        return any(e["id"] == key for e in self.cfg["lights"])

    def set_place(self, key: str, **changes) -> dict:
        """Change where a light stands (PLACE_PARAMS, and the LED counts of a strip round the screen)."""
        d = self.device(key)
        with self._lock:
            if "place" in changes and changes["place"] != d.placement["place"] and "runs" not in changes:
                d.place({k: v for k, v in {**d.placement, **changes}.items() if k != "runs"})    # how it usually lies there
            else:
                d.place({**d.placement, **changes})
            self.geo[key] = self._make_geo(d)
            self.cfg["places"][key] = {**d.placement, "counted": self.cfg["places"].get(key, {}).get("counted", False)}
        self.save()
        return d.placement

    def presses(self) -> list[str]:
        """What the buttons on Hue switches ask for, as actions like those of the keyboard shortcuts (hotkeys.ACTIONS)."""
        out = []
        for hub in self.cfg["hubs"].values():
            if hub["type"] == "hue" and hub.get("buttons"):
                box = family("hue").PRESSES
                while not box.empty():
                    hub_id, button, what = box.get()
                    action = self.cfg["hubs"].get(hub_id, {}).get("buttons", {}).get(button)
                    if action and (what == "initial_press" or (what == "repeat" and action in ("brighter", "dimmer"))):
                        out.append(action)
        return out

    def blink(self, key: str, seconds: float = 4.0) -> None:
        """Flash one light, so the user can see which one it is."""
        self._blink[key] = time.monotonic() + seconds
        self._wake.set()

    # ---------------------------------------------------------- LED layout --
    def layout(self, key: str) -> dict | None:
        """LED counts per side, for a strip that goes round the screen. None for every other light."""
        d = self.device(key)
        if isinstance(d, SerialStrip):
            return d.layout
        if isinstance(d, PlacedDevice) and d.placement["place"] == AROUND:
            return clean_layout(d.placement)
        return None

    def strips_without_layout(self) -> list[str]:
        """Strips round the screen whose LED counts were never set: they run on a guess."""
        return [d.info.key for d in self.devices
                if (isinstance(d, SerialStrip) and d.serial_no not in self.cfg["strip_layouts"])
                or (isinstance(d, PlacedDevice) and d.placement["place"] == AROUND
                    and not self.cfg["places"].get(d.info.key, {}).get("counted"))]

    def set_strip_layout(self, key: str, **changes) -> dict:
        """Change (or just confirm) where the LEDs of a strip are. Returns the layout now in use."""
        d = self.device(key)
        if isinstance(d, PlacedDevice):
            self.set_place(key, **clean_layout({**d.placement, **changes}))
            self.cfg["places"][key]["counted"] = True
            self.save()
            return self.layout(key)
        with self._lock:
            d.set_layout(clean_layout({**d.layout, **changes}))
            self.geo[key] = self._make_geo(d)
            self.cfg["strip_layouts"][d.serial_no] = dict(d.layout)
        self.save()
        return d.layout

    # -------------------------------------------------------- assignments --
    def assignment(self, key: str) -> dict:
        a = self.cfg["assign"].get(key)
        if a is None:
            a = {"effect": SCREEN_SYNC, "values": {}, "brightness": 1.0, "mode": None}
            other = next(iter(self.cfg["assign"].values()), None)
            if other and self.cfg.get("linked", True):
                a = copy.deepcopy(other)
                from .modes import DEFAULT_MODES, get_mode, part_for
                d = self.device(key)
                if a.get("mode") in DEFAULT_MODES and d:          # in a mode, every kind of light has its own part
                    m = get_mode(self.cfg, a["mode"])
                    a["effect"], a["values"], level = part_for(m, d.info.kind)
                    a["brightness"] = float(m["brightness"]) * level
            self.cfg["assign"][key] = a
        return a

    def effect_name_for(self, key: str) -> str:
        return self.assignment(key)["effect"]

    def mode_for(self, key: str) -> str | None:
        return self.assignment(key).get("mode")

    def device_effect(self, key: str) -> Effect:
        a = self.assignment(key)
        inst = self.dev_effects.get(key)
        if inst is None or inst.name != a["effect"]:
            cls = BY_NAME.get(a["effect"]) or BY_NAME["Solid Color"]
            inst = cls(a.get("values"))
            if "screen" in inst.v:
                inst.v["screen"] = self.cfg["screen"]
                inst.v.update(self._shared_capture())
            self.dev_effects[key] = inst
        return inst

    def _shared_capture(self) -> dict:
        """The black-bar settings last chosen by the user. Like the screen choice they belong to the one
        screen capture, not to a device or mode, so picking a mode doesn't reset them."""
        chosen = self.cfg["effect_values"].get(SCREEN_SYNC, {})
        return {p.key: chosen.get(p.key, p.default) for p in BY_NAME[SCREEN_SYNC].params if p.key in SHARED_CAPTURE}

    def assign(self, key: str, effect: str, values: dict | None = None, brightness: float = 1.0,
               mode: str | None = None, fresh: bool = False) -> None:
        """Make device `key` show `effect` with these settings (missing settings = effect defaults).

        fresh=True starts the effect over (the user picked it again); otherwise a running effect of the
        same kind just takes the new settings and keeps going (slider moves)."""
        with self._lock:
            vals = {k: v for k, v in (values or {}).items() if k != "screen"}
            if effect == SCREEN_SYNC:
                vals.update(self._shared_capture())
            self.cfg["assign"][key] = {"effect": effect, "values": vals, "brightness": float(brightness),
                                       "mode": mode}
            inst = self.dev_effects.get(key)
            if inst is not None and inst.name == effect and not fresh:   # same effect: update in place
                for p in inst.params:
                    if p.key != "screen":
                        inst.v[p.key] = vals.get(p.key, p.default)
            else:
                self.dev_effects.pop(key, None)
        self._wake.set()

    def set_device_param(self, key: str, pname: str, value) -> None:
        with self._lock:
            if pname == "screen":                            # one capture for everyone
                self.cfg["screen"] = value
                for inst in self.dev_effects.values():
                    if "screen" in inst.v:
                        inst.v["screen"] = value
                return
            a = self.assignment(key)
            keys = [key]
            if pname in SHARED_CAPTURE and a["effect"] == SCREEN_SYNC:    # one capture: same value everywhere
                keys = [k for k in self.cfg["assign"] if self.cfg["assign"][k].get("effect") == SCREEN_SYNC]
            for k in keys:
                self.assignment(k)["values"][pname] = value
                inst = self.dev_effects.get(k)
                if inst is not None and pname in inst.v:
                    inst.v[pname] = value
            self.device_effect(key).v[pname] = value
            self.cfg["effect_values"].setdefault(a["effect"], {})[pname] = value   # remembered for next time
        self._wake.set()

    def set_device_brightness(self, key: str, b: float) -> None:
        a = self.assignment(key)
        a["brightness"] = float(b)
        self._wake.set()
        if a.get("mode") is None:
            self.cfg["effect_brightness"][a["effect"]] = float(b)      # remembered for next time

    def _sync_sources(self, active: set[str]) -> None:
        """Start/stop screen & audio capture depending on which effects are visible."""
        want = set()
        for n in active:
            cls = BY_NAME.get(n)
            if cls and cls.uses_screen:
                want.add("screen")
            if cls and cls.uses_audio:
                want.add("audio")
        for src in want - self._acquired:
            (self.screen if src == "screen" else self.audio).acquire()
        for src in self._acquired - want:
            (self.screen if src == "screen" else self.audio).release()
        self._acquired = want

    # -------------------------------------------------------------- state --
    def snapshot_state(self) -> dict:
        with self._lock:
            return copy.deepcopy({k: self.cfg.get(k) for k in self.STATE_KEYS})

    def restore_state(self, snap: dict) -> None:
        with self._lock:
            for k, v in snap.items():
                self.cfg[k] = copy.deepcopy(v)
            self.dev_effects.clear()          # rebuilt from the restored assignments
        self.save()

    def blackout_now(self) -> None:
        """Send black to every device right away (before the PC sleeps)."""
        slow = [d for d in self.devices if d.OPENS_SLOWLY]
        for d in slow:                                     # these have their own thread; give it a moment
            d.write(np.zeros((len(d.leds), 3), np.uint8))
        for d in self.devices:
            try:
                if d not in slow:
                    d._write(np.zeros((len(d.leds), 3), np.uint8))
            except Exception:
                pass
        if slow:
            time.sleep(0.5)

    # --------------------------------------------------------------- loop --
    def start(self) -> None:
        self._running = True
        dog.resume("light loop")
        self._thread = threading.Thread(target=self._loop, name="engine", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        dog.pause("light loop")
        if self._thread:
            self._thread.join(2)
        self._sync_sources(set())
        # side by side: a lamp that doesn't answer must not hold up the others. Lamps the user has switched off here are
        # left alone: they may be in use by another app by now
        on = {d.info.key for d in self.devices if self.cfg["power"] and self.device_enabled(d.info.key)}
        ends = [threading.Thread(target=d.stop, daemon=True,
                                 kwargs={"lamps": self.cfg["lamps_on_quit"] if d.info.key in on else "keep"}) for d in self.devices]
        for t in ends:
            t.start()
        until = time.monotonic() + 4
        for t in ends:
            t.join(max(0.0, until - time.monotonic()))
        self.save()

    def save(self) -> None:
        self._wake.set()
        try:
            cfgmod.save(self.cfg)
        except OSError:
            pass

    def _loop(self) -> None:
        t0 = last = time.perf_counter()
        frames, t_count, woken = 0, t0, False
        while self._running:
            dog.beat("light loop")
            self._wake.clear()
            self.screen.fps = min(60, self.cfg["fps"])
            now = time.perf_counter()
            dt, last = min(1.0 / self.cfg["fps"] if woken else 0.1, now - last), now     # (fades start gently after a rest)
            try:
                self.render_once(now - t0, dt)
            except Exception as e:                # keep the lights running; log each new problem once
                if str(e) != getattr(self, "_loop_error", None):
                    logging.getLogger("ulukun.engine").exception("Render loop error")
                self._loop_error = str(e)
            frames += 1
            if now - t_count >= 1.0:
                self.render_fps, frames, t_count = frames / (now - t_count), 0, now
            spare = 1.0 / self.cfg["fps"] - (time.perf_counter() - now)
            if spare > 0:
                time.sleep(spare)
            still = self._still_since
            # a steady light needs no 60 pictures a second. The few that remain keep the lights from timing out
            woken = still is not None and now - still >= REST_AFTER and self._wake.wait(REST_STEP)

    def render_once(self, t: float, dt: float) -> None:
        """Compute one frame for every device and send it."""
        ctx = Ctx(t=t, dt=dt, screen=self.screen, audio=self.audio)
        with self._lock:
            power = self.cfg["power"] and not self.auto_off_reasons
            shown = [d for d in self.devices if power and self.device_enabled(d.info.key)]
            self._sync_sources({self.effect_name_for(d.info.key) for d in shown})
            # the LED strip (else the first device) that shows screen sync decides the capture settings
            owners = [d.info.key for d in sorted(shown, key=lambda d: d.info.kind != "LED Strip")
                      if self.effect_name_for(d.info.key) == SCREEN_SYNC]
            ctx.capture_owner = owners[0] if owners else None
            moving = not all(self.device_effect(d.info.key).still for d in shown)
            for d in self.devices:
                key = d.info.key
                if self.geo[key].leds is not d.leds:           # the light turned out to have more or fewer LEDs
                    self.geo[key] = self._make_geo(d)
                if key in self._blink:
                    left = self._blink[key] - time.monotonic()
                    if left <= 0:
                        self._blink.pop(key, None)
                    out = np.full((len(d.leds), 3), 1.0 if int(left * 2) % 2 else 0.0, np.float32)
                elif key in self.test_white:
                    out = np.ones((len(d.leds), 3), np.float32)
                elif key in self.test_layout:
                    out = np.array([SIDE_COLORS.get(led.side, (1, 1, 1)) for led in d.leds], np.float32)
                    out[0] = 1
                elif d not in shown:
                    out = np.zeros((len(d.leds), 3), np.float32)
                else:
                    try:
                        out = self.device_effect(key).render(ctx, self.geo[key])
                    except Exception as e:
                        msg = f"Effect error: {e}"
                        if d.last_error != msg:          # log each new problem once, not every frame
                            logging.getLogger("ulukun.engine").exception("%s on %s", msg, key)
                        d.last_error = msg
                        out = np.zeros((len(d.leds), 3), np.float32)
                self.last_colors[key] = out
                done = self._finish(key, out, key in self.test_white or key in self.test_layout or key in self._blink)
                if not np.array_equal(done, self._sent.get(key)):
                    moving, self._sent[key] = True, done
                d.write(done)
            if moving:
                self._still_since = None
            elif self._still_since is None:
                self._still_since = time.perf_counter()

    def _finish(self, key: str, rgb: np.ndarray, white_test: bool = False) -> np.ndarray:
        tn = self.tuning(key)
        c = np.clip(np.asarray(rgb, np.float32), 0, 1)
        if tn["gamma"] != 1.0:
            c = c ** tn["gamma"]
        w = tn["warmth"]
        warm = (np.array([1.0, 1 - 0.12 * w, 1 - 0.45 * w], np.float32) if w >= 0
                else np.array([1 + 0.45 * w, 1 + 0.12 * w, 1.0], np.float32))
        mine = 1.0 if white_test else self.assignment(key).get("brightness", 1.0)
        c = c * np.array([tn["r"], tn["g"], tn["b"]], np.float32) * warm * (
            (1.0 if key in self._blink else self.cfg["brightness"]) * tn["brightness"] * mine)
        return np.clip(c * 255 + 0.5, 0, 255).astype(np.uint8)
