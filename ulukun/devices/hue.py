"""Philips Hue lamps behind a Hue Bridge (the square one or the Pro), through the bridge's own web service in the home
network ("CLIP API v2"). Lamps without a bridge: see bluetooth.py.

  * finding:  mDNS _hue._tcp
  * a key:    the user presses the button on the bridge, then POST /api {"devicetype": ..., "generateclientkey": true}
  * slowly:   PUT /clip/v2/resource/light/<id>, about 10 changes a second for all lamps together. Used for steady light, so
              the Hue app and Hue switches keep working.
  * live:     an "entertainment area" with the lamps in it is started, then colors go through an encrypted UDP connection
              (port 2100, dtls.py) up to 50 times a second:
              "HueStream" 02 00 <counter> 00 00 <01 = xy + brightness> 00 <area id, 36 letters>, then per channel
              <channel number> <x> <y> <brightness> as 16-bit numbers. A lamp with several colors has several channels.
Ulukun goes live only while colors move, and back to steady light some seconds after they stop.

The bridge's certificate is made by itself, so it is remembered when the user connects the bridge and checked ever after.
"""
from __future__ import annotations

import hashlib
import json
import logging
import queue
import ssl
import struct
import threading
import time
from collections import deque

import numpy as np

from .. import secret
from ..colors import split_level, to_xy
from . import net, place
from .dtls import Dtls
from .family import Found, NetDevice

TYPE, TITLE, SERVICE, HUB = "hue", "Philips Hue Bridge", "_hue._tcp.local", True
AREA = "Ulukun"
PORT, LIVE_PORT = 443, 2100
MAX_LIVE, MAX_CHANNELS = 10, 20          # lamps and channels in one entertainment area
LIVE_FPS = 50.0
MOVING = 5                     # this many changes of a lamp within a second count as movement
QUIET_AFTER = 30.0             # seconds without any change after which live mode ends (longer than most still pictures)
AT_ONCE, A_SECOND = 8, 0.8     # this many slow changes may go out together, then about 10 a second
DIMMING = 2.2                  # Hue's brightness is felt brightness: 50 % gives about a fifth of the light
SPOTS = {place.LEFT: (-0.9, 0.9, 0.0), place.RIGHT: (0.9, 0.9, 0.0), place.ABOVE: (0.0, 0.9, 0.9),
         place.BELOW: (0.0, 0.9, -0.9), place.BEHIND: (0.0, 1.0, 0.0)}
log = logging.getLogger("ulukun.hue")

PRESSES: queue.SimpleQueue = queue.SimpleQueue()      # (hub id, button id, "initial_press" | "repeat" | ...) from Hue switches


# ---- finding and connecting a bridge ---------------------------------------------------------------------
def _hub(ip: str, number: str, model: str = "") -> dict:
    return {"type": TYPE, "id": f"hue:{number.lower()}", "name": TITLE, "address": ip, "model": model}


def announced(s: net.Service) -> Found | None:
    number = s.txt.get("bridgeid", "")
    if not number:
        return None
    hub = _hub(s.ip, number, s.txt.get("modelid", ""))
    return Found(TYPE, hub["id"], TITLE, f"network {s.ip}", hub, step="bridge")


def find_at(ip: str) -> Found:
    """The bridge at an address the user typed in."""
    info = _web({"address": ip}, pin=False).json("GET", "/api/0/config")
    if not info.get("bridgeid"):
        raise OSError(f"The device at {ip} is not a Hue Bridge.")
    hub = _hub(ip, info["bridgeid"], info.get("modelid", ""))
    return Found(TYPE, hub["id"], TITLE, f"network {ip}", hub, step="bridge")


