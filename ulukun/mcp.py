"""MCP server: lets Claude and other AI apps use Ulukun. Started by them as `ulukun-cli.exe mcp`.

MCP is JSON-RPC, one message per line on stdin/stdout. This server only passes the tools below on to the running app
(control.py), so it needs nothing but the standard library. It speaks both kinds of MCP: 2026-07-28, where every
request names its version, and the earlier versions that begin with "initialize".
"""
from __future__ import annotations

import json
import sys
import threading

from . import __version__
from .link import LinkError, call

NEW = "2026-07-28"
OLD = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"]
META = "io.modelcontextprotocol/"

MODES = ["cinema", "day", "rest", "gaming", "music", "focus"]
EFFECTS = ["Screen Sync", "Solid Color", "Calm Breath", "Two-Color Fade", "Color Drift", "Rainbow River",
           "Color Carousel", "Rainbow Rings", "Twister", "Blend Wave", "Swell", "Shooting Star", "Glider", "Fireflies",
           "Color Push", "Fill Up", "First Light", "Night Sky", "Rain", "Thunderstorm", "Music Bars", "Loudness Meter",
           "Music Pulse", "Off"]

PLACES = ["Around the screen", "Behind the screen", "Left of the screen", "Right of the screen", "Above the screen",
          "Below the screen", "Somewhere in the room"]

INSTRUCTIONS = """\
Ulukun controls the user's lights: the LED strip behind the monitor, RGB keyboards, and the lamps they added (Philips Hue \
and many others). Changes are visible in the room at \
once, so just do what was asked and say it briefly. For a relative wish ("dimmer", "faster") read get_lights first. \
Setting names differ per effect; list_options about that mode or effect explains them with their ranges. \
Changing a setting while a mode is on saves it in that mode. You can't see the lights: ask the user how it looks."""


def _tool(name: str, title: str, text: str, props: dict | None = None, required: tuple = (), reads: bool = False) -> dict:
    return {"name": name, "title": title, "description": text,
            "inputSchema": {"type": "object", "properties": props or {}, "additionalProperties": False,
                            **({"required": list(required)} if required else {})},
            "annotations": {"title": title, "readOnlyHint": reads, "destructiveHint": False, "idempotentHint": True,
                            "openWorldHint": False}}


def _num(lo: float, hi: float, text: str = "") -> dict:
    return {"type": "number", "minimum": lo, "maximum": hi, **({"description": text} if text else {})}


def _side(where: str) -> dict:
    return {"type": "integer", "minimum": 0, "maximum": 400, "description": f"LEDs on the {where}"}


_DEVICES = {"type": "array", "items": {"type": "string"},
            "description": "Only these lights: \"strip\", \"keyboards\", \"lamps\", or a name or id from get_lights. Leave out "
                           "for all."}

