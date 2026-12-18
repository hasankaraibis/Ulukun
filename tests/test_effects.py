"""Automated checks for every effect and every setting.

Run:  python tests/test_effects.py

Catches the class of bug where an effect keeps old state after a setting changes
(e.g. Rain kept extra drops after 'Drops' was lowered), settings that make the picture jump
(Speed), devices drifting out of step, plus crashes and bad output.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ulukun.audio import BANDS  # noqa: E402
from ulukun.devices.serial_strip import strip_leds  # noqa: E402
from ulukun.effects import EFFECTS, Geo  # noqa: E402

FPS = 30
LEDS = strip_leds(17, 30, 18)
GEO = Geo(xy=np.array([[l.x, l.y] for l in LEDS], np.float32),
          u=((np.arange(len(LEDS)) + 0.5) / len(LEDS)).astype(np.float32), leds=LEDS, key="test")
TESTABLE = list(EFFECTS)


def fake_screen():
    """A ScreenSampler fed a synthetic picture (letterboxed, colorful) instead of the real monitor."""
    from ulukun.screen import ScreenSampler
    sc = ScreenSampler()
    frame = np.zeros((1080, 1920, 3), np.uint8)
    frame[140:940, :, 0] = np.linspace(0, 255, 1920).astype(np.uint8)
    frame[140:940, :, 2] = 200
    frame[140:940, 900:1000] = 250
    sc._process(frame)
    sc._process(frame)
    return sc


SCREEN = fake_screen()


class FakeAudio:
    def __init__(self):
        self.bands = (0.3 + 0.6 * np.abs(np.sin(np.linspace(0, 6, BANDS)))).astype(np.float32)
        self.level, self.bass, self.mid, self.treble, self.beat = 0.6, 0.7, 0.5, 0.4, 0.0


class Ctx:
    def __init__(self, t):
        self.t, self.dt, self.screen, self.audio = t, 1 / FPS, SCREEN, FakeAudio()


def run(eff, frames: int, t0: float = 0.0):
    """Render `frames` frames; return (last output, mean brightness over the last half)."""
    lv = []
    out = None
    for i in range(frames):
        out = eff.render(Ctx(t0 + i / FPS), GEO)
        if i >= frames // 2:
            lv.append(float(np.asarray(out).mean()))
    return np.asarray(out), float(np.mean(lv))


def extremes(p):
    if p.kind in ("int", "float"):
        return [p.min, p.max]
    if p.kind == "bool":
        return [False, True]
    if p.kind == "choice":
        return list(p.choices)
    if p.kind == "color":
        return ["#000000", "#ffffff", "#ff7800"]
    return []


def cases():
    for E in TESTABLE:
        for p in E.params:
            yield E, p


# 1) every setting at every extreme: no crash, right shape, finite, not negative ---------------------
def test_extremes_render_cleanly():
    problems = []
    for E, p in cases():
        for val in extremes(p):
            e = E()
            e.v[p.key] = int(val) if p.kind == "int" else val
            try:
                out, _ = run(e, 45)
            except Exception as ex:                         # noqa: BLE001
                problems.append(f"{E.name}.{p.key}={val!r}: crashed: {ex}")
                continue
            if out.shape != (len(LEDS), 3):
                problems.append(f"{E.name}.{p.key}={val!r}: shape {out.shape}")
            elif not np.isfinite(out).all() or out.min() < -1e-6:
                problems.append(f"{E.name}.{p.key}={val!r}: invalid colors")
    assert not problems, "\n".join(problems)


# 2) high -> low must look like starting low (no left-over state); same for switches, lists, colors -------
def _first_then_final(p):
    """(value used first, value it is changed to) for every kind of setting."""
    if p.kind in ("int", "float"):
        return (int(p.max), int(p.min)) if p.kind == "int" else (p.max, p.min)
    other = [v for v in extremes(p) if v != p.default]
    return (other[0], p.default) if other else None


def test_no_leftover_state_after_lowering():
    problems = []
    settle = 25 * FPS          # long enough for every slow effect at its slowest setting to forget the past
    for E, p in cases():
        pair = _first_then_final(p)
        if pair is None or pair[0] == pair[1]:
            continue
        if p.key in PACE and not E.independent:
            continue   # a new speed continues the animation from where it is, by design (test 6 checks it)
        hi, lo = pair
        np.random.seed(7)
        a = E()
        a.v[p.key] = hi
        run(a, 3 * FPS)
        a.v[p.key] = lo
        _, after = run(a, settle, t0=3.0)
        np.random.seed(7)
        b = E()
        b.v[p.key] = lo
        run(b, 3 * FPS)
        _, fresh = run(b, settle, t0=3.0)
        if abs(after - fresh) > 0.03 + 0.25 * max(after, fresh):
            problems.append(f"{E.name}: '{p.label}' {hi!r} then {lo!r} gives brightness {after:.3f}, "
                            f"starting at {lo!r} gives {fresh:.3f}")
    assert not problems, "\n".join(problems)


# 3) the settings form sends exactly the min and max of every control ---------------------------------
def test_form_sends_exact_values():
    from PySide6.QtWidgets import QApplication, QDoubleSpinBox, QSpinBox
    from ulukun.ui.widgets import ParamForm
    _app = QApplication.instance() or QApplication(sys.argv)
    problems = []
    for E, p in cases():
        if p.kind not in ("int", "float"):
            continue
        got = []
        f = ParamForm()
        f.build([p], {p.key: p.default}, lambda k, v: got.append(v))
        spin = f.findChild(QSpinBox if p.kind == "int" else QDoubleSpinBox)
        prev = p.default
        for target in (p.max, p.min, p.max):
            if abs(target - prev) < 1e-9:
                continue                     # no change -> nothing to send
            spin.setValue(target)
            if not got or abs(got[-1] - target) > 1e-6:
                problems.append(f"{E.name}.{p.key}: set {target}, form sent {got[-1] if got else None}")
            prev = target
    assert not problems, "\n".join(problems)


# 4) picking an effect again starts it from the beginning (e.g. First Light) -------------------------------
def test_reapplying_an_effect_restarts_it(tmp_path=None):
    import tempfile

    from ulukun import config
    config.PATH = Path(tempfile.mkdtemp()) / "config.json"   # never touch the real settings
    from ulukun.engine import Engine
    eng = Engine()
    eng.cfg["assign"]["dev"] = {"effect": "First Light", "values": {}, "brightness": 1.0, "mode": None}
    eng.geo["dev"] = GEO
    e1 = eng.device_effect("dev")
    e1.render(Ctx(0.0), GEO)
    e1.render(Ctx(300.0), GEO)                                 # 5 minutes in
    eng.assign("dev", "First Light", {}, 1.0, None, fresh=True)    # user picks it again
    e2 = eng.device_effect("dev")
    out = e2.render(Ctx(301.0), GEO)
    assert e2 is not e1 and float(np.asarray(out).max()) < 0.2, "First Light didn't restart when picked again"


# 5) Home → Adjust panel: every control reaches every linked device; mode sliders are saved -------------
def _fake_engine():
    import tempfile

    from ulukun import config
    config.PATH = Path(tempfile.mkdtemp()) / "config.json"
    from ulukun.devices.base import Device, DeviceInfo, Led
    from ulukun.engine import Engine

    class FakeDev(Device):
        def __init__(self, key, kind, leds):
            super().__init__()
            self.leds = leds
            self.info = DeviceInfo(key=key, name=key, vendor="test", kind=kind)

        def _write(self, colors):
            pass

    eng = Engine()
    eng.devices = [FakeDev("strip", "LED Strip", LEDS),
                   FakeDev("kb1", "Keyboard", [Led(x=(i + .5) / 5, y=.5) for i in range(5)]),
                   FakeDev("kb2", "Keyboard", [Led(x=(i + .5) / 4, y=.5) for i in range(4)])]
    eng.geo = {d.info.key: eng._make_geo(d) for d in eng.devices}
    for d in eng.devices:
        eng.assignment(d.info.key)
    return eng


def _spins(form):
    from PySide6.QtWidgets import QAbstractSpinBox
    return form.findChildren(QAbstractSpinBox)


def test_home_adjust_panel_reaches_all_devices():
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication(sys.argv)
    from ulukun import modes
    from ulukun.ui import MainWindow
    from ulukun.ui.basic import QUICK
    eng = _fake_engine()
    w = MainWindow(eng)
    problems = []
    for name, _title, _d in QUICK:
        w.apply_effect(name, None)
        w.home.refresh()
        eff = eng.device_effect("strip")
        numeric = [p for p in eff.params if p.kind in ("int", "float") and p.key != "screen"]
        spins = _spins(w.home.form)
        if len(spins) != len(numeric) + 1:            # + brightness
            problems.append(f"{name}: {len(spins)} sliders shown for {len(numeric)} settings")
            continue
        spins[0].setValue(0.5)                         # brightness
        for p, sp in zip(numeric, spins[1:]):
            sp.setValue(p.max if abs(sp.value() - p.max) > 1e-9 else p.min)
        for k in eng.keys():
            if abs(eng.assignment(k)["brightness"] - 0.5) > 1e-6:
                problems.append(f"{name}: brightness didn't reach {k}")
            for p, sp in zip(numeric, spins[1:]):
                if abs(float(eng.device_effect(k).v[p.key]) - sp.value()) > 1e-6:
                    problems.append(f"{name}: '{p.label}' didn't reach {k}")
    for mid in modes.ORDER:
        w.apply_mode(mid)
        w.home.refresh()
        params = modes.ADJUST[mid]
        spins = _spins(w.home.form)
        numeric = [p for p in params if p.kind in ("int", "float")]
        for p, sp in zip(numeric, spins):
            target = p.min if abs(sp.value() - p.min) > 1e-9 else p.max
            sp.setValue(target)
            stored = modes.get_value(modes.get_mode(eng.cfg, mid), p.key)
            if abs(float(stored) - target) > 1e-6:
                problems.append(f"{mid}: '{p.label}' not saved in the mode ({stored} != {target})")
            if p.key.startswith("strip.values."):
                live = eng.device_effect("strip").v[p.key.split(".")[-1]]
                if abs(float(live) - target) > 1e-6:
                    problems.append(f"{mid}: '{p.label}' not applied to the strip")
        modes.reset_mode(eng, mid)
    w.timer.stop()
    assert not problems, "\n".join(problems)


# 6) Speed-type settings change the pace, never the picture (it used to jump after Ulukun ran a while) ----
PACE = {"speed", "minutes", "reverse"}


def test_pace_changes_dont_jump():
    problems = []
    for E, p in cases():
        if p.key not in PACE or E.independent:
            continue
        targets = [not p.default] if p.kind == "bool" else [p.min, p.max]
        for target in targets:
            for T in (3600.37, 9999.91):                      # an hour or more after Ulukun started
                ref, chg, steady = E(), E(), E()
                steady.v[p.key] = target                      # how it moves when set like this all along
                for t in np.arange(T - 300, T, 1.0):          # 5 minutes in (matters for First Light)
                    for e in (ref, chg, steady):
                        e.render(Ctx(t), GEO)
                outs = {id(e): [] for e in (ref, chg, steady)}
                for i in range(4):
                    if i == 2:
                        chg.v[p.key] = target                 # the user moves the slider
                    for e in (ref, chg, steady):
                        outs[id(e)].append(np.asarray(e.render(Ctx(T + i / FPS), GEO), np.float32))
                step = lambda e: float(np.abs(outs[id(e)][2] - outs[id(e)][1]).max())  # noqa: E731
                normal = max(step(ref), step(steady))
                if step(chg) > normal + 0.1:
                    problems.append(f"{E.name}: changing '{p.label}' to {target!r} jumps by {step(chg):.2f} "
                                    f"(normal movement {normal:.2f})")
                    break
    assert not problems, "\n".join(problems)


# 7) devices showing the same effect stay in step, also one that joins later (Linked) -------------------
def _geo(key, n=len(LEDS)):
    leds = LEDS if n == len(LEDS) else strip_leds(n // 3, n // 3, n - 2 * (n // 3))
    return Geo(xy=np.array([[l.x, l.y] for l in leds], np.float32),
               u=((np.arange(len(leds)) + 0.5) / len(leds)).astype(np.float32), leds=leds, key=key)


def test_linked_devices_stay_in_step():
    problems = []
    ga, gb = _geo("A"), _geo("B")
    for E in TESTABLE:
        if E.independent or E.name == "First Light":    # stars/raindrops differ per device; First Light starts when picked
            continue
        a, b = E(), E()
        for t in np.arange(100, 130, 0.5):          # device B is switched on 30 s later
            a.render(Ctx(t), ga)
        out_a = out_b = None
        for i in range(10 * FPS):
            t = 130 + i / FPS
            if i == 3 * FPS and "speed" in a.v:     # Linked: both get the new speed at the same moment
                a.v["speed"] = b.v["speed"] = 2.3
            out_a, out_b = a.render(Ctx(t), ga), b.render(Ctx(t), gb)
            if E.name == "Thunderstorm" and i > FPS and float(np.asarray(out_a).max()) > 0.3:
                break                                # compare during a flash that began when both were on
        diff = float(np.abs(np.asarray(out_a) - np.asarray(out_b)).max())
        if diff > 1e-3:
            problems.append(f"{E.name}: two linked devices differ by {diff:.3f}")
    assert not problems, "\n".join(problems)


# 8) a device whose number of LEDs changes (rescan, new layout) keeps working ---------------------------
def test_led_count_change():
    problems = []
    for E in TESTABLE:
        e = E()
        try:
            for i in range(FPS):
                e.render(Ctx(i / FPS), GEO)
            g2 = _geo("test", 40)                    # same device, now 40 LEDs
            for i in range(FPS):
                out = np.asarray(e.render(Ctx(1 + i / FPS), g2))
            if out.shape != (40, 3):
                problems.append(f"{E.name}: shape {out.shape} after the LED count changed")
        except Exception as ex:                      # noqa: BLE001
            problems.append(f"{E.name}: crashed after the LED count changed: {ex}")
    assert not problems, "\n".join(problems)


# 9) the one screen capture follows one device, and its settings apply to all devices ------------------
def test_screen_capture_settings_are_shared():
    from ulukun.engine import SCREEN_SYNC
    eng = _fake_engine()
    eng.screen = SCREEN
    eng._sync_sources = lambda active: None          # never start the real screen capture in a test
    problems = []
    try:
        for k in eng.keys():                          # e.g. an old setup where the devices disagree
            eng.assign(k, SCREEN_SYNC, {})
            eng.device_effect(k).v["bar_threshold"] = 30 if k == "strip" else 18
        seen = set()
        for i in range(10):
            eng.render_once(i / FPS, 1 / FPS)
            seen.add(SCREEN.bar_threshold)
        if seen != {30}:
            problems.append(f"capture threshold switched between {sorted(seen)} (should follow the strip: 30)")
        eng.set_device_param("kb1", "bar_threshold", 25)  # changed on one keyboard ...
        for k in eng.keys():                              # ... applies to every device
            if eng.assignment(k)["values"].get("bar_threshold") != 25 or eng.device_effect(k).v["bar_threshold"] != 25:
                problems.append(f"'Black bar threshold' changed on kb1 didn't reach {k}")
        eng.render_once(1.0, 1 / FPS)
        if SCREEN.bar_threshold != 25:
            problems.append(f"capture uses threshold {SCREEN.bar_threshold}, expected 25")
    finally:
        SCREEN.bar_threshold, SCREEN.auto_crop = 18, True
    assert not problems, "\n".join(problems)


# 11) every mode lights every device completely ------------------------------------------------------------
def test_every_mode_lights_every_device():
    from ulukun import modes
    eng = _fake_engine()
    from ulukun.screen import ScreenSampler
    eng.screen, eng.audio = ScreenSampler(), FakeAudio()
    eng.screen._process(np.full((1080, 1920, 3), 180, np.uint8))     # a bright picture without black bars
    eng._sync_sources = lambda active: None
    sent = {}
    for d in eng.devices:
        d.write = lambda c, k=d.info.key: sent.__setitem__(k, np.asarray(c))
    problems = []
    for mid in modes.ORDER:
        modes.apply_mode(eng, mid, fresh=True)
        for i in range(FPS):
            eng.render_once(i / FPS, 1 / FPS)
        for k, c in sent.items():
            lit = (c.max(axis=1) > 0).mean()
            if lit < (1.0 if mid in ("day", "rest", "focus") else 0.5):
                problems.append(f"{mid}: only {lit:.0%} of {k} is lit")
    assert not problems, "\n".join(problems)


# 10) an error in the render loop doesn't freeze the lights -----------------------------------------------
def test_render_loop_survives_errors():
    import time
    eng = _fake_engine()
    calls = []

    def flaky(active):
        calls.append(1)
        if len(calls) <= 5:
            raise RuntimeError("test error (expected)")
    eng._sync_sources = flaky
    eng.start()
    end = time.monotonic() + 15                  # a busy computer draws few pictures a second
    while len(calls) <= 12 and time.monotonic() < end:
        time.sleep(0.02)
    alive, n, shown = eng._thread.is_alive(), len(calls), set(eng.last_colors)
    eng.stop()
    assert alive and n > 10, f"the render loop stopped after an error ({n} frames)"
    assert shown == {"strip", "kb1", "kb2"}, "no colors after the error went away"


# 11) Ulukun must not tire the PC -------------------------------------------------------------------------
def _pictures(eng, seconds=0.6):
    import time
    n, old = [0], eng.render_once

    def count(*a):
        n[0] += 1
        old(*a)
    eng.render_once = count
    time.sleep(seconds)
    eng.render_once = old
    return n[0] / seconds


def test_steady_lights_let_the_pc_rest():
    import time
    from ulukun import engine as engine_mod
    eng = _fake_engine()
    eng._sync_sources = lambda active: None
    for k in eng.geo:
        eng.assign(k, "Solid Color", {"color1": "#ff0000"})
    eng.start()
    try:
        time.sleep(engine_mod.REST_AFTER + 0.4)
        n = _pictures(eng)
        assert 4 <= n <= 14, f"{n:.0f} pictures a second for a light that doesn't change"
        eng.assign("strip", "Solid Color", {"color1": "#00ff00"})
        time.sleep(0.09)
        assert eng._sent["strip"][0].tolist()[0] == 0, "a new color takes too long after a rest"
        time.sleep(engine_mod.REST_AFTER + 0.3)
        for k in eng.geo:
            eng.assign(k, "Rainbow River", {})
        time.sleep(0.3)
        assert _pictures(eng) > 15, "a moving effect is slowed down"
    finally:
        eng.stop()


def test_a_new_picture_ends_the_rest():
    import time
    from ulukun import engine as engine_mod
    eng = _fake_engine()
    eng._sync_sources = lambda active: None
    for k in eng.geo:
        eng.assign(k, "Screen Sync", {"smoothing_ms": 0})
    eng.screen._process(np.full((1080, 1920, 3), 200, np.uint8))
    eng.start()
    try:
        time.sleep(engine_mod.REST_AFTER + 0.4)
        before, frame = eng._sent["strip"].copy(), eng.screen.frame_id
        eng.screen._process(np.full((1080, 1920, 3), 200, np.uint8))
        assert eng.screen.frame_id == frame, "the same picture is worked out again"
        eng._wake.clear()
        eng.screen._process(np.full((1080, 1920, 3), 90, np.uint8))
        assert eng._wake.is_set()
        time.sleep(0.09)
        assert not np.array_equal(before, eng._sent["strip"]), "the lights are late when the picture changes"
    finally:
        eng.stop()


def test_pixels_are_read_like_the_screen_shows_them():
    import ctypes
    from types import SimpleNamespace

    from ulukun.screen import PixelPicker
    rng = np.random.default_rng(1)
    shown = np.kron(rng.integers(0, 255, (6, 8, 3), np.uint8), np.ones((180, 240, 1), np.uint8))    # 1080 x 1920, RGB
    for angle, turns in ((0, 0), (90, 1), (180, 2), (270, 3)):
        kept = np.rot90(shown, turns)                                     # how the graphics card keeps a turned screen
        rows, cols = kept.shape[:2]
        raw = np.zeros((rows, cols + 32, 4), np.uint8)                    # with some unused bytes after every row
        raw[:, :cols, :3] = kept[..., ::-1]
        rect = SimpleNamespace(Pitch=(cols + 32) * 4, pBits=raw.ctypes.data_as(ctypes.POINTER(ctypes.c_byte)))
        small = PixelPicker().process(rect, 1920, 1080, None, angle)
        h, w = small.shape[:2]
        assert h == 120 and abs(w - 214) <= 1, small.shape
        for y in range(6):
            for x in range(8):
                got = small[int((y + 0.5) * h / 6), int((x + 0.5) * w / 8)]
                assert np.array_equal(got, shown[y * 180 + 90, x * 240 + 120]), (angle, y, x)


def test_capture_never_runs_twice():
    """Auto Cinema turning capture off and on quickly once started a second screen reader before the first one had
    let go: they shared dxcam's single reader and the app crashed. Now one waits for the other."""
    import random
    import threading
    import time
    from ulukun.worker import OneAtATime
    busy, worst, started = [0], [0], [0]
    lock = threading.Lock()

    def body(halt):
        with lock:
            busy[0] += 1
            started[0] += 1
            worst[0] = max(worst[0], busy[0])
        time.sleep(random.uniform(0, 0.02))           # opening the screen takes a moment
        while not halt.is_set():
            halt.wait(0.005)
        time.sleep(random.uniform(0, 0.02))           # ... and so does closing it
        with lock:
            busy[0] -= 1

    w = OneAtATime("test", body)
    for _ in range(300):
        w.acquire()
        time.sleep(random.uniform(0, 0.004))
        w.release()
        time.sleep(random.uniform(0, 0.002))
    w.acquire()
    deadline = time.time() + 5
    while busy[0] != 1 and time.time() < deadline:
        time.sleep(0.01)
    assert worst[0] == 1, f"{worst[0]} capture threads ran at the same time"
    assert w.running and busy[0] == 1, "capture should be on after the last acquire"
    waiting = sum(t.name == "test" for t in threading.enumerate())
    assert waiting <= 2, f"{waiting} threads piled up"
    w.release()
    w.join(5)
    assert not w.running and busy[0] == 0

    # a capture that fails stops by itself, and the next acquire tries again
    tries = []
    w2 = OneAtATime("test2", lambda halt: tries.append(1))
    w2.acquire()
    w2.join(5)
    assert not w2.running
    w2.release()
    w2.acquire()
    w2.join(5)
    assert len(tries) == 2, tries


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("PASS", name)
            except AssertionError as ex:
                failed += 1
                print("FAIL", name, "\n  " + str(ex).replace("\n", "\n  "))
    sys.exit(1 if failed else 0)
