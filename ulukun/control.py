"""Lets the `ulukun` command and AI apps (through ulukun/mcp.py) do what the buttons in the window do.

Runs in the window's own thread and goes through the same functions as the buttons, so the window always shows what
was changed. It listens on a named pipe that only this Windows user can open, and does nothing until the user
switches it on (cfg["ai_control"], Settings -> Claude and other AI apps). The answers describe lights and settings;
the picture on the screen is never part of them.
"""
from __future__ import annotations

import inspect
import json
import logging
import subprocess
import time
from datetime import datetime

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QColor
from PySide6.QtNetwork import QLocalServer

from . import __version__, autostart, claude, hotkeys, modes
from .devices.serial_strip import SerialStrip
from .effects import BY_NAME, EFFECTS, Param, help_for
from .engine import LAYOUT_PARAMS, TUNING_PARAMS
from .link import PIPE
from .ui.theme import ACCENTS

log = logging.getLogger("ulukun.control")

MAX_REQUEST = 64 * 1024
WAIT_DAYS = 7
TEST_MINUTES = 10              # a test picture nobody ended goes away by itself
OFF = ("The user hasn't allowed this yet. In Ulukun they can open Advanced > Settings > 'Claude and other AI apps' and "
       "switch on 'Let AI apps control Ulukun'.")


class ControlError(Exception):
    """A request that can't be done. The text says what to do instead."""


# ---- reading values ------------------------------------------------------------------------------------
def number(v, lo: float, hi: float, what: str) -> float:
    try:
        x = None if isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        x = None
    if x is None or not lo <= x <= hi:                     # also refuses "nan"
        raise ControlError(f"{what} must be a number from {lo:g} to {hi:g}, not {v!r}.")
    return x


def percent(v, what: str, lo: int = 0) -> float:
    return round(number(v, lo, 100, what + " (percent)")) / 100


def yes_no(v, what: str) -> bool:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if s in ("on", "yes", "true", "1"):
        return True
    if s in ("off", "no", "false", "0"):
        return False
    raise ControlError(f"{what} must be true or false, not {v!r}.")


def one_of(v, options: list[str], what: str) -> str:
    """The option the user means; upper/lower case doesn't matter."""
    s = str(v).strip().casefold()
    for o in options:
        if o.casefold() == s:
            return o
    raise ControlError(f"{what} must be one of: {', '.join(options)}. Not {v!r}.")


def color(v, what: str) -> str:
    c = QColor(str(v).strip())                              # "#ff8800" or a name such as "orange"
    if not c.isValid() or c.alpha() < 255:
        raise ControlError(f"{what} must be a color like #ff8800 or a simple name like orange, not {v!r}.")
    return c.name()


def clock(v, what: str) -> str:
    try:
        return datetime.strptime(str(v).strip(), "%H:%M").strftime("%H:%M")
    except ValueError:
        raise ControlError(f"{what} must be a time like 23:00, not {v!r}.") from None


def param_value(p: Param, v):
    if p.kind == "bool":
        return yes_no(v, p.key)
    if p.kind == "choice":
        return one_of(v, p.choices, p.key)
    if p.kind == "color":
        return color(v, p.key)
    x = number(v, p.min, p.max, p.key)
    return int(round(x)) if p.kind == "int" else x


def table(v, what: str) -> dict:
    if v is None:
        return {}
    if not isinstance(v, dict):
        raise ControlError(f"{what} must be pairs of names and values.")
    return v


def describe_param(p: Param, now) -> dict:
    out = {"meaning": help_for(p) or p.label}
    if p.kind in ("int", "float"):
        out["range"] = f"{p.min:g} to {p.max:g}"
    elif p.kind == "choice":
        out["choices"] = p.choices
    else:
        out["kind"] = {"bool": "true or false", "color": "color, e.g. #ff8800"}[p.kind]
    return {**out, "now": tidy(now)}


def tidy(v):
    return round(v, 3) if isinstance(v, float) else v


def pct(v: float) -> int:
    return int(round(v * 100))


def effect_named(name) -> str:
    return one_of(name, [e.name for e in EFFECTS], "effect")


def mode_named(name) -> str:
    s = str(name).strip()
    return one_of(s[:-5] if s.casefold().endswith(" mode") else s, modes.ORDER, "mode")