TOOLS = [
    _tool("get_lights", "Show the lights",
          "What every light shows now: power, brightness, mode or effect, settings, problems.", reads=True),
    _tool("list_options", "List what is possible",
          "Explains a mode, an effect, the app settings or the shortcuts, with ranges and current values.",
          {"about": {"type": "string", "description": "\"overview\" (all modes and effects), the name of one mode or "
                                                      "effect, \"settings\" or \"shortcuts\"."}}, reads=True),
    _tool("set_lights", "Change the lights",
          "Switch the lights on or off, pick a mode or an effect, change its settings. Example: "
          "{\"effect\": \"Rain\", \"settings\": {\"speed\": 2, \"color1\": \"#00aaff\"}}. For one plain color use "
          "Solid Color with color1.",
          {"power": {"type": "boolean"},
           "brightness": _num(5, 100, "Percent, for everything together."),
           "mode": {"type": "string", "enum": MODES},
           "effect": {"type": "string", "enum": EFFECTS},
           "settings": {"type": "object", "description": "Settings of the mode or effect (the new one, or else what is "
                        "showing). own_brightness (5-100) works for all of them, keyboard_brightness and lamp_brightness (0-100) for "
                        "modes."},
           "devices": _DEVICES}),
    _tool("save_mode", "Save or reset a mode",
          "save_current: the mode becomes what the lights show now. reset: back to how the mode came with Ulukun.",
          {"mode": {"type": "string", "enum": MODES},
           "action": {"type": "string", "enum": ["save_current", "reset"]}}, ("mode", "action")),
    _tool("change_settings", "Change app settings",
          "Automation (cinema for fullscreen video, evening schedule, lights off with the PC), start with Windows, "
          "linked lights, window and shortcuts on/off. Names: list_options about \"settings\".",
          {"settings": {"type": "object"}}, ("settings",)),
    _tool("set_shortcut", "Change a keyboard shortcut",
          "Keys that start a mode or effect (or toggle, brighter, dimmer) anywhere in Windows.",
          {"action": {"type": "string", "description": "For example \"Rain\", \"cinema\" or \"toggle\"."},
           "keys": {"type": "string", "description": "For example \"Ctrl+Alt+R\". Empty removes the shortcut."}},
          ("action", "keys")),
    _tool("tune_device", "Adjust one light",
          "Switch one light on or off in Ulukun, or correct its colors for every mode. show_white lights it plain white "
          "for judging; switch it off again afterwards.",
          {"device": {"type": "string", "description": "Like one entry of devices in set_lights."},
           "enabled": {"type": "boolean"}, "brightness": _num(0, 100, "Percent"),
           "warmth": _num(-1, 1, "Higher makes white warmer, lower makes it bluer."),
           "red": _num(0, 100, "Percent"), "green": _num(0, 100, "Percent"), "blue": _num(0, 100, "Percent"),
           "gamma": _num(0.5, 2.5, "Above 1 keeps dark colors darker."), "show_white": {"type": "boolean"},
           "reset": {"type": "boolean", "description": "Forget all corrections first."}}, ("device",)),
    _tool("set_up_strip", "Set up the LED strip",
          "Teaches Ulukun where the LEDs are, together with the user. 1. Ask them to sit in front of the monitor, and "
          "for the LED count per side if they know it. 2. Call this: the strip shows one color per side (left red, top "
          "green, right blue, bottom yellow, first LED white). 3. Ask what they see. First fix start and direction (the "
          "white LED is the start), then the counts: a color running 2 LEDs past its corner means that side has 2 too "
          "many. 4. Repeat until every color ends at its corner, then call with done=true.",
          {"device": {"type": "string", "description": "Only needed with several strips."},
           "left": _side("left"), "top": _side("top"), "right": _side("right"), "bottom": _side("bottom"),
           "start": {"type": "string", "enum": ["Bottom left", "Top left", "Top right", "Bottom right"],
                     "description": "Corner of the first LED, seen from the front."},
           "direction": {"type": "string", "enum": ["Clockwise", "Counterclockwise"]},
           "done": {"type": "boolean", "description": "The user confirmed it: save and end the test picture."}}),
    _tool("rescan_devices", "Connect everything again",
          "After plugging something in, or after closing another lighting app."),
    _tool("find_lights", "Search for new lights",
          "Looks for lights that could be added: Philips Hue, WLED, LIFX, Govee and others in the home network, Bluetooth lights, "
          "OpenRGB, Home Assistant. Takes 10 seconds and changes nothing.", reads=True),
    _tool("add_light", "Add a light",
          "Starts using a light from find_lights. Only for lights the user says are theirs. Its answer says what comes next, e.g. "
          "pressing a button on the Hue Bridge, or choosing from the lamps behind it.",
          {"id": {"type": "string", "description": "From find_lights."},
           "lights": {"type": "array", "items": {"type": "string"}, "description": "Which lamps behind a bridge, by the ids it listed."},
           "place": {"type": "string", "enum": PLACES, "description": "Where it stands, seen from the front of the monitor."}}, ("id",)),
    _tool("place_light", "Place, blink, rename or remove a light",
          "Says where an added light stands, so it copies the right part of the picture in Cinema and Gaming.",
          {"device": {"type": "string", "description": "Name or id from get_lights."},
           "place": {"type": "string", "enum": PLACES},
           "runs": {"type": "string", "enum": ["Bottom to top", "Top to bottom", "Left to right", "Right to left"],
                    "description": "For lights with several colors in a row: from the first color to the last."},
           "blink": {"type": "boolean", "description": "Flash it for a few seconds, so the user can tell which one it is."},
           "name": {"type": "string", "description": "A new name."},
           "remove": {"type": "boolean", "description": "Stop using it. Only if the user asked for that."}}, ("device",)),
]


