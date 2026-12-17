"""The `ulukun` command: what the buttons do, for a terminal or a script. Run `ulukun --help`."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import __version__, claude
from .link import LinkError, NotRunning, call

EXAMPLES = """examples:
  ulukun status
  ulukun off
  ulukun mode cinema
  ulukun effect rain speed=2 color1=orange
  ulukun effect "solid color" color1=#ff7800 --on keyboards
  ulukun brightness 40
  ulukun set smoothing_ms=200            change a setting of what is showing now
  ulukun list rain                       what can be set, and what it means
  ulukun shortcut rain Ctrl+Alt+R
  ulukun settings evening_schedule=on evening_start=22:30
  ulukun device strip brightness=70
  ulukun strip left=17 top=30 right=18   then: ulukun strip done
  ulukun find                            search for Wi-Fi, Bluetooth and Hue lights
  ulukun add wled:a1b2c3 --place left    the id comes from find
  ulukun place "floor lamp" right        also: above, below, behind, around, room
  ulukun setup                           let Claude control your lights"""


def value(s: str):
    """"2" -> 2, "on" stays text (the app understands it)."""
    try:
        v = json.loads(s)
    except ValueError:
        return s
    return v if isinstance(v, (int, float, bool, list)) else s


def pairs(items: list[str]) -> dict:
    out = {}
    for x in items:
        k, eq, v = x.partition("=")
        if not eq or not k:
            raise LinkError(f"{x!r} must look like name=value, for example speed=2.")
        out[k.strip()] = value(v)
    return out


def show(v, indent: int = 0) -> str:
    """Nested results as plain indented text."""
    pad = "  " * indent
    if isinstance(v, dict):
        if not v:
            return pad + "(nothing)"
        return "\n".join(f"{pad}{k}:\n{show(x, indent + 1)}" if _nested(x) else f"{pad}{k}: {_one(x)}"
                         for k, x in v.items())
    if isinstance(v, list):
        return "\n".join(f"{pad}- {show(x, indent + 1).lstrip()}" if isinstance(x, dict) else f"{pad}- {_one(x)}"
                         for x in v) or pad + "(none)"
    return pad + _one(v)


def _nested(x) -> bool:
    return isinstance(x, dict) or (isinstance(x, list) and any(isinstance(y, dict) or len(str(y)) > 40 for y in x))


def _one(x) -> str:
    if isinstance(x, bool):
        return "on" if x else "off"
    if isinstance(x, list):
        return ", ".join(map(_one, x)) or "none"
    return "none" if x is None else str(x)


# ---- setup: allow it in the window, then tell Claude ---------------------------------------------------
def _start_app() -> None:
    if getattr(sys, "frozen", False):
        os.startfile(Path(sys.executable).with_name("Ulukun.exe"))
    else:
        raise NotRunning


def _hello(seconds: float) -> dict:
    end = time.monotonic() + seconds
    while True:
        try:
            return call("hello")
        except NotRunning:
            if time.monotonic() > end:
                raise
            time.sleep(0.5)


def setup(remove: bool = False) -> int:
    if remove:
        had = claude.disconnect()
        print("Removed Ulukun from: " + ", ".join(had) + "." if had else "Claude didn't have Ulukun.")
        return 0
    try:
        hello = _hello(0)
    except NotRunning:
        print("Starting Ulukun...")
        _start_app()
        hello = _hello(30)
    if not hello["allowed"]:
        call("ask")
        print("Ulukun is asking you something in its window. Choose Yes there to go on.", flush=True)
        for _ in range(600):                                                    # 5 minutes
            time.sleep(0.5)
            hello = call("hello")
            if hello["allowed"] or not hello["asking"]:
                break
        if not hello["allowed"]:
            print("Not allowed, so nothing was changed.")
            return 1
    print("AI apps may control Ulukun.")
    print("Added to: " + ", ".join(claude.connect()) + ".")
    call("watch_claude")
    print("\nIn Claude Code: start a new session.\nIn the Claude app: quit it completely and open it again. Closing the "
          "window isn't enough: right-click its icon next to the clock and choose Quit.\n\nThen just ask, for example:\n"
          "  Make my lights rain, but dimmer.\n  Help me set up my LED strip.")
    return 0


# ---- the commands --------------------------------------------------------------------------------------
def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="ulukun", description="Control your lights. Ulukun must be running.",
                                epilog=EXAMPLES, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--version", action="version", version=f"Ulukun {__version__}")
    p.add_argument("--json", action="store_true", help="print the answer as JSON, for scripts")
    s = p.add_subparsers(dest="cmd", metavar="command", required=True)

    def add(name: str, text: str, *args):
        c = s.add_parser(name, help=text, description=text)
        for a, kw in args:
            c.add_argument(a, **kw)
        return c
    on = ("--on", dict(metavar="LIGHT", action="append", help="only this light, e.g. strip or keyboards"))
    sets = ("settings", dict(nargs="*", metavar="name=value"))
    add("status", "what every light shows now")
    add("on", "lights on")
    add("off", "lights off")
    add("mode", "pick a quick mode", ("name", {}), sets, on)
    add("effect", "pick an effect", ("name", {}), sets, on)
    add("set", "change settings of what is showing", ("settings", dict(nargs="+", metavar="name=value")), on)
    add("brightness", "brightness of everything, 5 to 100", ("percent", {}))
    add("list", "explain modes, effects, settings or shortcuts", ("about", dict(nargs="?", default="overview")))
    add("save-mode", "make a mode look like the lights do now", ("name", {}))
    add("reset-mode", "put a mode back to how it came", ("name", {}))
    add("settings", "show or change app settings", sets)
    add("shortcut", "give a mode or effect a keyboard shortcut", ("name", {}),
        ("keys", dict(help="e.g. Ctrl+Alt+R, or none to remove it")))
    add("device", "switch one light on or off, or correct its colors", ("name", {}), sets)
    add("strip", "set up the LED strip with a test picture", ("settings", dict(nargs="*", metavar="name=value | done")))
    add("rescan", "connect everything again")
    add("find", "search for new lights (10 seconds)")
    add("add", "use a light that find has found", ("id", {}), ("lights", dict(nargs="*", help="which lamps behind a bridge (their ids)")),
        ("--place", dict(help="left, right, above, below, behind, around or room")))
    add("place", "say where a light stands", ("name", {}), ("place", {}),
        ("--runs", dict(help='first to last color, e.g. "Bottom to top"')))
    add("blink", "flash a light to see which one it is", ("name", {}))
    add("remove", "stop using a light you added", ("name", {}))
    add("setup", "let Claude control your lights",
        ("--remove", dict(action="store_true", help="take Ulukun out of Claude again")))
    add("mcp", "the connection for AI apps (they start it themselves)")
    return p


def request(a) -> tuple[str, dict]:
    """The command for the app."""
    lights = {"devices": a.on} if getattr(a, "on", None) else {}
    if a.cmd == "status":
        return "get_lights", {}
    if a.cmd in ("on", "off"):
        return "set_lights", {"power": a.cmd == "on"}
    if a.cmd in ("mode", "effect"):
        return "set_lights", {a.cmd: a.name, "settings": pairs(a.settings), **lights}
    if a.cmd == "set":
        return "set_lights", {"settings": pairs(a.settings), **lights}
    if a.cmd == "brightness":
        return "set_lights", {"brightness": value(a.percent.rstrip("%"))}
    if a.cmd == "list":
        return "list_options", {"about": a.about}
    if a.cmd in ("save-mode", "reset-mode"):
        return "save_mode", {"mode": a.name, "action": "reset" if a.cmd == "reset-mode" else "save_current"}
    if a.cmd == "settings":
        return ("change_settings", {"settings": pairs(a.settings)}) if a.settings else ("list_options", {"about": "settings"})
    if a.cmd == "shortcut":
        return "set_shortcut", {"action": a.name, "keys": "" if a.keys.casefold() == "none" else a.keys}
    if a.cmd == "device":
        return "tune_device", {"device": a.name, **pairs(a.settings)}
    if a.cmd == "find":
        return "find_lights", {}
    if a.cmd == "add":
        return "add_light", {"id": a.id, **({"lights": a.lights} if a.lights else {}), **({"place": a.place} if a.place else {})}
    if a.cmd == "place":
        return "place_light", {"device": a.name, "place": a.place, **({"runs": a.runs} if a.runs else {})}
    if a.cmd in ("blink", "remove"):
        return "place_light", {"device": a.name, a.cmd: True}
    if a.cmd == "strip":
        return "set_up_strip", {**pairs([x for x in a.settings if x != "done"]),
                                **({"done": True} if "done" in a.settings else {})}
    return "rescan_devices", {}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["mcp"]:
        from .mcp import serve
        return serve()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")             # old consoles can't show every character
    a = parser().parse_args(argv)
    try:
        if a.cmd == "setup":
            return setup(a.remove)
        result = call(*request(a))
        print(json.dumps(result, indent=2, ensure_ascii=False) if a.json else show(result))
        return 0
    except (LinkError, claude.ClaudeError) as e:
        print(e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
