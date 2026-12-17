"""Pretend hubs for test_lights.py: a Hue Bridge, Home Assistant and OpenRGB. See fake_lights.py."""
from __future__ import annotations

import base64
import ctypes
import json
import ssl
import struct
import tempfile
import time
from collections import namedtuple
from ctypes import c_char_p, c_int, c_long, c_void_p
from pathlib import Path

from fake_dtls import DtlsServer
from fake_lights import Tcp, Web


def certificate(name: str = "0017885a1b2c3d4e") -> tuple[str, str]:
    """A fresh self-made certificate, like the one in a Hue Bridge: (certificate file, key file)."""
    from ulukun.devices import dtls
    dtls._lib = dtls._lib or dtls._OpenSsl()
    c = dtls._lib.c
    p, i = c_void_p, c_int
    for fn, res, *args in (("EVP_PKEY_Q_keygen", p, p, p, c_char_p, c_char_p), ("X509_new", p), ("X509_set_version", i, p, c_long),
                           ("X509_get_serialNumber", p, p), ("ASN1_INTEGER_set", i, p, c_long), ("X509_getm_notBefore", p, p),
                           ("X509_getm_notAfter", p, p), ("X509_gmtime_adj", p, p, c_long), ("X509_set_pubkey", i, p, p),
                           ("X509_get_subject_name", p, p), ("X509_set_issuer_name", i, p, p), ("EVP_sha256", p),
                           ("X509_NAME_add_entry_by_txt", i, p, c_char_p, i, c_char_p, i, i, i), ("X509_sign", i, p, p, p),
                           ("i2d_X509", i, p, p), ("i2d_PrivateKey", i, p, p)):
        f = getattr(c, fn)
        f.restype, f.argtypes = res, args or None
    key, x = c.EVP_PKEY_Q_keygen(None, None, b"EC", b"P-256"), c.X509_new()
    c.X509_set_version(x, 2)
    c.ASN1_INTEGER_set(c.X509_get_serialNumber(x), 1)
    c.X509_gmtime_adj(c.X509_getm_notBefore(x), -86400)
    c.X509_gmtime_adj(c.X509_getm_notAfter(x), 86400 * 30)
    c.X509_set_pubkey(x, key)
    subject = c.X509_get_subject_name(x)
    c.X509_NAME_add_entry_by_txt(subject, b"CN", 0x1001, name.encode(), -1, -1, 0)
    c.X509_set_issuer_name(x, subject)
    assert c.X509_sign(x, key, c.EVP_sha256()) > 0

    def der(fn, obj) -> bytes:
        buf = ctypes.create_string_buffer(fn(obj, None))
        fn(obj, ctypes.byref(c_void_p(ctypes.addressof(buf))))
        return buf.raw
    folder = Path(tempfile.mkdtemp())
    (folder / "cert.pem").write_text(ssl.DER_cert_to_PEM_cert(der(c.i2d_X509, x)))
    kind = "EC PRIVATE " + "KEY"                                 # (in two parts, so that nobody takes this file for a leaked key)
    (folder / "key.pem").write_text(f"-----BEGIN {kind}-----\n{base64.encodebytes(der(c.i2d_PrivateKey, key)).decode()}"
                                    f"-----END {kind}-----\n")
    return str(folder / "cert.pem"), str(folder / "key.pem")