class RpcError(Exception):
    def __init__(self, code: int, message: str, data=None) -> None:
        super().__init__(message)
        self.body = {"code": code, "message": message, **({"data": data} if data is not None else {})}


def _call_tool(params: dict) -> dict:
    name, args = params.get("name"), params.get("arguments") or {}
    if name not in [t["name"] for t in TOOLS]:
        raise RpcError(-32602, f"Unknown tool: {name}")
    try:
        text, bad = json.dumps(call(name, args), ensure_ascii=False, separators=(",", ":")), False
    except LinkError as e:
        text, bad = str(e), True                   # a normal answer with isError: the AI reads it and can react
    return {"content": [{"type": "text", "text": text}], "isError": bad}


_told = False


def _tell_app(client) -> None:
    """Let Ulukun know, once, which AI app opened this (it shows that in the settings). Never holds up an answer."""
    global _told
    if _told or not isinstance(client, dict):
        return
    _told = True

    def work() -> None:
        try:
            call("seen", {"client": str(client.get("name", ""))})
        except LinkError:
            pass                                            # Ulukun isn't running
    threading.Thread(target=work, daemon=True).start()


def answer(msg) -> dict | None:
    """The reply to one message, or None for notifications."""
    if not isinstance(msg, dict) or not isinstance(msg.get("method"), str):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
    if "id" not in msg:
        return None
    method, params = msg["method"], msg.get("params") or {}
    info = {"name": "ulukun", "title": "Ulukun", "version": __version__}
    try:
        if not isinstance(params, dict):
            raise RpcError(-32602, "params must be an object")
        meta = params.get("_meta") or {}
        version = meta.get(META + "protocolVersion")
        _tell_app(params.get("clientInfo") if method == "initialize" else meta.get(META + "clientInfo"))
        new = version is not None
        if new and version != NEW:
            raise RpcError(-32022, "Unsupported protocol version", {"supported": [NEW], "requested": version})
        if method == "server/discover" and new:
            res = {"supportedVersions": [NEW], "capabilities": {"tools": {}}, "instructions": INSTRUCTIONS}
        elif method == "initialize" and not new:
            want = params.get("protocolVersion")
            res = {"protocolVersion": want if want in OLD else OLD[0], "capabilities": {"tools": {}},
                   "serverInfo": info, "instructions": INSTRUCTIONS}
        elif method == "ping" and not new:
            res = {}
        elif method == "tools/list":
            res = {"tools": TOOLS}
        elif method == "tools/call":
            res = _call_tool(params)
        else:
            raise RpcError(-32601, f"Method not found: {method}")
    except RpcError as e:
        return {"jsonrpc": "2.0", "id": msg["id"], "error": e.body}
    if new:
        res |= {"resultType": "complete", "_meta": {META + "serverInfo": info}}
        if method in ("server/discover", "tools/list"):
            res |= {"ttlMs": 3_600_000, "cacheScope": "public"}
    return {"jsonrpc": "2.0", "id": msg["id"], "result": res}


def serve(inp=None, out=None) -> int:
    """Answer until the AI app closes the connection."""
    inp, out = inp or sys.stdin.buffer, out or sys.stdout.buffer
    for line in inp:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            reply = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            reply = answer(msg)
        if reply is not None:
            try:
                out.write(json.dumps(reply, ensure_ascii=False).encode("utf-8") + b"\n")
                out.flush()
            except OSError:                                  # the other side is gone
                break
    return 0