def _web(hub: dict, pin: bool = True, timeout: float = 4.0) -> net.Http:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE                          # checked below: no authority signs these

    def check(cert: bytes) -> None:
        mark = hashlib.sha256(cert).hexdigest()
        if pin and hub.setdefault("cert", mark) != mark:
            raise OSError("This is not the Hue Bridge you connected (its certificate changed). If it was reset or updated, "
                          "connect it again.")
    headers = {"hue-application-key": secret.show(hub["key"])} if hub.get("key") else {}
    return net.Http(hub["address"], hub.get("port", PORT), headers, timeout, context, check)


def pair(hub: dict) -> bool:
    """Ask the bridge for a key. It gives one only within 30 seconds after its button was pressed."""
    if hub.get("model") == "BSB001":
        raise OSError("This is the first, round Hue Bridge. Philips ended its support in 2020, and it can't be used here.")
    hub.pop("cert", None)                                        # a new start: remember this bridge's certificate
    web = _web(hub)
    answer = web.json("POST", "/api", {"devicetype": "ulukun#pc", "generateclientkey": True})[0]
    if "success" not in answer:
        web.close()
        if answer.get("error", {}).get("type") == 101:           # "link button not pressed"
            return False
        raise OSError(f"The bridge said: {answer.get('error', {}).get('description', 'no')}.")
    hub["key"] = secret.hide(answer["success"]["username"])
    hub["client_key"] = secret.hide(answer["success"]["clientkey"])
    web.headers["hue-application-key"] = answer["success"]["username"]
    _status, headers, _body = web.raw("GET", "/auth/v1")
    hub["app"] = headers.get("hue-application-id", "")
    web.close()
    return True


def _get(web: net.Http, what: str) -> list[dict]:
    return web.json("GET", "/clip/v2/resource/" + what).get("data", [])


def lights(hub: dict) -> list[Found]:
    """Every lamp the bridge knows, by room."""
    web = _web(hub)
    rooms = {c["rid"]: r["metadata"]["name"] for r in _get(web, "room") for c in r.get("children", [])}
    names = {d["id"]: d.get("metadata", {}).get("name") for d in _get(web, "device")}
    fast = {e["owner"]["rid"]: e for e in _get(web, "entertainment") if e.get("renderer")}
    out = []
    for lamp in _get(web, "light"):
        owner = lamp["owner"]["rid"]
        live = fast.get(owner, {})
        parts = len((live.get("segments") or {}).get("segments", [])) or 1
        points = int((lamp.get("gradient") or {}).get("points_capable") or 0)
        name = (lamp.get("metadata") or {}).get("name") or names.get(owner) or "Hue lamp"
        entry = {"type": TYPE, "id": f"{hub['id']}:{lamp['id']}", "name": name, "hub": hub["id"],
                 "light": lamp["id"], "live": live.get("id", ""), "color": "color" in lamp, "points": points,
                 "count": parts if parts > 1 else max(1, points), "kind": "Lamp"}
        note = "" if entry["color"] else "white light only"
        if entry["count"] > 1:
            note = f"{entry['count']} colors at once"
        out.append(Found(TYPE, entry["id"], entry["name"], rooms.get(owner, "no room"), entry, note=note))
    web.close()
    return sorted(out, key=lambda f: (f.where, f.name))


def switches(hub: dict) -> list[dict]:
    """The buttons of all Hue switches: [{"id", "device", "number"}]."""
    web = _web(hub)
    names = {d["id"]: d["metadata"]["name"] for d in _get(web, "device")}
    rows = [{"id": b["id"], "device": names.get(b["owner"]["rid"], "Switch"), "number": b["metadata"]["control_id"]}
            for b in _get(web, "button")]
    web.close()
    return sorted(rows, key=lambda r: (r["device"], r["number"]))


# ---- colors ------------------------------------------------------------------------------------------------
def felt(level: float) -> float:
    return level ** (1 / DIMMING)


def spread(c: np.ndarray, n: int) -> np.ndarray:
    """The colors c, stretched or shrunk to n colors."""
    at = np.linspace(0, len(c) - 1, n)
    return np.stack([np.interp(at, np.arange(len(c)), c[:, k]) for k in range(3)], axis=1)


