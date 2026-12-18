"""Optional automation (all OFF by default):
  * Auto Cinema: switch to Cinema while a video app is fullscreen, then switch back
  * Lights off with the PC: lock / sleep / monitor off (events come from MainWindow.nativeEvent)
  * Evening schedule: a chosen mode between two times, then switch back
"""
from __future__ import annotations

import ctypes
import datetime as dt
import logging
import os
import time
from ctypes import wintypes

from PySide6.QtCore import QObject, QTimer

from . import modes

from .automation_defaults import AUTOMATION_DEFAULTS as DEFAULTS  # noqa: F401

# window messages handled by MainWindow.nativeEvent
WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK, WTS_SESSION_UNLOCK = 0x7, 0x8
WM_POWERBROADCAST = 0x0218
PBT_APMSUSPEND, PBT_APMRESUMEAUTOMATIC, PBT_POWERSETTINGCHANGE = 0x4, 0x12, 0x8013


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8)]


GUID_CONSOLE_DISPLAY_STATE = GUID(0x6FE69556, 0x704A, 0x47A0,
                                  (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47))


class POWERBROADCAST_SETTING(ctypes.Structure):
    _fields_ = [("PowerSetting", GUID), ("DataLength", wintypes.DWORD), ("Data", wintypes.DWORD)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD)]


def register_system_events(hwnd: int) -> None:
    """Ask Windows to tell this window about lock/unlock and monitor on/off."""
    try:
        ctypes.windll.wtsapi32.WTSRegisterSessionNotification(wintypes.HWND(hwnd), 0)
    except Exception:
        pass
    try:
        ctypes.windll.user32.RegisterPowerSettingNotification(
            wintypes.HANDLE(hwnd), ctypes.byref(GUID_CONSOLE_DISPLAY_STATE), 0)
    except Exception:
        pass


def front_window(primary: bool) -> tuple[str | None, bool]:
    """(process name of the window in front, whether it covers the whole chosen monitor)."""
    u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = u32.GetForegroundWindow()
    if not hwnd:
        return None, False
    cls = ctypes.create_unicode_buffer(256)
    u32.GetClassNameW(hwnd, cls, 256)
    if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd"):
        return "the desktop", False
    covers = False
    r = wintypes.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(r))
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if u32.GetMonitorInfoW(u32.MonitorFromWindow(hwnd, 2), ctypes.byref(mi)) and bool(mi.dwFlags & 1) == primary:
        m = mi.rcMonitor
        covers = r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = k32.OpenProcess(0x1000, False, pid.value)       # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None, covers
    try:
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        if not k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return None, covers
        return os.path.basename(buf.value).lower(), covers
    finally:
        k32.CloseHandle(h)


def fullscreen_app(primary: bool) -> str | None:
    """Process name of the foreground window if it covers a whole monitor (primary or not)."""
    app, covers = front_window(primary)
    return app if covers else None


def _hm(s: str) -> dt.time:
    h, m = s.split(":")
    return dt.time(int(h), int(m))


def in_window(now: dt.time, start: dt.time, end: dt.time) -> bool:
    if start <= end:
        return start <= now < end
    return now >= start or now < end      # e.g. 23:00 -> 07:00