# ---- app settings (Settings and Automation pages) --------------------------------------------------------
SETTINGS: dict[str, str] = {
    "linked": "true: all lights change together. false: each light can have its own look.",
    "auto_cinema": "Switch to Cinema while a video is fullscreen, then back.",
    "video_apps": "Programs that count as video players for auto_cinema, e.g. [\"vlc.exe\"].",
    "off_on_lock": "Lights off while the PC is locked.",
    "off_on_sleep": "Lights off while the PC sleeps.",
    "off_on_monitor": "Lights off while Windows has switched the monitor off.",
    "evening_schedule": "Use a calmer mode every evening.",
    "evening_start": "When the evening mode starts, e.g. 23:00.",
    "evening_end": "When it ends, e.g. 07:00.",
    "evening_mode": "Which mode it uses: " + ", ".join(modes.ORDER) + ".",
    "start_with_windows": "Start Ulukun when the user logs in.",
    "start_minimized": "When started with Windows, don't open the window.",
    "close_button": "What closing the window does: tray, minimize or quit.",
    "update_rate": "Light updates per second: 30, 45 or 60.",
    "shortcuts_enabled": "Keyboard shortcuts on or off.",
    "view": "Which view the window shows: basic or advanced.",
    "accent": "Color of the window's buttons: " + ", ".join(ACCENTS) + ".",
}
AUTOMATION = {"auto_cinema": "auto_cinema", "video_apps": "video_apps", "off_on_lock": "off_on_lock",
              "off_on_sleep": "off_on_sleep", "off_on_monitor": "off_on_monitor", "evening_schedule": "schedule",
              "evening_start": "schedule_start", "evening_end": "schedule_end", "evening_mode": "schedule_mode"}
PLAIN = {"start_minimized": "start_minimized", "close_button": "close_behavior", "update_rate": "fps",
         "shortcuts_enabled": "hotkeys_enabled"}

TUNING = {"brightness": "brightness", "warmth": "warmth", "red": "r", "green": "g", "blue": "b", "gamma": "gamma"}
IN_PERCENT = ("brightness", "red", "green", "blue")