# ---- Hue Bridge ---------------------------------------------------------------------------------------------------
class FakeHue(Web):
    """With two lamps that can do live light (one of them with 3 parts), and one that only does white."""

    def __init__(self, cert=None) -> None:
        self.button, self.keys, self.areas, self.puts = False, set(), {}, []
        self.client_key, self.app = bytes(range(16)), "app-1234"
        self.live_on, self.busy, self.events, self.number = None, False, [], 0
        self.busy_lamps: dict = {}                               # lamps in the live area -> what they showed before
        self.dtls = DtlsServer(self.app.encode(), self.client_key)
        xy = {"xy": {"x": 0.4573, "y": 0.41}}
        self.lights = {
            "L1": {"id": "L1", "owner": {"rid": "D1"}, "metadata": {"name": "Play left"}, "on": {"on": True},
                   "dimming": {"brightness": 44.0}, "color": {**xy, "gamut_type": "C"}, "color_temperature": {"mirek": None}},
            "L2": {"id": "L2", "owner": {"rid": "D2"}, "metadata": {"name": "Signe"}, "on": {"on": False},
                   "dimming": {"brightness": 70.0}, "color": xy, "color_temperature": {"mirek": 366},
                   "gradient": {"points": [], "points_capable": 5}},
            "L3": {"id": "L3", "owner": {"rid": "D3"}, "metadata": {"name": "Hall"}, "on": {"on": True},
                   "dimming": {"brightness": 10.0}, "color_temperature": {"mirek": 300}}}
        self.channels_of = {"E1": 1, "E2": 3}
        self.cert = cert or certificate()
        super().__init__(self.cert)

    def asked(self, method, path, headers, body, handler):
        if path == "/api/0/config":
            return 200, {"bridgeid": "0017885A1B2C3D4E", "modelid": "BSB002", "name": "Hue Bridge"}
        if path == "/api" and method == "POST":
            assert body["generateclientkey"] is True and "#" in body["devicetype"]
            if not self.button:
                return 200, [{"error": {"type": 101, "address": "", "description": "link button not pressed"}}]
            self.keys.add("user-key")
            return 200, [{"success": {"username": "user-key", "clientkey": self.client_key.hex().upper()}}]
        if headers.get("hue-application-key") not in self.keys:
            return 403, None
        if path == "/auth/v1":
            return 200, None, {"hue-application-id": self.app}
        if path == "/eventstream/clip/v2":
            return self._stream(handler)
        what, _s, rid = path.removeprefix("/clip/v2/resource/").partition("/")
        return getattr(self, "_" + what)(method, rid, body)

    def _stream(self, handler) -> None:
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        handler.wfile.write(b": hi\n\n")
        sent = 0
        try:
            while self.alive:
                for e in self.events[sent:]:
                    handler.wfile.write(b"id: 1:0\ndata: " + json.dumps(e).encode() + b"\n\n")
                    sent += 1
                handler.wfile.flush()
                time.sleep(0.02)
        except OSError:
            pass
        handler.close_connection = True

    def _light(self, method, rid, body):
        if method == "GET":
            rows = [self.lights[rid]] if rid in self.lights else [] if rid else list(self.lights.values())
            return (200, {"errors": [], "data": rows}) if rows else (404, {"errors": []})
        self.puts.append((time.monotonic(), rid, body))
        if rid not in self.busy_lamps:                           # while live, lamps ignore everything else
            lamp = self.lights[rid]
            if "color" in body:
                assert "color" in lamp, "this lamp has no colors"
                lamp.pop("shown_gradient", None)
            if "gradient" in body:
                assert 2 <= len(body["gradient"]["points"]) <= lamp["gradient"]["points_capable"]
                lamp["shown_gradient"] = body["gradient"]["points"]
            for k in ("on", "dimming", "color", "color_temperature"):
                if k in body:
                    lamp[k] = {**lamp.get(k, {}), **body[k]}
        return 200, {"errors": [], "data": [{"rid": rid, "rtype": "light"}]}

    def _entertainment(self, method, rid, body):
        def parts(n):
            return {"max_segments": n, "segments": [{"start": k, "length": 1} for k in range(n)]}
        return 200, {"data": [{"id": "E1", "owner": {"rid": "D1"}, "renderer": True, "segments": parts(1)},
                              {"id": "E2", "owner": {"rid": "D2"}, "renderer": True, "segments": parts(3)},
                              {"id": "EB", "owner": {"rid": "DB"}, "renderer": False}]}

    def _room(self, method, rid, body):
        return 200, {"data": [{"metadata": {"name": "Living room"}, "children": [{"rid": "D1"}, {"rid": "D2"}]}]}

    def _device(self, method, rid, body):
        return 200, {"data": [{"id": "D9", "metadata": {"name": "Dimmer switch"}}]}

    def _button(self, method, rid, body):
        return 200, {"data": [{"id": f"B{k}", "owner": {"rid": "D9"}, "metadata": {"control_id": k}} for k in (2, 1, 4, 3)]}

    def _bridge(self, method, rid, body):
        return 200, {"data": [{"id": "x"}]}

    def _entertainment_configuration(self, method, rid, body):
        if method == "GET":
            return 200, {"data": [a for k, a in self.areas.items() if not rid or rid == k]}
        if method == "POST":
            services = body["locations"]["service_locations"]
            assert body["configuration_type"] == "monitor" and all(1 <= len(s["positions"]) <= 2 for s in services)
            self.number += 1
            new, chans = f"1a8d99cc-967b-44f2-9202-43f976c0fa{self.number:02d}", []
            for s in services:
                for k in range(self.channels_of[s["service"]["rid"]]):
                    chans.append({"channel_id": len(chans), "members": [{"service": s["service"], "index": k}]})
            self.areas[new] = {"id": new, "metadata": body["metadata"], "locations": body["locations"], "channels": chans,
                               "status": "inactive"}
            return 200, {"data": [{"rid": new, "rtype": "entertainment_configuration"}]}
        if method == "DELETE":
            return 200, {"data": [{"rid": self.areas.pop(rid)["id"]}]}
        if body["action"] == "start":
            if self.busy:
                return 400, {"errors": [{"description": "another stream is active"}]}
            self.live_on = rid
            inside = {s["service"]["rid"] for s in self.areas[rid]["locations"]["service_locations"]}
            self.busy_lamps = {k: json.dumps(self.lights[k]) for k, e in (("L1", "E1"), ("L2", "E2")) if e in inside}
        elif self.live_on:
            self.lights.update({k: json.loads(v) for k, v in self.busy_lamps.items()})          # they go back to that
            self.live_on, self.busy_lamps = None, {}
        return 200, {"data": [{"rid": rid}]}

    def frames(self) -> list[tuple[float, dict]]:
        """The live pictures: [(time, {channel: (x, y, brightness)})]"""
        out = []
        for at, d in list(self.dtls.got):
            assert d[:9] == b"HueStream" and d[9:11] == b"\x02\x00" and d[12:16] == b"\x00\x00\x01\x00", d[:16]
            assert len(d[16:52].decode("ascii")) == 36 and (len(d) - 52) % 7 == 0
            rows = [struct.unpack_from(">B3H", d, i) for i in range(52, len(d), 7)]
            out.append((at, {r[0]: tuple(v / 65535 for v in r[1:]) for r in rows}))
        return out

    def close(self) -> None:
        self.alive = False
        self.dtls.close()
        self.close_web()


