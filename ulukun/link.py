"""How the command program and the AI connection talk to the running app: a named pipe on this PC.

One JSON line goes in, {"cmd": ..., "args": {...}}, and one comes back: {"ok": true, "result": ...} or
{"ok": false, "error": "..."}. Nothing is opened on the network. Only the standard library is used here, so the
command program starts quickly.
"""
from __future__ import annotations

import json
import threading
import time

PIPE = "Ulukun-control"
TIMEOUT = 25.0

NOT_RUNNING = "Ulukun isn't running. Open it from the Start menu, then try again."


class LinkError(Exception):
    """Something the user (or the AI) should read: what went wrong and what to do."""


class NotRunning(LinkError):
    def __init__(self) -> None:
        super().__init__(NOT_RUNNING)


def _open(name: str):
    end = time.monotonic() + 3
    while True:
        try:
            return open(rf"\\.\pipe\{name}", "r+b", buffering=0)
        except FileNotFoundError:
            raise NotRunning from None
        except OSError as e:                     # all lines busy: one is free again in a moment
            if time.monotonic() > end:
                raise LinkError(f"Couldn't reach Ulukun: {e}") from None
            time.sleep(0.05)


def _exchange(line: bytes, name: str) -> bytes:
    with _open(name) as pipe:
        pipe.write(line)
        data = b""
        while not data.endswith(b"\n"):
            part = pipe.read(65536)
            if not part:
                raise LinkError("Ulukun closed the connection without an answer. Its log file may say why.")
            data += part
        return data


def call(cmd: str, args: dict | None = None, name: str = PIPE, timeout: float = TIMEOUT):
    """Run a command in the app and return its result. Raises LinkError."""
    line = json.dumps({"cmd": cmd, "args": args or {}}).encode() + b"\n"
    box: dict = {}

    def work() -> None:
        try:
            box["data"] = _exchange(line, name)
        except Exception as e:                                        # noqa: BLE001
            box["error"] = e
    t = threading.Thread(target=work, daemon=True)        # reading from a pipe has no timeout of its own
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise LinkError("Ulukun didn't answer in time. Try again in a moment.")
    if "error" in box:
        e = box["error"]
        raise e if isinstance(e, LinkError) else LinkError(f"Couldn't reach Ulukun: {e}")
    reply = json.loads(box["data"])
    if not reply.get("ok"):
        raise LinkError(reply.get("error") or "Ulukun reported an unknown problem.")
    return reply.get("result")
