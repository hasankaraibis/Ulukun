"""One background thread for screen or sound capture that is started and stopped as effects need it.

Never two at once. dxcam hands out ONE reader per screen: a new thread that started while the old one was still
finishing got the same reader, and the old thread closed it while the new one was using it. That crashed the
whole app (Auto Cinema turning Cinema off and on quickly). Sound had the same race ("Stream not open").

So a new thread first waits until the previous one has fully let go. If capture is wanted again while the newest
thread is still waiting, that thread simply carries on instead of a new one being queued behind it.
"""
from __future__ import annotations

import threading
from typing import Callable


class OneAtATime:
    def __init__(self, name: str, body: Callable[[threading.Event], None]) -> None:
        self.name = name
        self._body = body                     # body(halt) captures until halt is set (or fails)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._halt = threading.Event()        # stop signal of the newest thread
        self._halt.set()
        self._waiting = False                 # the newest thread hasn't begun yet
        self.users = 0

    @property
    def running(self) -> bool:
        return not self._halt.is_set()

    def acquire(self) -> None:
        with self._lock:
            self.users += 1
            self._start()

    def release(self) -> None:
        with self._lock:
            self.users = max(0, self.users - 1)
            if self.users == 0:
                self._halt.set()

    def restart(self) -> None:
        """Stop and start again (e.g. another screen was chosen)."""
        with self._lock:
            if self.running:
                self._halt.set()
                self._start()

    def join(self, timeout: float | None = None) -> None:
        t = self._thread
        if t is not None:
            t.join(timeout)

    def _start(self) -> None:                 # called with the lock held
        if self.running:
            return
        if self._waiting:                     # it hasn't touched the screen yet: let it go on
            self._halt.clear()
            return
        prev, self._halt, self._waiting = self._thread, threading.Event(), True
        self._thread = threading.Thread(target=self._run, args=(self._halt, prev), name=self.name, daemon=True)
        self._thread.start()

    def _run(self, halt: threading.Event, prev: threading.Thread | None) -> None:
        if prev is not None:
            prev.join()                       # the previous thread lets go first
        with self._lock:
            if halt is self._halt:
                self._waiting = False
            if halt.is_set():
                return
        try:
            self._body(halt)
        finally:
            halt.set()                        # stopped by itself (an error): the next acquire() starts again
