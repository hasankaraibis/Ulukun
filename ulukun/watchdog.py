"""Freeze detector: writes to the log when a part of Ulukun stops answering, and where it was stuck.

Parts report in by calling beat(name) often: the window every half second, the light loop on every picture. A
separate thread looks every second. When a part has been quiet for LIMIT seconds it writes one warning with what
every thread was doing at that moment, and when the part answers again, how long it was stuck. The parts never
wait for the watchdog, so it can't slow anything down.

When the whole PC was asleep (or frozen), the watchdog itself was stopped too: that gap is written down as such
instead of counting as a freeze of Ulukun.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
import traceback

log = logging.getLogger("ulukun.watchdog")

LIMIT = 3.0       # seconds without an answer before it counts as stuck
LOOK = 1.0        # how often the watchdog looks


def thread_stacks() -> str:
    """Where every thread of Ulukun is right now, readable."""
    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for ident, frame in sys._current_frames().items():
        if ident == threading.get_ident():
            continue
        out.append(f"--- thread {names.get(ident, ident)}:\n" + "".join(traceback.format_stack(frame, limit=12)))
    return "\n".join(out)


class Watchdog:
    def __init__(self, limit: float = LIMIT, look: float = LOOK) -> None:
        self.limit, self.look = limit, look
        self._beats: dict[str, float] = {}
        self._stuck: dict[str, float] = {}       # name -> when it went quiet
        self._paused: set[str] = set()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def beat(self, name: str) -> None:
        self._beats[name] = time.monotonic()

    def pause(self, name: str) -> None:
        """A part that rests on purpose (the light loop while the lights are stopped)."""
        self._paused.add(name)
        self._beats.pop(name, None)
        self._stuck.pop(name, None)

    def resume(self, name: str) -> None:
        self._paused.discard(name)
        self.beat(name)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="watchdog", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def check(self, now: float) -> None:
        for name, last in list(self._beats.items()):
            if name in self._paused:
                continue
            quiet = now - last
            if quiet >= self.limit and name not in self._stuck:
                self._stuck[name] = last
                log.warning("FREEZE: the %s hasn't answered for %.1f s. Where each part of Ulukun is now:\n%s",
                            name, quiet, thread_stacks())
            elif quiet < self.limit and name in self._stuck:
                log.warning("The %s answers again after being stuck for %.1f s", name, last - self._stuck.pop(name))

    def _run(self) -> None:
        prev = time.monotonic()
        while not self._stop.wait(self.look):
            now = time.monotonic()
            gap = now - prev
            prev = now
            if gap >= self.limit + self.look:
                # the watchdog itself didn't run: the PC slept or everything stood still, not just Ulukun
                log.warning("Nothing in Ulukun ran for %.1f s (the PC was asleep or the whole PC froze)", gap)
                for name in self._beats:
                    self._beats[name] = now
                self._stuck.clear()
                continue
            try:
                self.check(now)
            except Exception:
                log.exception("watchdog")


dog = Watchdog()