def steady(c: np.ndarray, entry: dict, ms: int = 200) -> dict:
    """The request that makes a lamp show these colors."""
    if not c.any():
        return {"on": {"on": False}}
    body = {"on": {"on": True}, "dimming": {"brightness": round(max(0.5, 100 * felt(int(c.max()) / 255)), 2)},
            "dynamics": {"duration": ms}}

    def xy(rgb) -> dict:
        x, y = to_xy(rgb)
        return {"xy": {"x": round(x, 4), "y": round(y, 4)}}
    if not entry.get("color", True):
        body["color_temperature"] = {"mirek": int(np.clip(454 - 301 * float(split_level(c[0])[0][2]), 153, 454))}
    elif entry.get("points", 0) > 1 and (c != c[0]).any():
        body["gradient"] = {"points": [{"color": xy(p)} for p in spread(c, entry["points"])]}
    else:
        body["color"] = xy(c.mean(axis=0))
    return body


def packet(n: int, area: str, channels: list[tuple[int, tuple]]) -> bytes:
    """One live frame: channels = [(channel number, (r, g, b)), ...]"""
    out = b"HueStream" + bytes((2, 0, n & 255, 0, 0, 1, 0)) + area.encode("ascii")
    for number, rgb in channels:
        x, y = to_xy(rgb)
        level = felt(split_level(rgb)[1])
        out += struct.pack(">B3H", number, round(x * 65535), round(y * 65535), round(level * 65535))
    return out