class Automation(QObject):
    RETRY_MS = 5000         # after waking up: wait this long before looking again for a missing device
    ON_AFTER = 2.0          # a video must be fullscreen this long before Cinema turns on
    OFF_AFTER = 3.0         # ... and out of fullscreen this long before the previous setup comes back

    def __init__(self, engine, on_change, rescan=None) -> None:
        super().__init__()
        self.engine = engine
        self.on_change = on_change              # UI refresh callback
        self.rescan = rescan or engine.scan     # the window's rescan also rebuilds its device lists
        self._expected: set[str] = set()        # devices that were there before the PC slept
        self._tries = 0
        self._sched_mode = None                 # the mode the running schedule applied
        self.status = ""                        # shown on the Automation page
        self._cinema_prev = None                # engine state to restore after fullscreen
        self._seen_since = None                 # when the video went fullscreen
        self._gone_since = None                 # ... and when it stopped being fullscreen
        self._sched_prev = None
        self._sched_active = False
        self._t = QTimer(self)
        self._t.timeout.connect(self._tick)
        self._t.start(1000)
        self._n = 0

    @property
    def a(self) -> dict:
        return self.engine.cfg["automation"]

    def _tick(self) -> None:
        self._n += 1
        if self.a["auto_cinema"]:
            self._check_fullscreen()
        elif self._cinema_prev is not None:
            logging.getLogger("ulukun.automation").info("Auto Cinema switched off in the settings")
            self._end_cinema()
        if self._n % 30 == 1:
            self._check_schedule()

    # -- auto cinema -------------------------------------------------------------------------
    def _check_fullscreen(self) -> None:
        screen = self.engine.cfg.get("screen") or "Main"
        try:
            app, covers = front_window(primary=screen.startswith("Main"))
        except Exception:
            app, covers = None, False
        is_video = covers and app in [x.strip().lower() for x in self.a["video_apps"]]
        now = time.monotonic()
        # wait a moment both ways: entering and leaving fullscreen often flickers for a second, and starting the
        # screen reader right while a video player switches its fullscreen mode is the worst moment to do it
        if is_video:
            self._gone_since = None
            self._seen_since = self._seen_since or now
        else:
            self._seen_since = None
            self._gone_since = self._gone_since or now
        if is_video and self._cinema_prev is None:
            if modes.common_mode(self.engine) == "cinema":
                self.status = f"Cinema already on ({app} is fullscreen)."
                return
            if now - self._seen_since < self.ON_AFTER - 0.1:
                self.status = f"{app} is fullscreen: Cinema in a moment…"
                return
            self._cinema_prev = self.engine.snapshot_state()
            logging.getLogger("ulukun.automation").info("Auto Cinema on: %s is fullscreen", app)
            modes.apply_mode(self.engine, "cinema")
            self.status = f"Cinema mode on because {app} is fullscreen."
            self.on_change()
        elif not is_video and self._cinema_prev is not None:
            if now - self._gone_since < self.OFF_AFTER - 0.1:
                return
            players = [x.strip().lower() for x in self.a["video_apps"]]
            why = f"{app} left fullscreen" if app in players else f"{app or 'another window'} is in front"
            logging.getLogger("ulukun.automation").info("Auto Cinema off: %s", why)
            self._end_cinema()
        elif self._cinema_prev is None:
            self.status = "Watching for fullscreen video…"

    def _end_cinema(self) -> None:
        if modes.common_mode(self.engine) == "cinema":       # user didn't change it meanwhile
            self.engine.restore_state(self._cinema_prev)
            logging.getLogger("ulukun.automation").info("Back to the setup from before Cinema")
        else:
            logging.getLogger("ulukun.automation").info("The mode was changed during Cinema: kept as it is")
        self._cinema_prev = None
        self.status = "Fullscreen ended: back to your previous setup."
        self.on_change()

    # -- schedule ----------------------------------------------------------------------------
    def _check_schedule(self) -> None:
        a = self.a
        try:
            inside = a["schedule"] and in_window(dt.datetime.now().time(), _hm(a["schedule_start"]),
                                                 _hm(a["schedule_end"]))
        except ValueError:
            inside = False
        mid = a.get("schedule_mode", "rest")
        if inside and not self._sched_active:
            self._sched_active, self._sched_mode = True, mid
            if modes.common_mode(self.engine) != mid:
                self._sched_prev = self.engine.snapshot_state()
                modes.apply_mode(self.engine, mid)
                self.on_change()
        elif inside and mid != self._sched_mode:      # 'use mode' was changed during the evening
            if modes.common_mode(self.engine) == self._sched_mode:    # (and the lights weren't)
                if self._sched_prev is None:
                    self._sched_prev = self.engine.snapshot_state()
                modes.apply_mode(self.engine, mid)
                self.on_change()
            self._sched_mode = mid
        elif not inside and self._sched_active:
            self._sched_active = False
            if self._sched_prev is not None and modes.common_mode(self.engine) == self._sched_mode:
                self.engine.restore_state(self._sched_prev)
                self.on_change()
            self._sched_prev = None

    def schedule_changed(self) -> None:
        self._check_schedule()

    # -- lights off with the PC (called by MainWindow.nativeEvent) ----------------------------
    def on_lock(self, locked: bool) -> None:
        if not locked:
            self.engine.auto_off_reasons.discard("lock")
        elif self.a["off_on_lock"]:
            self.engine.auto_off_reasons.add("lock")

    def on_display(self, on: bool) -> None:
        if on:
            self.engine.auto_off_reasons.discard("monitor")
        elif self.a["off_on_monitor"]:
            self.engine.auto_off_reasons.add("monitor")

    def on_suspend(self) -> None:
        if self.a["off_on_sleep"]:
            self.engine.auto_off_reasons.add("sleep")
            self.engine.blackout_now()

    def on_resume(self) -> None:
        self.engine.auto_off_reasons.discard("sleep")
        self._expected |= set(self.engine.keys())
        self._tries = 5
        logging.getLogger("ulukun.automation").info("PC woke up: reconnecting the devices")
        QTimer.singleShot(3000, self._rescan_after_resume)

    def _rescan_after_resume(self) -> None:
        self.rescan()               # USB serial/HID handles can go stale across sleep
        self.on_change()
        ready = {d.info.key for d in self.engine.devices
                 if not (d.last_error or "").startswith("Could not open")}
        if self._expected - ready and self._tries > 0:      # some devices take longer to wake up
            self._tries -= 1
            QTimer.singleShot(self.RETRY_MS, self._rescan_after_resume)
        else:
            self._expected = set()
