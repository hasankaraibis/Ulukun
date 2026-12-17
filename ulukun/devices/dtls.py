"""The encrypted UDP connection (DTLS 1.2 with a shared key) that a Hue Bridge wants for live light.

Python can't do DTLS itself, but the OpenSSL that comes with it can, so this calls it directly.
"""
from __future__ import annotations

import ctypes
import socket
import ssl  # noqa: F401  (loads OpenSSL into the process)
import time
from ctypes import c_char_p, c_int, c_long, c_uint, c_void_p

CIPHER = b"PSK-AES128-GCM-SHA256"
WANT_READ = 2
MIN_VERSION, DTLS_1_2 = 123, 0xFEFD                     # SSL_CTRL_SET_MIN_PROTO_VERSION
SET_MTU, HANDLE_TIMEOUT = 17, 74
NO_QUERY_MTU = 0x1000
EMPTY_MEANS_WAIT = 130                                  # BIO_C_SET_BUF_MEM_EOF_RETURN

_Psk = ctypes.CFUNCTYPE(c_uint, c_void_p, c_char_p, c_void_p, c_uint, c_void_p, c_uint)
_lib = None


class _OpenSsl:
    def __init__(self) -> None:
        for end in ("-3", "-3-x64", "-3-arm64"):
            try:
                self.s, self.c = ctypes.CDLL(f"libssl{end}.dll"), ctypes.CDLL(f"libcrypto{end}.dll")
                break
            except OSError:
                continue
        else:
            raise OSError("The encryption part of Ulukun is missing.")
        p, i, n = c_void_p, c_int, None
        for lib, name, res, *args in (
                (self.s, "DTLS_client_method", p), (self.s, "SSL_CTX_new", p, p), (self.s, "SSL_CTX_free", n, p),
                (self.s, "SSL_CTX_set_cipher_list", i, p, c_char_p), (self.s, "SSL_CTX_ctrl", c_long, p, i, c_long, p),
                (self.s, "SSL_CTX_set_psk_client_callback", n, p, _Psk), (self.s, "SSL_new", p, p),
                (self.s, "SSL_free", n, p), (self.s, "SSL_set_bio", n, p, p, p), (self.s, "SSL_set_connect_state", n, p),
                (self.s, "SSL_do_handshake", i, p), (self.s, "SSL_get_error", i, p, i),
                (self.s, "SSL_set_options", ctypes.c_uint64, p, ctypes.c_uint64), (self.s, "SSL_ctrl", c_long, p, i, c_long, p),
                (self.s, "SSL_write", i, p, c_char_p, i), (self.s, "SSL_read", i, p, p, i), (self.s, "SSL_shutdown", i, p),
                (self.c, "BIO_new", p, p), (self.c, "BIO_s_mem", p), (self.c, "BIO_ctrl", c_long, p, i, c_long, p),
                (self.c, "BIO_ctrl_pending", ctypes.c_size_t, p), (self.c, "BIO_read", i, p, p, i),
                (self.c, "BIO_write", i, p, c_char_p, i), (self.c, "ERR_clear_error", n)):
            fn = getattr(lib, name)
            fn.restype, fn.argtypes = res, args
            setattr(self, name, fn)


class Dtls:
    """Connects on creation; raises OSError if that fails."""

    def __init__(self, ip: str, port: int, identity: bytes, key: bytes, timeout: float = 5.0) -> None:
        global _lib
        _lib = _lib or _OpenSsl()
        self._ctx = self._ssl = None
        self._buf = ctypes.create_string_buffer(65536)
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._sock.connect((ip, port))
            self._setup(identity, key)
            self._shake_hands(timeout)
            self._sock.setblocking(False)
        except BaseException:
            self.close()
            raise

    def _setup(self, identity: bytes, key: bytes) -> None:
        def psk(_ssl, _hint, who, who_max, secret, secret_max):
            if len(identity) >= who_max or len(key) > secret_max:
                return 0
            ctypes.memmove(who, identity + b"\0", len(identity) + 1)
            ctypes.memmove(secret, key, len(key))
            return len(key)
        self._psk = _Psk(psk)                                    # OpenSSL calls it later: keep it alive
        self._ctx = _lib.SSL_CTX_new(_lib.DTLS_client_method())
        if not self._ctx or _lib.SSL_CTX_set_cipher_list(self._ctx, CIPHER) != 1:
            raise OSError("This encryption isn't available.")
        _lib.SSL_CTX_ctrl(self._ctx, MIN_VERSION, DTLS_1_2, None)
        _lib.SSL_CTX_set_psk_client_callback(self._ctx, self._psk)
        self._ssl = _lib.SSL_new(self._ctx)
        self._in, self._out = _lib.BIO_new(_lib.BIO_s_mem()), _lib.BIO_new(_lib.BIO_s_mem())
        for b in (self._in, self._out):
            _lib.BIO_ctrl(b, EMPTY_MEANS_WAIT, -1, None)
        _lib.SSL_set_bio(self._ssl, self._in, self._out)         # now belongs to the connection
        _lib.SSL_set_options(self._ssl, NO_QUERY_MTU)
        _lib.SSL_ctrl(self._ssl, SET_MTU, 1200, None)
        _lib.SSL_set_connect_state(self._ssl)

    def _flush(self) -> None:
        while _lib.BIO_ctrl_pending(self._out):
            n = _lib.BIO_read(self._out, self._buf, len(self._buf))
            if n <= 0:
                break
            self._sock.send(self._buf.raw[:n])

    def _shake_hands(self, timeout: float) -> None:
        end = time.monotonic() + timeout
        while True:
            _lib.ERR_clear_error()
            r = _lib.SSL_do_handshake(self._ssl)
            why = 0 if r == 1 else _lib.SSL_get_error(self._ssl, r)
            self._flush()
            if r == 1:
                return
            if why != WANT_READ:
                raise OSError("The encrypted connection was refused.")
            left = end - time.monotonic()
            if left <= 0:
                raise OSError("No answer to the encrypted connection.")
            self._sock.settimeout(min(left, 0.4))
            try:
                data = self._sock.recv(65535)
                _lib.BIO_write(self._in, data, len(data))
            except TimeoutError:
                _lib.SSL_ctrl(self._ssl, HANDLE_TIMEOUT, 0, None)     # sends the last messages again when it's time
                self._flush()
            except ConnectionError:                                   # it isn't listening yet
                time.sleep(0.1)

    def send(self, data: bytes) -> None:
        """Raises OSError if the other side has ended the connection."""
        try:
            while True:
                got = self._sock.recv(65535)
                _lib.BIO_write(self._in, got, len(got))
                _lib.ERR_clear_error()
                r = _lib.SSL_read(self._ssl, self._buf, len(self._buf))
                if r <= 0 and _lib.SSL_get_error(self._ssl, r) != WANT_READ:
                    raise OSError("The live connection was ended.")
        except BlockingIOError:
            pass
        _lib.ERR_clear_error()
        if _lib.SSL_write(self._ssl, data, len(data)) != len(data):
            raise OSError("The live connection was ended.")
        self._flush()

    def close(self) -> None:
        if self._ssl:
            try:
                _lib.ERR_clear_error()
                _lib.SSL_shutdown(self._ssl)
                self._flush()
            except OSError:
                pass
            _lib.SSL_free(self._ssl)
        if self._ctx:
            _lib.SSL_CTX_free(self._ctx)
        self._ssl = self._ctx = None
        self._sock.close()