# ---- Home Assistant ------------------------------------------------------------------------------------------------
class FakeHass(Web):
    TOKEN = "a-pretend-token"

    def __init__(self) -> None:
        self.calls = []
        self.states = {
            "light.sofa": {"state": "on", "attributes": {"friendly_name": "Sofa", "supported_color_modes": ["color_temp", "xy"],
                                                         "brightness": 88, "rgb_color": [255, 1, 2]}},
            "light.hall": {"state": "off", "attributes": {"friendly_name": "Hall", "supported_color_modes": ["onoff"]}},
            "switch.tv": {"state": "on", "attributes": {"friendly_name": "TV"}}}
        super().__init__()

    def asked(self, method, path, headers, body, handler):
        if headers.get("Authorization") != "Bearer " + self.TOKEN:
            return 401, {"message": "Unauthorized"}
        if path == "/api/":
            return 200, {"message": "API running."}
        if path == "/api/states":
            return 200, [{"entity_id": k, **v} for k, v in self.states.items()]
        if path.startswith("/api/states/"):
            s = self.states.get(path[12:])
            return (200, {"entity_id": path[12:], **s}) if s else (404, None)
        service = path.removeprefix("/api/services/light/")
        self.calls.append((service, body))
        s = self.states[body["entity_id"]]
        s["state"] = {"turn_on": "on", "turn_off": "off"}[service]
        s["attributes"].update({k: v for k, v in body.items() if k in ("rgb_color", "brightness")})
        return 200, []

    def close(self) -> None:
        self.close_web()


