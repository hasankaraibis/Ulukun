"""The other end of ulukun/devices/dtls.py for the tests: a small DTLS server that checks the shared key."""
from __future__ import annotations

import ctypes
import socket
import threading
import time
from ctypes import c_char_p, c_int, c_uint, c_void_p

from ulukun.devices import dtls

_Psk = ctypes.CFUNCTYPE(c_uint, c_void_p, c_char_p, c_void_p, c_uint)


class DtlsServer:
    """Accepts one client after the other. Everything received is in .got as (time, bytes)."""

    def __init__(self, identity: bytes, key: bytes, port: int = 0) -> None:
        dtls._lib = dtls._lib or dtls._OpenSsl()
        self.lib, self.identity, self.key = dtls._lib, identity, key
        s = self.lib.s
        s.DTLS_server_method.restype = c_void_p
        s.SSL_set_accept_state.argtypes = [c_void_p]
        s.SSL_CTX_set_psk_server_callback.argtypes = [c_void_p, _Psk]
        self.got: list[tuple[float, bytes]] = []
        self.clients = self.refused = 0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", port))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.running = False
        self.thread.join(2)
        self.sock.close()

    def _run(self) -> None:
        lib = self.lib

        def psk(_ssl, who, out, out_max):
            if who != self.identity or len(self.key) > out_max:
                return 0
            ctypes.memmove(out, self.key, len(self.key))
            return len(self.key)
        cb = _Psk(psk)
        buf = ctypes.create_string_buffer(65536)
        con = ctx = None
        peer, ready = None, False
        while self.running:
            try:
                data, frm = self.sock.recvfrom(65535)
            except (TimeoutError, ConnectionError):
                continue
            if frm != peer:                                      # a new client
                if con:
                    lib.SSL_free(con)
                    lib.SSL_CTX_free(ctx)
                ctx = lib.SSL_CTX_new(lib.s.DTLS_server_method())
                lib.SSL_CTX_set_cipher_list(ctx, dtls.CIPHER)
                lib.s.SSL_CTX_set_psk_server_callback(ctx, cb)
                con = lib.SSL_new(ctx)
                rd, wr = lib.BIO_new(lib.BIO_s_mem()), lib.BIO_new(lib.BIO_s_mem())
                for b in (rd, wr):
                    lib.BIO_ctrl(b, dtls.EMPTY_MEANS_WAIT, -1, None)
                lib.SSL_set_bio(con, rd, wr)
                lib.SSL_set_options(con, dtls.NO_QUERY_MTU)
                lib.SSL_ctrl(con, dtls.SET_MTU, 1200, None)
                lib.s.SSL_set_accept_state(con)
                peer, ready = frm, False
            lib.BIO_write(rd, data, len(data))
            lib.ERR_clear_error()
            if not ready:
                r = lib.SSL_do_handshake(con)
                if r == 1:
                    ready = True
                    self.clients += 1
                elif lib.SSL_get_error(con, c_int(r)) != dtls.WANT_READ:
                    self.refused += 1
                    peer = None
            if ready:
                while (n := lib.SSL_read(con, buf, len(buf))) > 0:
                    self.got.append((time.monotonic(), buf.raw[:n]))
            while lib.BIO_ctrl_pending(wr):
                n = lib.BIO_read(wr, buf, len(buf))
                self.sock.sendto(buf.raw[:n], frm)
