"""Looks for lights everywhere at once: in the home network, over Bluetooth, on USB and in OpenRGB.

Everything runs in threads of its own; the results are fetched with news(). A light can be reported twice: first as soon as
it answers, then again with its real name and size.
"""
from __future__ import annotations

import logging
import queue
import threading
import time

from .devices import net
from .devices.family import FAMILIES, Found, family

log = logging.getLogger("ulukun.finder")
SECONDS = 12.0


class Finder:
    def __init__(self, seconds: float = SECONDS, families: tuple[str, ...] = FAMILIES) -> None:
        self.seconds = seconds
        self.families = [family(f) for f in families]
        self.problems: list[str] = []
        self._news: queue.SimpleQueue = queue.SimpleQueue()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._end = 0.0

    def start(self) -> "Finder":
        self._end = time.monotonic() + self.seconds
        jobs = [(net.search, (self.families, self._found, self.seconds, self._stop))]
        jobs += [(m.search, (self._found, self.seconds, self._stop)) for m in self.families if hasattr(m, "search")]
        for fn, args in jobs:
            self._run(fn, *args)
        return self

    def _run(self, fn, *args) -> None:
        def work() -> None:
            try:
                fn(*args)
            except OSError as e:
                self.problems.append(str(e))
            except Exception:                                                                        # noqa: BLE001
                log.exception("searching")
        t = threading.Thread(target=work, name="find", daemon=True)
        self._threads.append(t)
        t.start()

    def _found(self, f: Found) -> None:
        self._news.put(f)
        m = family(f.type)
        if hasattr(m, "complete"):
            def ask() -> None:
                try:
                    m.complete(f)
                except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
                    log.info("%s at %s: %s", f.name, f.where, e)
                    return
                self._news.put(f)
            self._run(ask)

    def news(self) -> list[Found]:
        out = []
        while not self._news.empty():
            out.append(self._news.get())
        return out

    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads)

    @property
    def progress(self) -> float:
        return min(1.0, 1 - max(0.0, self._end - time.monotonic()) / self.seconds)

    def stop(self) -> None:
        self._stop.set()


def find(seconds: float = 8.0) -> tuple[list[Found], list[str]]:
    """Search and wait for the result (for the `ulukun` command and AI apps). Returns (lights, problems)."""
    f = Finder(seconds).start()
    while f.running:
        time.sleep(0.05)
    hits = {x.id: x for x in f.news()}
    return sorted(hits.values(), key=lambda x: (x.type, x.name)), f.problems