class Control(QObject):
    def __init__(self, app, name: str = PIPE) -> None:
        super().__init__(app)
        self.app, self.engine = app, app.engine
        self.asking = False                       # the "allow?" question is on the screen
        self._tests: set[str] = set()             # devices showing a test picture that was started from here
        self._test_timer = QTimer(self)
        self._test_timer.setSingleShot(True)
        self._test_timer.timeout.connect(self.end_tests)
        self._claude_timer = QTimer(self)
        self._claude_timer.timeout.connect(self.keep_claude)
        self._checked: dict[str, float] = {}      # Claude's settings files: the version that was looked at last
        if self.engine.cfg["claude_waiting"]:
            self._claude_timer.start(2000)
        self.commands = {f.__name__: f for f in (
            self.get_lights, self.list_options, self.set_lights, self.save_mode, self.change_settings,
            self.set_shortcut, self.tune_device, self.set_up_strip, self.rescan_devices)}
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)      # nobody else who uses this PC
        self.server.newConnection.connect(self._connected)
        if not self.server.listen(name):
            log.warning("can't listen for commands: %s", self.server.errorString())

    # ------------------------------------------------------------------------------------- the pipe --
    def _connected(self) -> None:
        while self.server.hasPendingConnections():
            s = self.server.nextPendingConnection()
            s.readyRead.connect(lambda s=s: self._read(s))
            s.disconnected.connect(s.deleteLater)
            self._read(s)

    def _read(self, s) -> None:
        while s.canReadLine():
            s.write(json.dumps(self.handle(bytes(s.readLine().data()))).encode() + b"\n")
            s.flush()
        if s.bytesAvailable() > MAX_REQUEST:
            s.abort()

    def handle(self, line: bytes) -> dict:
        try:
            req = json.loads(line)
            cmd, args = str(req["cmd"]), req.get("args") or {}
            if not isinstance(args, dict):
                raise TypeError
        except (ValueError, KeyError, TypeError, AttributeError):
            return {"ok": False, "error": "Not a valid request."}
        try:
            return {"ok": True, "result": self.run(cmd, args)}
        except ControlError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:                                                    # noqa: BLE001
            log.exception("%s failed", cmd)
            return {"ok": False, "error": f"Ulukun had a problem: {e}"}

    def run(self, cmd: str, args: dict):
        allowed = bool(self.engine.cfg.get("ai_control"))
        if cmd == "hello":                        # this and "ask" also work while control is off
            return {"version": __version__, "allowed": allowed, "asking": self.asking}
        if cmd == "ask":
            if not allowed and not self.asking:
                self.asking = True
                QTimer.singleShot(0, self._ask)            # answer first, then show the question
            return {"allowed": allowed}
        if cmd == "seen":                         # an AI app has opened the MCP server
            self.claude_seen(str(args.get("client", "")))
            return {}
        if cmd == "watch_claude":
            self.watch_claude()
            return {}
        fn = self.commands.get(cmd)
        if fn is None:
            raise ControlError(f"Unknown command {cmd!r}.")
        if not allowed:
            raise ControlError(OFF)
        sig = inspect.signature(fn)
        try:
            sig.bind(**args)
        except TypeError as e:
            raise ControlError(f"{cmd}: {e}. It takes: {', '.join(sig.parameters) or 'nothing'}.") from None
        if cmd not in ("get_lights", "list_options"):
            log.info("%s %s", cmd, json.dumps(args, ensure_ascii=False)[:300])
        return fn(**args)

    def _ask(self) -> None:
        def answered(yes: bool) -> None:
            self.asking = False
            if yes:
                self.app.set_ai_control(True)
        self.app.ask_ai_control(answered)

    # -------------------------------------------------------------------------------------- Claude --
    # The Claude app reads its settings file only when it starts and writes it from memory while it runs, so an entry
    # added meanwhile gets lost. Until each part of Claude has opened Ulukun once, the entry is put back.
    def watch_claude(self) -> None:
        """Claude was just connected."""
        self.engine.cfg["claude_waiting"] = {n: time.time() + WAIT_DAYS * 86400 for n in claude.connected()}
        self.engine.save()
        self._checked.clear()
        self._claude_timer.start(2000)
        self.app.settings.refresh_values()

    def stop_watching_claude(self, name: str | None = None) -> None:
        """This part of Claude (None = all) needs no more watching."""
        waiting = self.engine.cfg["claude_waiting"]
        for n in [name] if name else list(waiting):
            waiting.pop(n, None)
        if not waiting:
            self._claude_timer.stop()
        self.engine.save()

    def claude_seen(self, client: str) -> None:
        name = claude.which(client)
        log.info("opened by the AI app %s", client[:60])
        if name in self.engine.cfg["claude_waiting"]:
            self.stop_watching_claude(name)
            self.app.settings.refresh_values()

    def keep_claude(self) -> None:
        files = claude.places()
        for name, until in list(self.engine.cfg["claude_waiting"].items()):
            if time.time() > until:
                self.stop_watching_claude(name)
                continue
            try:
                changed = files[name].stat().st_mtime if name in files else None
                if changed is None or changed == self._checked.get(name):
                    continue
                if claude.put_back(name):
                    log.info("%s had dropped Ulukun from its settings: added again", name)
                self._checked[name] = changed
            except (OSError, claude.ClaudeError):
                pass                                        # just being written: look again in a moment

    # ------------------------------------------------------------------------------------- devices --
    def find(self, wanted) -> list[str]:
        """Device keys for names like "strip", "keyboards", "G213" or the id from get_lights. None = all."""
        if wanted is None or wanted == []:
            return self.engine.keys()
        keys: list[str] = []
        for w in wanted if isinstance(wanted, list) else [wanted]:
            s = str(w).strip().casefold()
            hits = [d.info.key for d in self.engine.devices
                    if s in ("all", d.info.key.casefold()) or (s and s in d.info.name.casefold())
                    or (s in ("keyboard", "keyboards") and d.info.kind == "Keyboard")
                    or (s in ("strip", "strips", "led strip") and d.info.kind == "LED Strip")]
            if not hits:
                have = ", ".join(d.info.name for d in self.engine.devices) or "none"
                raise ControlError(f"No light is called {w!r}. Connected lights: {have}.")
            keys += [k for k in hits if k not in keys]
        return keys

    def _need_lights(self) -> None:
        if not self.engine.devices:
            raise ControlError("No lights are connected. " + (" ".join(self.engine.problems) or
                               "Ask the user to plug them in, then use rescan_devices."))

    # ------------------------------------------------------------------------------------- reading --
    def get_lights(self) -> dict:
        e = self.engine
        devices, shared = [], {}
        for d in e.devices:
            k, name = d.info.key, e.effect_name_for(d.info.key)
            mid = e.mode_for(k)
            vals = {x: tidy(v) for x, v in e.device_effect(k).v.items() if x != "screen"}
            row = {"name": d.info.name, "id": k, "kind": d.info.kind, "leds": len(d.leds),
                   "shows": f"{mid} mode" if mid in modes.DEFAULT_MODES else "effect", "effect": name,
                   "own_brightness": pct(e.assignment(k).get("brightness", 1.0))}
            if shared.setdefault(name, vals) != vals:
                row["settings"] = vals                          # differs from the first light with this effect
            if not e.device_enabled(k):
                row["switched_off"] = True
            if d.last_error:
                row["problem"] = d.last_error
            if k in e.test_layout or k in e.test_white:
                row["test_picture"] = "sides" if k in e.test_layout else "white"
            devices.append(row)
        notes = list(e.problems)
        if e.auto_off_reasons:
            notes.append("Dark right now because of: " + ", ".join(sorted(e.auto_off_reasons)) + ".")
        if e.strips_without_layout():
            notes.append("The LED strip isn't set up yet, so colors may not line up with the screen: set_up_strip.")
        if not e.devices and not notes:
            notes.append("No lights are connected.")
        return {"power": e.cfg["power"], "brightness": pct(e.cfg["brightness"]), "linked": e.cfg.get("linked", True),
                "devices": devices, "effect_settings": {k: v for k, v in shared.items() if v},
                **({"notes": notes} if notes else {})}

    def list_options(self, about="overview") -> dict:
        s = str(about).strip()
        low = s.casefold()
        cfg = self.engine.cfg
        if low in ("", "overview"):
            return {"modes": {m: modes.DEFAULT_MODES[m]["desc"] for m in modes.ORDER},
                    "effects": {e.name: e.description for e in EFFECTS},
                    "more": "Ask about one mode or effect by name to see its settings, or about 'settings' or "
                            "'shortcuts'."}
        if low == "settings":
            now = self._settings_now()
            return {k: {"now": now[k], "meaning": t} for k, t in SETTINGS.items()}
        if low == "shortcuts":
            have = hotkeys.bindings(cfg)
            return {"enabled": cfg["hotkeys_enabled"],
                    "shortcuts": {hotkeys.ACTIONS[a]: hotkeys.text(k) for a, k in have.items()},
                    "keys_taken_by_another_app": [hotkeys.ACTIONS[a] for a in self.app.hotkeys_failed],
                    "can_also_have_one": [t for a, t in hotkeys.ACTIONS.items() if a not in have]}
        names = {**{m: m for m in modes.ORDER}, **{f"{m} mode": m for m in modes.ORDER}}
        if low in names:
            mid = names[low]
            m = modes.get_mode(cfg, mid)
            rows = {"own_brightness": {"meaning": "How bright this mode is, in percent. Saved in the mode.",
                                       "range": "5 to 100", "now": pct(m["brightness"])},
                    "keyboard_brightness": {"meaning": "The keyboards compared with the strip, in percent.",
                                            "range": "0 to 100", "now": pct(m["keyboards"].get("level", 1.0))}}
            for p in modes.ADJUST[mid]:
                if ".values." in p.key:
                    rows[p.key.split(".")[-1]] = describe_param(p, modes.get_value(m, p.key, p.default))
            return {"mode": mid, "about": m["desc"], "settings": rows}
        name = next((n for n in BY_NAME if n.casefold() == low), None)
        if name is None:
            raise ControlError(f"Nothing is called {about!r}. Modes: {', '.join(modes.ORDER)}. "
                               f"Effects: {', '.join(BY_NAME)}. Also: overview, settings, shortcuts.")
        last = {**cfg["effect_values"].get(name, {}), "screen": cfg["screen"]}
        rows = {"own_brightness": {"meaning": "How bright this effect is, in percent.", "range": "5 to 100",
                                   "now": pct(cfg["effect_brightness"].get(name, 1.0))}}
        rows |= {p.key: describe_param(p, last.get(p.key, p.default)) for p in BY_NAME[name].params}
        return {"effect": name, "about": BY_NAME[name].description, "settings": rows}

    # -------------------------------------------------------------------------------------- lights --
    def set_lights(self, power=None, brightness=None, mode=None, effect=None, settings=None, devices=None) -> dict:
        e, app = self.engine, self.app
        # everything is checked before anything changes, so a mistake never leaves the lights half changed
        settings = table(settings, "settings")
        if all(x is None for x in (power, brightness, mode, effect)) and not settings:
            raise ControlError("Nothing to change: give power, brightness, mode, effect or settings.")
        if mode is not None and effect is not None:
            raise ControlError("Give a mode or an effect, not both.")
        power = None if power is None else yes_no(power, "power")
        brightness = None if brightness is None else percent(brightness, "brightness", 5)
        mid = None if mode is None else mode_named(mode)
        eff = None if effect is None else effect_named(effect)
        looks = bool(mid or eff or settings)
        if devices and not looks:
            raise ControlError("power and brightness are for all lights together. For one light use tune_device.")
        if devices and (power is not None or brightness is not None):
            raise ControlError("power and brightness are for all lights together, so they can't go with devices.")
        if looks:
            self._need_lights()
        keys = self.find(devices)
        plan = self._plan(settings, keys, mid, eff)

        if mid or eff:
            self.end_tests()
            some = keys if len(keys) < len(e.devices) else None
            if mid:
                app.apply_mode(mid, some)
            else:
                app.apply_effect(eff, some)
        for change in plan:
            change()
        if brightness is not None:
            app.set_brightness(brightness)
        if power is not None:
            self.end_tests()
            app.set_power(power)
        e.save()
        self.refresh()
        return self.get_lights()

    def _plan(self, settings: dict, keys: list[str], mid: str | None, eff: str | None) -> list:
        """Check the settings against what the lights are going to show; returns the changes to make."""
        e, app = self.engine, self.app
        mode_of, effect_of = {}, {}
        for k in keys:
            now = e.mode_for(k) if e.mode_for(k) in modes.DEFAULT_MODES else None
            mode_of[k] = mid or (None if eff else now)
            effect_of[k] = eff or (modes.part_for(modes.get_mode(e.cfg, mid), e.device(k).info.kind)[0] if mid
                                   else e.effect_name_for(k))
        in_modes = [m for m in modes.ORDER if m in mode_of.values()]
        shown = list(dict.fromkeys(effect_of.values()))
        plan = []
        for name, v in settings.items():
            if name == "own_brightness":
                b = percent(v, name, 5)
                plan += [lambda m=m, b=b: modes.adjust(e, m, "brightness", b) for m in in_modes]
                loose = [k for k in keys if not mode_of[k]]
                if loose:
                    plan.append(lambda ks=loose, b=b: self._effect_brightness(ks, b))
                continue
            if name == "keyboard_brightness":
                if not in_modes:
                    raise ControlError("keyboard_brightness belongs to a mode, and no mode is on. Use own_brightness "
                                       "with devices: [\"keyboards\"] instead.")
                b = percent(v, name)
                plan += [lambda m=m, b=b: modes.adjust(e, m, "keyboards.level", b) for m in in_modes]
                continue
            hits = [(n, p) for n in shown for p in BY_NAME[n].params if p.key == name]
            if not hits:
                have = {p.key for n in shown for p in BY_NAME[n].params} | {"own_brightness"}
                raise ControlError(f"{' and '.join(shown)} has no setting {name!r}. It has: {', '.join(sorted(have))}.")
            for n, p in hits:
                ks = [k for k in keys if effect_of[k] == n]
                plan.append(lambda ks=ks, n=n, key=name, val=param_value(p, v): app.set_param(ks, n, key, val))
        return plan

    def _effect_brightness(self, keys: list[str], b: float) -> None:
        self.app._unlink_if_partial(keys)
        for k in keys:
            self.engine.set_device_brightness(k, b)

    def save_mode(self, mode, action="save_current") -> dict:
        mid = mode_named(mode)
        if one_of(action, ["save_current", "reset"], "action") == "reset":
            modes.reset_mode(self.engine, mid)
        else:
            self._need_lights()
            self.app.save_into_mode(mid)
        self.refresh()
        return self.list_options(mid)

    # ------------------------------------------------------------------------------------ settings --
    def _settings_now(self) -> dict:
        cfg = self.engine.cfg
        out = {"linked": cfg.get("linked", True), "start_with_windows": autostart.is_enabled(), "view": cfg["ui_view"],
               "accent": next((n for n, c in ACCENTS.items() if c == cfg["accent"]), cfg["accent"]),
               **{k: cfg[c] for k, c in PLAIN.items()}, **{k: cfg["automation"][a] for k, a in AUTOMATION.items()}}
        return {k: out[k] for k in SETTINGS}

    @staticmethod
    def _setting(k: str, v):
        """A checked value for the setting k."""
        if k in ("evening_start", "evening_end"):
            return clock(v, k)
        if k == "evening_mode":
            return mode_named(v)
        if k == "video_apps":
            items = v.split(",") if isinstance(v, str) else v
            if not isinstance(items, list):
                raise ControlError("video_apps must be a list of program names.")
            return [str(x).strip().lower() for x in items if str(x).strip()]
        if k == "close_button":
            return one_of(v, ["tray", "minimize", "quit"], k)
        if k == "view":
            return one_of(v, ["basic", "advanced"], k)
        if k == "accent":
            return ACCENTS[one_of(v, list(ACCENTS), k)]
        if k == "update_rate":
            return int(one_of(v, ["30", "45", "60"], k))
        return yes_no(v, k)

    def change_settings(self, settings) -> dict:
        settings = table(settings, "settings")
        if not settings:
            raise ControlError("Nothing to change. See list_options about 'settings'.")
        unknown = [k for k in settings if k not in SETTINGS]
        if unknown:
            raise ControlError(f"There is no setting {unknown[0]!r}. There are: {', '.join(SETTINGS)}.")
        new = {k: self._setting(k, v) for k, v in settings.items()}
        app, cfg = self.app, self.engine.cfg
        if "start_with_windows" in new and new["start_with_windows"] != autostart.is_enabled():
            try:
                autostart.set_enabled(new["start_with_windows"])      # first: the only one that can fail
            except (OSError, subprocess.SubprocessError) as ex:
                raise ControlError(f"Couldn't change the startup setting: {ex}") from None
        for k, v in new.items():
            if k in AUTOMATION:
                cfg["automation"][AUTOMATION[k]] = v
            elif k in PLAIN:
                cfg[PLAIN[k]] = v
        if "accent" in new:
            cfg["accent"] = new["accent"]
            app.set_accent(new["accent"])
        self.engine.save()
        if "linked" in new and new["linked"] != cfg.get("linked", True):
            app.set_linked(new["linked"])
        if "view" in new:
            app.set_view(new["view"].capitalize())
        if "shortcuts_enabled" in new:
            app.update_hotkeys()
        if any(k.startswith("evening") for k in new):
            app.automation.schedule_changed()
        self.refresh()
        now = self._settings_now()
        return {k: now[k] for k in new}

    def set_shortcut(self, action, keys=None) -> dict:
        s = str(action).strip().casefold()
        s = {"on": "toggle", "off": "toggle", "on/off": "toggle", "power": "toggle"}.get(s, s)
        act = next((a for a, t in hotkeys.ACTIONS.items()
                    if s in (a.casefold(), t.casefold(), a.split(":")[-1].casefold())), None)
        if act is None:
            raise ControlError(f"Nothing called {action!r} can have a shortcut. See list_options about 'shortcuts'.")
        if not str(keys or "").strip():
            self.app.set_shortcut(act, None)
            return {"shortcut": hotkeys.ACTIONS[act], "keys": None}
        combo = hotkeys.parse(str(keys))
        if combo is None:
            raise ControlError(f"Can't read the keys {keys!r}. Write them like Ctrl+Alt+R.")
        why = hotkeys.problem(*combo)
        if why:
            raise ControlError(why)
        owner = hotkeys.action_for(self.engine.cfg, combo)
        ours = owner and self.app.shortcut_text(owner)                # registered by Ulukun itself
        if not ours and not self.app.shortcut_is_free(combo):
            raise ControlError(f"{hotkeys.text(combo)} is already used by another app. Pick other keys.")
        out = {"shortcut": hotkeys.ACTIONS[act], "keys": hotkeys.text(combo)}
        if owner and owner != act:
            out["taken_from"] = hotkeys.ACTIONS[owner]
        ch = hotkeys.typed_character(combo)
        if ch:
            out["warning"] = f"On this keyboard AltGr with the same key types {ch}, which stops working."
        self.app.set_shortcut(act, combo)
        return out

    # ------------------------------------------------------------------------------------- devices --
    def tune_device(self, device, enabled=None, brightness=None, warmth=None, red=None, green=None, blue=None,
                    gamma=None, show_white=None, reset=False) -> dict:
        self._need_lights()
        e, keys = self.engine, self.find(device)
        params = {p.key: p for p in TUNING_PARAMS}
        given = {"brightness": brightness, "warmth": warmth, "red": red, "green": green, "blue": blue, "gamma": gamma}
        tune = {TUNING[k]: percent(v, k) if k in IN_PERCENT else param_value(params[TUNING[k]], v)
                for k, v in given.items() if v is not None}
        enabled = None if enabled is None else yes_no(enabled, "enabled")
        show_white = None if show_white is None else yes_no(show_white, "show_white")
        reset = yes_no(reset, "reset")
        for k in keys:
            if reset:
                e.cfg["device_tuning"].pop(k, None)
            for t, v in tune.items():
                e.set_tuning(k, t, v)
            if enabled is not None:
                e.cfg["device_enabled"][k] = enabled
            if show_white is not None:
                self._test(k, "white" if show_white else None)
        e.save()
        self.refresh()
        return {e.device(k).info.name: {
            "enabled": e.device_enabled(k), "shows_test_white": k in e.test_white,
            **{n: pct(e.tuning(k)[t]) if n in IN_PERCENT else tidy(e.tuning(k)[t]) for n, t in TUNING.items()}}
            for k in keys}

    def set_up_strip(self, device="strip", left=None, top=None, right=None, bottom=None, start=None, direction=None,
                     done=False) -> dict:
        self._need_lights()
        strips = [k for k in self.find(device) if isinstance(self.engine.device(k), SerialStrip)]
        if not strips:
            raise ControlError("That light has a fixed layout. Only LED strips need this.")
        if len(strips) > 1:
            raise ControlError("Set up one strip at a time: give its id as device. " + ", ".join(strips))
        key = strips[0]
        params = {p.key: p for p in LAYOUT_PARAMS}
        given = {"left": left, "top": top, "right": right, "bottom": bottom, "start": start, "direction": direction}
        changes = {k: param_value(params[k], v) for k, v in given.items() if v is not None}
        done = yes_no(done, "done")
        if changes or done:
            self.engine.set_strip_layout(key, **changes)
        self._test(key, None if done else "sides")
        self.refresh()
        out = {"layout": dict(self.engine.device(key).layout)}
        if done:
            return {**out, "finished": "Saved. The strip shows its normal look again."}
        return {**out,
                "strip_now_shows": "left side red, top green, right blue, bottom yellow, and the very first LED white "
                                   "(sides as seen from the front)",
                "ask_the_user": "Is each color exactly on its own side? If not: which color runs past its corner or "
                                "stops short of it, and by how many LEDs? Are LEDs at the end of the strip dark?",
                "next": "Call again with corrected numbers, or with done=true. The test picture ends by itself after "
                        f"{TEST_MINUTES} minutes."}

    def rescan_devices(self) -> dict:
        self.app.rescan(forget=True)
        return self.get_lights()

    # -------------------------------------------------------------------------------- test pictures --
    def _test(self, key: str, kind: str | None) -> None:
        e = self.engine
        e.test_white.discard(key)
        e.test_layout.discard(key)
        self._tests.discard(key)
        if kind:
            (e.test_white if kind == "white" else e.test_layout).add(key)
            self._tests.add(key)
            self._test_timer.start(TEST_MINUTES * 60_000)

    def end_tests(self) -> None:
        if self._tests:
            for k in list(self._tests):
                self._test(k, None)
            self.refresh()

    def refresh(self) -> None:
        """Show every change in the window, whichever page is open."""
        self.app.refresh_all()
        self.app.devices.refresh()
        self.app.auto_page.refresh()
        self.app.settings.refresh_values()