# ---- the bridge, shared by all its lamps -------------------------------------------------------------------
class Bridge:
    def __init__(self, hub: dict) -> None:
        self.hub = hub
        self.users: set[HueLight] = set()                        # everyone who needs the connection
        self.lamps: dict[str, HueLight] = {}                     # those that show our colors
        self.colors: dict[str, np.ndarray] = {}
        self.times: dict[str, deque] = {}
        self.todo: dict[str, None] = {}                          # lamps whose steady light must be sent, oldest first
        self.trouble: str | None = None
        self.session: set[str] = set()                           # lamps in live mode, also while it starts or ends
        self.why_not_live = ""
        self._changed = self._asked = 0.0
        self._lock = threading.RLock()                           # opening and closing
        self._wake = threading.Condition()                       # everything above
        self._say = threading.Lock()                             # one slow request at a time
        self._said: deque = deque(maxlen=AT_ONCE)                # when the last ones were
        self._listening = False
        self._web: net.Http | None = None
        self._running = False
        self._stop_live = threading.Event()
        self._threads: list[threading.Thread] = []

    # --- lamps come and go -------------------------------------------------------------------------------
    def join(self, lamp: "HueLight") -> dict:
        """The lamp wants to be used. Returns its present state. Raises OSError if the bridge can't be reached."""
        with self._lock:
            web = _web(self.hub)
            try:
                state = web.json("GET", "/clip/v2/resource/light/" + lamp.entry["light"])["data"][0]
            except net.HttpError as e:
                web.close()
                if e.status in (401, 403):
                    raise OSError("The bridge no longer knows Ulukun. Connect it again: Devices → Add a light.") from e
                raise OSError("The bridge no longer has this lamp." if e.status == 404 else str(e)) from e
            self.trouble, self._asked = None, time.monotonic()
            with self._wake:
                self.lamps[lamp.info.key] = lamp
                self.users.add(lamp)
            if self._running:
                web.close()
            else:
                self._web, self._running = web, True
                self._stop_live.clear()
                self._threads = [threading.Thread(target=j, name="hue", daemon=True) for j in (self._steady_loop, self._live_loop)]
                for t in self._threads:
                    t.start()
                self.listen()
            return state

    def listen(self) -> None:
        """Start hearing Hue switches, if the user wants that. It ends by itself when hub["buttons"] becomes empty."""
        if self._running and self.hub.get("buttons") and not self._listening:
            self._listening = True
            threading.Thread(target=self._listen_loop, name="hue-listen", daemon=True).start()

    def leave(self, lamp: "HueLight") -> None:
        with self._lock:
            if lamp not in self.users:
                return
            with self._wake:
                self.users.discard(lamp)
                if self.lamps.get(lamp.info.key) is lamp:
                    for box in (self.lamps, self.colors, self.times, self.todo):
                        box.pop(lamp.info.key, None)
                last = not self.users
                self._running = self._running and not last
                self._wake.notify_all()
            if last:
                self._stop_live.set()
                for t in self._threads:
                    if t is not threading.current_thread():
                        t.join(2)
                if self._web:
                    self._web.close()
                    self._web = None

    def withdraw(self, lamp: "HueLight") -> None:
        """This lamp shows no more pictures. Afterwards it can be changed with put(): live light would cover that."""
        key = lamp.info.key
        with self._wake:
            for box in (self.lamps, self.colors, self.times, self.todo):
                box.pop(key, None)
            if key in self.session:
                self._stop_live.set()
        until = time.monotonic() + 3
        while key in self.session and time.monotonic() < until:
            time.sleep(0.02)

    def ping(self) -> None:
        with self._lock:
            if time.monotonic() - self._asked > 8:               # one question for all lamps
                web = _web(self.hub)
                web.json("GET", "/clip/v2/resource/bridge")
                web.close()
                self._asked = time.monotonic()

    def show(self, lamp: "HueLight", c: np.ndarray) -> None:
        if self.trouble:
            raise OSError(self.trouble)
        key, now = lamp.info.key, time.monotonic()
        with self._wake:
            self.colors[key], self._changed = c.copy(), now
            self.times.setdefault(key, deque(maxlen=MOVING)).append(now)
            self.todo[key] = None
            self._wake.notify_all()

    def _moving(self) -> bool:
        now = time.monotonic()
        return any(len(t) == MOVING and now - t[0] < 1.0 for t in self.times.values())

    # --- steady light -------------------------------------------------------------------------------------
    def put(self, lamp: "HueLight", body: dict) -> None:
        """Change one lamp by web request."""
        with self._say:
            web = self._web or _web(self.hub)
            if len(self._said) == AT_ONCE:
                time.sleep(max(0.0, self._said[0] + A_SECOND - time.monotonic()))
            self._said.append(time.monotonic())
            for attempt in range(4):
                try:
                    web.json("PUT", "/clip/v2/resource/light/" + lamp.entry["light"], body)
                    break
                except net.HttpError as e:
                    if e.status not in (429, 503) or attempt == 3:         # too many requests: wait a little
                        raise
                    time.sleep(0.5)

    def _steady_loop(self) -> None:
        while self._running:
            with self._wake:
                key = next((k for k in self.todo if k not in self.session), None)
                # about to go live: no need for single requests
                if key is None or (self._moving() and not self.why_not_live and self.lamps[key].entry.get("live")):
                    self._wake.wait(0.2)
                    continue
                self.todo.pop(key)
                lamp, c = self.lamps.get(key), self.colors.get(key)
            if lamp is None or c is None:
                continue
            try:
                self.put(lamp, steady(c, lamp.entry))
            except OSError as e:
                self.trouble = str(e)

    # --- live light ----------------------------------------------------------------------------------------
    def _live_loop(self) -> None:
        not_before = 0.0
        while self._running:
            with self._wake:
                if not self._moving() or time.monotonic() < not_before or not any(
                        lamp.entry.get("live") for lamp in self.lamps.values()):
                    self._wake.wait(0.2)
                    continue
                self._stop_live.clear()
                self.session = {k for k, lamp in self.lamps.items() if lamp.entry.get("live")}
            try:
                self._live()
                self.why_not_live = ""
            except (OSError, KeyError, IndexError, ValueError) as e:
                if str(e) != self.why_not_live:
                    log.warning("no live light: %s", e)
                self.why_not_live = str(e) or type(e).__name__
                not_before = time.monotonic() + 20
            finally:
                with self._wake:
                    for k in self.session:                       # after live mode the bridge shows the old light again
                        if k in self.colors:
                            self.todo[k] = None
                    self.session = set()
                    self._wake.notify_all()

    def _live(self) -> None:
        """Stream until the colors stand still."""
        web = _web(self.hub)
        area, channels = self._area(web)
        path = "/clip/v2/resource/entertainment_configuration/" + area
        web.json("PUT", path, {"action": "start"})
        con = None
        try:
            # (bridges with old software have no application id; they want the key itself as name)
            con = Dtls(self.hub["address"], self.hub.get("live_port", LIVE_PORT),
                       (self.hub.get("app") or secret.show(self.hub["key"])).encode(),
                       bytes.fromhex(secret.show(self.hub["client_key"])))
            with self._wake:
                self.session = {k for _n, k, _i, _of in channels}          # more lamps than fit in? They get steady light
                for k in self.session:
                    self.todo.pop(k, None)
            n, sent, sent_for = 0, 0.0, -1.0
            while self._running and not self._stop_live.is_set():
                now = time.monotonic()
                with self._wake:
                    if now - self._changed > QUIET_AFTER:
                        break
                    changed, frame = self._changed, []
                    for number, k, i, of in channels:
                        c = self.colors.get(k)
                        if c is not None:
                            frame.append((number, tuple(int(v) for v in c[min(len(c) - 1, i * len(c) // of)])))
                if frame and (changed != sent_for or now - sent > 0.5):      # it ends by itself after 10 s of silence
                    n += 1
                    con.send(packet(n, area, frame))
                    sent, sent_for = now, changed
                time.sleep(max(0.001, 1 / LIVE_FPS - (time.monotonic() - now)))
        finally:
            if con:
                con.close()
            try:
                web.json("PUT", path, {"action": "stop"})
            except OSError:
                pass
            web.close()

    def _area(self, web: net.Http) -> tuple[str, list[tuple[int, str, int, int]]]:
        """Our entertainment area with exactly our lamps: (its id, [(channel, lamp key, part, number of parts)])."""
        mine, n = {}, 0
        with self._wake:
            for lamp in self.lamps.values():
                n += lamp.count
                if lamp.entry.get("live") and len(mine) < MAX_LIVE and n <= MAX_CHANNELS:
                    mine[lamp.entry["live"]] = lamp
        areas = _get(web, "entertainment_configuration")
        area = next((a for a in areas if a["id"] == self.hub.get("area") or a["metadata"]["name"] == AREA), None)
        if area and {s["service"]["rid"] for s in area["locations"]["service_locations"]} != set(mine):
            web.json("DELETE", "/clip/v2/resource/entertainment_configuration/" + area["id"])
            area = None
        if area is None:
            rows = []
            for rid, lamp in mine.items():
                x, y, z = SPOTS.get(lamp.placement["place"], (0.0, -0.5, 0.0))
                rows.append({"service": {"rid": rid, "rtype": "entertainment"}, "positions": [{"x": x, "y": y, "z": z}]})
            new = web.json("POST", "/clip/v2/resource/entertainment_configuration", {
                "metadata": {"name": AREA}, "configuration_type": "monitor",
                "locations": {"service_locations": rows}})["data"][0]["rid"]
            area = _get(web, "entertainment_configuration/" + new)[0]
        self.hub["area"] = area["id"]
        parts = [(m["service"]["rid"], int(m.get("index") or 0), ch["channel_id"])
                 for ch in area["channels"] for m in ch["members"][:1]]
        out = []
        for rid, i, number in parts:
            if rid in mine:
                of = 1 + max(j for r, j, _n in parts if r == rid)
                out.append((number, mine[rid].info.key, i, of))
        if not out:
            raise OSError("the entertainment area has no channels")
        return area["id"], out

    # --- Hue switches ---------------------------------------------------------------------------------------
    def _listen_loop(self) -> None:
        """Pass on button presses. The bridge keeps this request open and writes a line for everything that happens."""
        while self._running and self.hub.get("buttons"):
            web = _web(self.hub, timeout=60)
            try:
                web._c = c = web._connect()
                c.request("GET", "/eventstream/clip/v2", headers={**web.headers, "Accept": "text/event-stream"})
                answer = c.getresponse()
                while self._running and self.hub.get("buttons"):
                    line = answer.fp.readline()
                    if not line:
                        break
                    if line.startswith(b"data:"):
                        for id_, what in button_events(json.loads(line[5:])):
                            PRESSES.put((self.hub["id"], id_, what))
            except (OSError, ValueError) as e:
                log.info("listening to switches: %s", e)
            finally:
                web.close()
            for _ in range(30):
                if self._running:
                    time.sleep(0.1)
        self._listening = False


def button_events(messages: list) -> list[tuple[str, str]]:
    """[(button id, what happened)] from one line of the event stream."""
    out = []
    for m in messages:
        for d in m.get("data", []) if m.get("type") == "update" else []:
            if d.get("type") == "button" and "button" in d:
                b = d["button"]
                what = (b.get("button_report") or {}).get("event") or b.get("last_event")
                if what:
                    out.append((d["id"], what))
    return out


_bridges: dict[str, Bridge] = {}


def bridge(hub: dict) -> Bridge:
    b = _bridges.get(hub["id"])
    if b is None or b.hub is not hub:
        b = _bridges[hub["id"]] = Bridge(hub)
    return b


def forget(hub: dict) -> None:
    """The user removed the last lamp: take our area off the bridge again."""
    _bridges.pop(hub["id"], None)
    if hub.get("area"):
        try:
            _web(hub).json("DELETE", "/clip/v2/resource/entertainment_configuration/" + hub["area"])
        except OSError:
            pass


def open(entry: dict, cfg: dict) -> "HueLight":                  # noqa: A001
    hub = cfg["hubs"].get(entry["hub"])
    if not hub:
        raise ValueError("its Hue Bridge isn't connected any more")
    return HueLight(entry, hub)


class HueLight(NetDevice):
    MAX_FPS, VENDOR = LIVE_FPS, "Philips Hue"

    def __init__(self, entry: dict, hub: dict) -> None:
        n = entry.get("count", 1)
        self.bridge = bridge(hub)
        super().__init__(entry, "line" if n > 1 else "point", n, where="Hue Bridge")

    @property
    def host(self) -> dict:
        return self.bridge.hub

    def _hello(self) -> None:
        state = self.bridge.join(self)
        before = {"on": {"on": state["on"]["on"]}}
        if state.get("dimming"):
            before["dimming"] = {"brightness": state["dimming"]["brightness"]}
        warm = state.get("color_temperature") or {}
        points = (state.get("gradient") or {}).get("points") or []
        if len(points) > 1:
            before["gradient"] = {"points": [{"color": {"xy": p["color"]["xy"]}} for p in points]}
        elif warm.get("mirek"):
            before["color_temperature"] = {"mirek": warm["mirek"]}
        elif state.get("color"):
            before["color"] = {"xy": state["color"]["xy"]}
        self.remember(before)

    def _ping(self) -> None:
        self.bridge.ping()

    def _bye(self) -> None:
        self.bridge.leave(self)

    def _send(self, c) -> None:
        if self._is_new(c):
            self.bridge.show(self, c)

    def _goodbye(self, how: str) -> None:
        self.bridge.withdraw(self)
        before, now = self.entry.pop("before", None), self._sent
        if how == "dark":
            self.bridge.put(self, steady(np.zeros((1, 3), np.uint8), self.entry))
        elif now is not None and how == "restore" and before:
            self.bridge.put(self, before)
        elif now is not None and now.any():                      # "keep": after live mode the bridge went back to old light
            self.bridge.put(self, steady(now, self.entry))
