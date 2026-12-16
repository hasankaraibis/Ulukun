"""Only one Ulukun at a time: two would fight over the same lights.

A Windows mutex decides who runs. It is atomic, so two copies started at the same moment can't both win, and
Windows frees it when the process ends, however it ends. A local socket carries "show" and "quit" to the winner.
"""
from __future__ import annotations

import ctypes
import time

NAME = "Ulukun-single-instance"
_ALREADY_EXISTS = 183
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.restype = ctypes.c_void_p
_k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
_k32.CloseHandle.argtypes = [ctypes.c_void_p]
_held = None


def acquire(name: str = NAME) -> bool:
    """True if this process is now the only one."""
    global _held
    h = _k32.CreateMutexW(None, False, name)
    if ctypes.get_last_error() == _ALREADY_EXISTS:
        _k32.CloseHandle(h)
        return False
    _held = h
    return True


def release() -> None:
    global _held
    if _held:
        _k32.CloseHandle(_held)
        _held = None


def send(message: bytes, name: str = NAME) -> bool:
    """Tell the running copy something. False if it isn't listening (still starting, or just closing)."""
    from PySide6.QtNetwork import QLocalSocket
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(300):
        return False
    sock.write(message)
    return sock.waitForBytesWritten(500)


def claim(seconds: float = 10) -> bool:
    """Become the only copy (True), or bring the running one to the front (False)."""
    end = time.monotonic() + seconds
    while True:
        if acquire():
            return True
        if send(b"show") or time.monotonic() > end:
            return False
        time.sleep(0.1)


def quit_running(seconds: float = 15) -> bool:
    """Close the running copy and wait until it is really gone."""
    end = time.monotonic() + seconds
    while not acquire():
        send(b"quit")
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    release()
    return True