# ---- OpenRGB ---------------------------------------------------------------------------------------------------------
def rgb_text(s: str) -> bytes:
    return struct.pack("<H", len(s) + 1) + s.encode() + b"\0"


Zone = namedtuple("Zone", "name count grid")


class FakeOpenRgb(Tcp):
    """Its own newest protocol is 4; it describes devices in the version it is asked for."""

    def __init__(self) -> None:
        self.devices = [("Fan", 3, [Zone("Ring", 4, None)]), ("Fan", 3, [Zone("Ring", 4, None)]),
                        ("Board", 5, [Zone("Keys", 5, (2, 3, (0, 1, 2, 3, 0xFFFFFFFF, 4))), Zone("Bar", 2, None)])]
        self.colors, self.custom, self.names = {}, set(), []
        super().__init__()

    @property
    def port(self) -> int:
        return self.tcp_port

    def data(self, i: int, version: int) -> bytes:
        assert version == 3
        name, kind, zones = self.devices[i]
        out = struct.pack("<i", kind) + rgb_text(name) + rgb_text("Maker")
        out += b"".join(map(rgb_text, ("what it is", "1.0", "", "HID: 1"))) + struct.pack("<Hi", 2, 0)
        for mode in ("Direct", "Wave"):
            # value, flags, speed min + max, brightness min + max, colors min + max, speed, brightness, direction, color mode
            out += rgb_text(mode) + struct.pack("<i11I", 0, 32, 0, 100, 0, 4, 1, 2, 50, 4, 0, 1)
            out += struct.pack("<H2I", 2, 255, 99)
        out += struct.pack("<H", len(zones))
        for z in zones:
            out += rgb_text(z.name) + struct.pack("<i3I", 2 if z.grid else 1, z.count, z.count, z.count)
            if z.grid:
                h, w, cells = z.grid
                out += struct.pack("<H2I", 8 + 4 * w * h, h, w) + struct.pack(f"<{w * h}I", *cells)
            else:
                out += struct.pack("<H", 0)
        n = sum(z.count for z in zones)
        out += struct.pack("<H", n) + b"".join(rgb_text(f"LED {k}") + struct.pack("<I", k) for k in range(n))
        out += struct.pack("<H", n) + bytes(4 * n)
        return struct.pack("<I", len(out) + 4) + out

    def serve(self, c) -> None:
        def exactly(n):
            b = b""
            while len(b) < n:
                part = c.recv(n - len(b))
                if not part:
                    raise OSError
                b += part
            return b
        while True:
            head = exactly(16)
            assert head[:4] == b"ORGB"
            dev, kind, size = struct.unpack("<3I", head[4:])
            body = exactly(size)

            def answer(data):
                c.sendall(b"ORGB" + struct.pack("<3I", dev, kind, len(data)) + data)
            if kind == 50:
                self.names.append(body)
            elif kind == 40:
                answer(struct.pack("<I", 4))
            elif kind == 0:
                answer(struct.pack("<I", len(self.devices)))
            elif kind == 1:
                answer(self.data(dev, struct.unpack("<I", body)[0]))
            elif kind == 1100:
                self.custom.add(dev)
            elif kind == 1050:
                total, n = struct.unpack_from("<IH", body)
                assert total == len(body) == 6 + 4 * n and dev in self.custom
                self.colors[dev] = [tuple(body[6 + 4 * k:9 + 4 * k]) for k in range(n)]

    def list_changed(self) -> None:
        for c in self.connections:
            try:
                c.sendall(b"ORGB" + struct.pack("<3I", 0, 100, 0))
            except OSError:
                pass

    def close(self) -> None:
        self.close_tcp()
