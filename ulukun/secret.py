"""Keys for a light bridge or a smart home are stored encrypted, so that only this Windows user can read them."""
from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_char))]


NO_WINDOW = 0x1


def _crypt(fn, data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    src, dst = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    if not fn(ctypes.byref(src), None, None, None, None, NO_WINDOW, ctypes.byref(dst)):
        raise ValueError("Windows could not read this key. Connect the light again.")
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(dst.data, ctypes.c_void_p))


def hide(text: str) -> str:
    return base64.b64encode(_crypt(ctypes.windll.crypt32.CryptProtectData, text.encode())).decode()


def show(hidden: str) -> str:
    try:
        raw = base64.b64decode(hidden, validate=True)
    except (TypeError, ValueError):
        raise ValueError("This key is damaged. Connect the light again.") from None
    return _crypt(ctypes.windll.crypt32.CryptUnprotectData, raw).decode()
