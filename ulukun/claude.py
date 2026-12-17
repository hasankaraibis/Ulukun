"""Adds Ulukun to Claude's list of tools (MCP servers), and takes it out again.

Claude keeps that list in two settings files: one for Claude Code (terminal and the Code tab), one for the chats in
the Claude app. Only the entry "ulukun" is touched; everything else in the files stays as it is. Standard library
only: the command program uses this too.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

NAME = "ulukun"
ROOT = Path(__file__).resolve().parent.parent
CODE, APP = "Claude Code", "Claude app"


class ClaudeError(Exception):
    pass


def server() -> dict:
    """How an AI app starts Ulukun's MCP server."""
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return {"command": str(exe.with_name("ulukun-cli.exe")), "args": ["mcp"]}
    return {"command": str(exe.with_name("python.exe")), "args": [str(ROOT / "run_cli.py"), "mcp"]}


def snippet() -> str:
    """For other AI apps: most of them take this in their MCP settings."""
    return json.dumps({"mcpServers": {NAME: server()}}, indent=2)


def _code_file() -> Path | None:
    folder = os.environ.get("CLAUDE_CONFIG_DIR")
    f = Path(folder or Path.home()) / ".claude.json"
    return f if f.exists() else None                        # it exists once Claude Code has been used


def _app_file() -> Path | None:
    """The Claude app has used several places; take the one with a settings file, else the newest kind of folder."""
    local, roaming = (Path(os.environ.get(v) or Path.home() / "none") for v in ("LOCALAPPDATA", "APPDATA"))
    folders = [*sorted(local.glob("Claude-Data/claude_*")),
               *sorted(local.glob("Packages/Claude_*/LocalCache/Roaming/Claude")), roaming / "Claude"]
    files = [d / "claude_desktop_config.json" for d in folders if d.is_dir()]
    return next((f for f in files if f.exists()), files[0] if files else None)


def places() -> dict[str, Path]:
    """Which of Claude's settings files are on this PC."""
    return {n: f for n, f in ((CODE, _code_file()), (APP, _app_file())) if f}


def _read(f: Path) -> dict:
    try:
        text = f.read_text("utf-8-sig")
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ClaudeError(f"Couldn't read {f}: {e}") from None
    try:
        d = json.loads(text) if text.strip() else {}
    except ValueError:
        d = None
    if not isinstance(d, dict) or not isinstance(d.get("mcpServers", {}), dict):
        raise ClaudeError(f"{f} has a mistake in it, so Ulukun left it alone.")
    return d


def _change(f: Path, entry: dict | None) -> None:
    """Write (or remove, None) Ulukun's entry. The folder <file>.lock is Claude Code's sign for "being written"."""
    lock = f.with_name(f.name + ".lock")
    end = time.monotonic() + 5
    while True:
        try:
            lock.mkdir()
            break
        except FileExistsError:
            if time.monotonic() > end:
                raise ClaudeError(f"Claude is busy with {f}. Try again in a moment.") from None
            time.sleep(0.1)
        except OSError as e:
            raise ClaudeError(f"Couldn't write {f}: {e}") from None
    tmp = f.with_name(f.name + ".ulukun-tmp")
    try:
        d = _read(f)
        servers = dict(d.get("mcpServers", {}))
        servers.pop(NAME, None)
        if entry:
            servers[NAME] = entry
        if servers == d.get("mcpServers", {}):
            return
        d["mcpServers"] = servers
        tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False), "utf-8", newline="\n")
        os.replace(tmp, f)                                  # all or nothing: never a half-written file
    except (OSError, ValueError) as e:
        raise ClaudeError(f"Couldn't write {f}: {e}") from None
    finally:
        tmp.unlink(missing_ok=True)
        try:
            lock.rmdir()
        except OSError:
            pass


def _is_mine(entry) -> bool:
    """Does this entry start this copy of Ulukun (and not another one on the same PC)?"""
    me = server()
    return (isinstance(entry, dict) and entry.get("args") == me["args"]
            and str(entry.get("command")).casefold() == me["command"].casefold())


def connected() -> list[str]:
    """The parts of Claude that know this copy of Ulukun."""
    out = []
    for name, f in places().items():
        try:
            if _is_mine(_read(f).get("mcpServers", {}).get(NAME)):
                out.append(name)
        except ClaudeError:
            pass
    return out


def put_back(name: str) -> bool:
    """Add the entry again if it is gone. True if it was."""
    f = places().get(name)
    if f is None or NAME in _read(f).get("mcpServers", {}):
        return False
    _change(f, _entry(name))
    return True


def which(client: str) -> str | None:
    """The part of Claude that calls itself `client` when it opens the MCP server."""
    c = client.casefold()
    return CODE if c.startswith("claude-code") else APP if c.startswith(("claude", "local-agent")) else None


def _entry(name: str) -> dict:
    return {"type": "stdio", **server()} if name == CODE else server()


def connect() -> list[str]:
    found = places()
    if not found:
        raise ClaudeError("Claude isn't on this PC, or hasn't been opened yet. Install it from claude.ai/download, "
                          "open it once, then try again.")
    for name, f in found.items():
        _change(f, _entry(name))
    return list(found)


def disconnect() -> list[str]:
    """Returns the parts of Claude that had this copy of Ulukun. Another copy's entry stays."""
    had = []
    for name, f in places().items():
        if _is_mine(_read(f).get("mcpServers", {}).get(NAME)):
            _change(f, None)
            had.append(name)
    return had
