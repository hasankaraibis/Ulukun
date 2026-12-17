"""Pretend lights for test_lights.py. Each one listens on this PC only (127.0.0.1) and understands the real messages,
decoded here from the published descriptions and not with Ulukun's own code. Hue and friends: fake_hubs.py."""
from __future__ import annotations

import base64
import json
import socket
import ssl
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ME = "127.0.0.1"


class Udp:
    """Calls self.heard(data, sender) for every packet."""

    def __init__(self, port: int = 0, heard=None) -> None:
        if heard:
            self.heard = heard
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((ME, port))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.alive, self._run, self.wrong = True, True, []
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self) -> None:
        while self._run:
            try:
                data, frm = self.sock.recvfrom(65535)
            except (TimeoutError, ConnectionError):
                continue
            except OSError:
                return
            if self.alive:
                try:
                    self.heard(data, frm)
                except Exception as e:                           # noqa: BLE001  (shown by the test)
                    self.wrong.append(f"{type(e).__name__}: {e} in {data[:40].hex()}")

    def heard(self, data, frm) -> None:
        raise NotImplementedError

    def close(self) -> None:
        self._run = False
        self.thread.join(1)
        self.sock.close()


class Web:
    """Calls self.asked(method, path, headers, body, handler) -> (status, answer) for every web request."""

    def __init__(self, certificate: tuple[str, str] | None = None) -> None:
        me = self
        self.alive, self.requests, self.web_wrong = True, [], []

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a): ...

            def work(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if not me.alive:
                    self.close_connection = True
                    return self.connection.close()
                me.requests.append((time.monotonic(), self.command, self.path))
                try:
                    out = me.asked(self.command, self.path, self.headers, json.loads(body) if body else None, self)
                except Exception as e:                           # noqa: BLE001
                    me.web_wrong.append(f"{type(e).__name__}: {e} for {self.command} {self.path}")
                    out = 500, None
                if out is None:
                    return None
                status, answer, *more = out
                text = json.dumps(answer).encode() if answer is not None else b""
                self.send_response(status)
                for k, v in (more[0] if more else {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(text)))
                self.end_headers()
                self.wfile.write(text)
            do_GET = do_PUT = do_POST = do_DELETE = work

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request, client_address): ...

        self.server = Server((ME, 0), Handler)
        if certificate:
            c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            c.load_cert_chain(*certificate)
            self.server.socket = c.wrap_socket(self.server.socket, server_side=True)
        self.web_port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()

    def asked(self, method, path, headers, body, handler):
        raise NotImplementedError

    def close_web(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class Tcp:
    """Calls self.serve(connection) in its own thread for every connection."""

    def __init__(self) -> None:
        self.tcp = socket.create_server((ME, 0))
        self.tcp_port = self.tcp.getsockname()[1]
        self.tcp_alive, self.tcp_wrong, self.connections = True, [], []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                c, _a = self.tcp.accept()
            except OSError:
                return
            if not self.tcp_alive:
                c.close()
                continue
            self.connections.append(c)
            threading.Thread(target=self._guarded, args=(c,), daemon=True).start()

    def _guarded(self, c) -> None:
        try:
            self.serve(c)
        except OSError:
            pass
        except Exception as e:                                   # noqa: BLE001
            self.tcp_wrong.append(f"{type(e).__name__}: {e}")

    def serve(self, c) -> None:
        raise NotImplementedError

    def close_tcp(self) -> None:
        self.tcp.close()
        for c in self.connections:
            c.close()


# ---- lights that announce themselves -------------------------------------------------------------------------
def dns_name(text: str) -> bytes:
    return b"".join(bytes([len(p.encode())]) + p.encode() for p in text.split(".")) + b"\0"


class Announcer(Udp):
    """Answers mDNS questions: services = {"_wled._tcp.local": [(name, port, {txt})]}"""

    def __init__(self, services: dict) -> None:
        self.services = services
        super().__init__()

    def heard(self, data, frm) -> None:
        for service, rows in self.services.items():
            if dns_name(service) not in data:
                continue
            for name, port, txt in rows:
                full = bytes([len(name)]) + name.encode() + b"\xc0\x0c"                   # points back to the question
                host = dns_name(name.replace(" ", "-") + ".local")
                info = b"".join(bytes([len(t)]) + t for t in (f"{k}={v}".encode() for k, v in txt.items()))

                def row(owner, kind, value):
                    return owner + struct.pack(">HHIH", kind, 1, 120, len(value)) + value
                self.sock.sendto(
                    struct.pack(">6H", 0, 0x8400, 1, 1, 0, 3) + dns_name(service) + struct.pack(">2H", 12, 1)
                    + row(b"\xc0\x0c", 12, full) + row(full, 33, struct.pack(">3H", 0, 0, port) + host)
                    + row(full, 16, info or b"\0") + row(host, 1, socket.inet_aton(ME)), frm)


# ---- WLED --------------------------------------------------------------------------------------------------------
class FakeWled(Web, Udp):
    def __init__(self, count: int = 60, matrix=None) -> None:
        Web.__init__(self)
        self.count, self.matrix = count, matrix
        self.state = {"on": True, "bri": 90, "seg": []}
        self.leds, self.packets = [(0, 0, 0)] * count, []
        Udp.__init__(self)

    def asked(self, method, path, headers, body, handler):
        if path == "/json/info":
            leds = {"count": self.count, **({"matrix": self.matrix} if self.matrix else {})}
            return 200, {"name": "Desk", "mac": "a1b2c3d4e5f6", "udpport": self.port, "leds": leds}
        if path == "/json/state" and method == "POST":
            self.state.update({k: v for k, v in body.items() if k in ("on", "bri")})
            return 200, {"success": True}
        return (200, self.state) if path == "/json/state" else (404, None)

    def heard(self, d, frm) -> None:
        assert d[0] == 4 and d[1] >= 1 and (len(d) - 4) % 3 == 0 and len(d) <= 1472, "not DNRGB"
        self.packets.append(time.monotonic())
        first = d[2] << 8 | d[3]
        for k in range((len(d) - 4) // 3):
            self.leds[first + k] = tuple(d[4 + 3 * k:7 + 3 * k])

    def close(self) -> None:
        Udp.close(self)
        self.close_web()


# ---- LIFX --------------------------------------------------------------------------------------------------------
class FakeLifx(Udp):
    MAC = bytes.fromhex("d073d5001122")

    def __init__(self, zones: int = 1, tiles=None) -> None:
        self.zones, self.tiles = zones, tiles
        self.hsbk, self.power, self.messages = (1000, 2000, 30000, 3500), 65535, []
        self.zone_colors, self.buffer = [None] * zones, {}
        super().__init__()

    def heard(self, d, frm) -> None:
        size, proto, source = struct.unpack_from("<HHI", d)
        assert size == len(d) and proto & 0xFFF == 1024 and proto & 0x1000
        tagged, target, kind = bool(proto & 0x2000), d[8:16], struct.unpack_from("<H", d, 32)[0]
        assert tagged == (target == bytes(8)) and (tagged or target == self.MAC + b"\0\0")
        body = d[36:]

        def answer(kind, body):
            self.sock.sendto(struct.pack("<HHI8s6xBB8xHH", 36 + len(body), 0x1400, source, self.MAC + b"\0\0", 0, d[23], kind, 0)
                             + body, frm)
        if kind == 2:
            answer(3, struct.pack("<BI", 1, self.port))
        elif kind == 101:
            answer(107, struct.pack("<4HhH32sQ", *self.hsbk, 0, self.power, "Höhle".encode(), 0))
        elif kind == 511 and self.zones > 1:
            answer(512, struct.pack("<HHB", self.zones, 0, min(82, self.zones)) + bytes(82 * 8))
        elif kind == 701 and self.tiles:
            rows = b"".join(struct.pack("<8x2f2B", x, y, w, h).ljust(55, b"\0") for x, y, w, h in self.tiles)
            answer(702, b"\0" + rows.ljust(880, b"\0") + bytes([len(self.tiles)]))
        elif kind in (117, 102, 510, 715):
            self.messages.append((time.monotonic(), kind))
            if kind == 117:
                self.power = struct.unpack("<HI", body)[0]
            elif kind == 102:
                assert len(body) == 13
                self.hsbk = struct.unpack_from("<4H", body, 1)
            elif kind == 510:
                assert len(body) == 4 + 1 + 2 + 1 + 82 * 8
                _ms, _apply, first, n = struct.unpack_from("<IBHB", body)
                for k in range(n):
                    self.zone_colors[first + k] = struct.unpack_from("<4H", body, 8 + 8 * k)
            else:
                assert len(body) == 522
                tile, length, _fb, x, y, w, _ms = struct.unpack_from("<6BI", body)
                assert length == 1 and x == 0 and w == self.tiles[tile][2]
                for k in range(min(64, (self.tiles[tile][3] - y) * w)):
                    self.buffer[tile, k % w, y + k // w] = struct.unpack_from("<4H", body, 10 + 8 * k)


# ---- WiZ, Yeelight, Govee ---------------------------------------------------------------------------------------
class FakeWiz(Udp):
    def __init__(self, key: str = "") -> None:
        self.pilot = {"state": True, "sceneId": 0, "temp": 2700, "dimming": 42}
        self.key, self.count = key, 0
        super().__init__()

    def heard(self, d, frm) -> None:
        m = json.loads(d)
        answer = {"method": m["method"], "env": "pro"}
        if m["method"] == "registration":
            p = m["params"]
            assert p["register"] is False and {"phoneIp", "phoneMac"} <= set(p), "would send us its state every few seconds"
            answer["result"] = {"mac": "a8bb50a4f94d", "success": True}
        elif m["method"] == "getSystemConfig":
            answer["result"] = {"mac": "a8bb50a4f94d", "moduleName": "ESP01_SHRGB1C_31", "fwVersion": "1.35.0"}
        elif m["method"] == "getPilot":
            answer["result"] = {"mac": "a8bb50a4f94d", "rssi": -60, **self.pilot}
        else:
            self.count += 1
            if self.key and not self._signed(m):
                answer["error"] = {"code": -32602, "message": "Invalid params"}
            else:
                p = {k: v for k, v in m["params"].items() if k != "sigTs"}
                assert 10 <= p.get("dimming", 10) <= 100
                self.pilot = {"state": False} if p.get("state") is False else {**p, "state": True}
                answer["result"] = {"success": True}
        self.sock.sendto(json.dumps(answer).encode(), frm)

    def _signed(self, m) -> bool:
        import hashlib
        import hmac
        text = json.dumps(m["params"], separators=(",", ":")).encode()
        want = base64.b64encode(hmac.new(bytes.fromhex(self.key), text, hashlib.sha256).digest()).decode()
        return m.get("env") == "pro" and m.get("hmac") == want and abs(m["params"].get("sigTs", 0) - time.time()) < 60


class FakeYeelight(Udp, Tcp):
    """music=False: like a PC whose firewall doesn't let the lamp connect back."""

    def __init__(self, music: bool = True) -> None:
        self.music, self.calls = music, []
        self.state = {"power": "on", "bright": "55", "color_mode": "2", "rgb": "16711680", "ct": "3500"}
        Tcp.__init__(self)
        Udp.__init__(self)

    def heard(self, d, frm) -> None:
        assert d.startswith(b"M-SEARCH * HTTP/1.1\r\n") and b"ST: wifi_bulb" in d
        self.sock.sendto((f"HTTP/1.1 200 OK\r\nCache-Control: max-age=3600\r\nLocation: yeelight://{ME}:{self.tcp_port}\r\n"
                          "id: 0x00000000080394a3\r\nmodel: color\r\nsupport: get_prop set_power set_rgb set_scene set_music\r\n"
                          "name: \r\n").encode(), frm)

    def serve(self, c, answers: bool = True) -> None:
        text = b""
        while part := c.recv(4096):
            text += part
            *lines, text = text.split(b"\r\n")
            for line in lines:
                self._do(json.loads(line), c, answers)

    def _do(self, m, c, answers) -> None:
        p = m["params"]
        self.calls.append((time.monotonic(), m["method"], p))
        if m["method"] == "get_prop":
            c.sendall(b'{"method":"props","params":{"bright":"55"}}\r\n')               # reports come in between
            c.sendall(json.dumps({"id": m["id"], "result": [self.state.get(k, "") for k in p]}).encode() + b"\r\n")
            return
        if m["method"] == "set_music" and self.music:
            out = socket.create_connection((p[1], p[2]), 2)
            self.connections.append(out)
            threading.Thread(target=self._quiet, args=(out,), daemon=True).start()
        elif m["method"] == "set_power":
            self.state["power"] = p[0]
        elif m["method"] == "set_scene":
            assert 1 <= p[2] <= 100
            self.state.update(power="on", bright=str(p[2]), color_mode="1" if p[0] == "color" else "2")
            self.state["rgb" if p[0] == "color" else "ct"] = str(p[1])
        if answers:
            c.sendall(json.dumps({"id": m["id"], "result": ["ok"]}).encode() + b"\r\n")

    def _quiet(self, c) -> None:
        try:
            self.serve(c, answers=False)
        except OSError:
            pass

    def close(self) -> None:
        self.close_tcp()
        Udp.close(self)


class FakeGovee(Udp):
    """Answers always go to one port (really 4002)."""

    def __init__(self, answer_port: int) -> None:
        self.answer_port = answer_port
        self.state = {"onOff": 1, "brightness": 33, "color": {"r": 1, "g": 2, "b": 3}, "colorTemInKelvin": 0}
        self.live, self.sections = False, []
        super().__init__()

    def heard(self, d, frm) -> None:
        m = json.loads(d)["msg"]
        cmd, data = m["cmd"], m["data"]
        if cmd == "scan":
            self._say("scan", {"ip": ME, "device": "1F:80:C5:32:32:36:72:4E", "sku": "H618A"})
        elif cmd == "devStatus":
            self._say("devStatus", self.state)
        elif cmd == "turn":
            self.state["onOff"] = data["value"]
        elif cmd == "brightness":
            assert 1 <= data["value"] <= 100
            self.state["brightness"] = data["value"]
        elif cmd == "colorwc":
            self.state.update(color=data["color"], colorTemInKelvin=data["colorTemInKelvin"])
        elif cmd == "razer":
            b = base64.b64decode(data["pt"])
            x = 0
            for v in b[:-1]:
                x ^= v
            assert x == b[-1] and b[0] == 0xBB and (b[1] << 8 | b[2]) == len(b) - 5, b.hex()
            if b[3] == 0xB1:
                self.live = bool(b[4])
            else:
                assert b[3] == 0xB0 and self.live and len(b) == 7 + 3 * b[5]
                self.sections = [tuple(b[6 + 3 * k:9 + 3 * k]) for k in range(b[5])]

    def _say(self, cmd, data) -> None:
        self.sock.sendto(json.dumps({"msg": {"cmd": cmd, "data": data}}).encode(), (ME, self.answer_port))


# ---- Nanoleaf, Twinkly, Magic Home, Elgato ------------------------------------------------------------------------
class FakeNanoleaf(Web, Udp):
    TOKEN = "pretendkey"

    def __init__(self, model: str = "NL42") -> None:
        Web.__init__(self)
        self.model, self.open, self.live = model, False, False
        self.on, self.bright, self.effect, self.colors = False, 35, "Northern Lights", {}
        self.layout = [{"panelId": 300, "x": 0, "y": 100, "shapeType": 7}, {"panelId": 41, "x": 100, "y": 100, "shapeType": 7},
                       {"panelId": 7, "x": 100, "y": 0, "shapeType": 7}, {"panelId": 0, "x": 50, "y": 50, "shapeType": 12}]
        if model == "NL22":
            self.layout = [{"panelId": i, "x": 10 * i, "y": 0, "shapeType": 0} for i in (9, 3)]
        Udp.__init__(self)

    def asked(self, method, path, headers, body, handler):
        if path == "/api/v1/new":
            return (200, {"auth_token": self.TOKEN}) if self.open else (403, None)
        if not path.startswith(f"/api/v1/{self.TOKEN}"):
            return 401, None
        what = path[len(f"/api/v1/{self.TOKEN}"):]
        if method == "GET":
            return 200, {"name": "Shapes 1234", "model": self.model,
                         "state": {"on": {"value": self.on}, "brightness": {"value": self.bright}},
                         "effects": {"select": self.effect}, "panelLayout": {"layout": {"positionData": self.layout}}}
        if what == "/state":
            self.on = body.get("on", {}).get("value", self.on)
            self.bright = body.get("brightness", {}).get("value", self.bright)
        elif what == "/effects" and "select" in body:
            self.effect, self.live = body["select"], False
        elif what == "/effects":
            w = body["write"]
            assert w["command"] == "display" and w["animType"] == "extControl"
            self.live, self.version = True, w["extControlVersion"]
            if self.version == "v1":
                return 200, {"streamControlIpAddr": ME, "streamControlPort": self.port, "streamControlProtocol": "udp"}
        return 204, None

    def heard(self, d, frm) -> None:
        if not self.live:
            return
        if self.version == "v1":
            assert len(d) == 1 + 7 * d[0]
            self.colors = {d[1 + 7 * k]: tuple(d[3 + 7 * k:6 + 7 * k]) for k in range(d[0])}
        else:
            n, = struct.unpack_from(">H", d)
            assert len(d) == 2 + 8 * n
            rows = [struct.unpack_from(">H4BH", d, 2 + 8 * k) for k in range(n)]
            self.colors = {r[0]: r[1:4] for r in rows}

    def close(self) -> None:
        Udp.close(self)
        self.close_web()


class FakeTwinkly(Web, Udp):
    def __init__(self, count: int = 400, white: bool = False, photographed: bool = False, first: bool = False) -> None:
        Web.__init__(self)
        self.count, self.size, self.photographed, self.first = count, 4 if white else 3, photographed, first
        self.mode, self.token, self.good, self.parts, self.frame = "movie", b"", False, {}, b""
        self.ears = Udp(heard=self.searched)
        Udp.__init__(self)

    def searched(self, d, frm) -> None:
        if d == b"\x01discover":
            self.ears.sock.sendto(bytes((1, 0, 0, 127)) + b"OKTwinkly_33AAFF\0", frm)

    def asked(self, method, path, headers, body, handler):
        p = path.removeprefix("/xled/v1")
        if p == "/gestalt":
            return 200, {"number_of_led": self.count, "bytes_per_led": self.size,
                         "led_profile": "RGBW" if self.size == 4 else "RGB", "device_name": "Tree", "code": 1000,
                         **({} if self.first else {"fw_family": "G"})}
        if p == "/login":
            assert len(base64.b64decode(body["challenge"])) == 32
            self.token, self.good = b"\x11\x22\x33\x44\x55\x66\x77\x88", False
            return 200, {"authentication_token": base64.b64encode(self.token).decode(), "challenge-response": "abc", "code": 1000}
        if headers.get("X-Auth-Token") != base64.b64encode(self.token).decode():
            return 401, None
        if p == "/verify":
            self.good = body["challenge-response"] == "abc"
        elif not self.good:
            return 401, None
        elif p == "/led/mode":
            if method == "GET":
                return 200, {"mode": self.mode, "code": 1000}
            self.mode = body["mode"]
        elif p == "/led/layout/full":
            rows = [{"x": (k % 20) / 10 - 1, "y": k // 20 / 20, "z": 0} for k in range(self.count)]
            return 200, {"source": "2d" if self.photographed else "linear", "coordinates": rows, "code": 1000}
        return 200, {"code": 1000}

    def heard(self, d, frm) -> None:
        if self.first:
            assert d[0] == 1 and d[1:9] == self.token and d[9] == self.count and len(d) == 10 + self.count * self.size
            self.frame = d[10:] if self.mode == "rt" else self.frame
            return
        assert d[0] == 3 and d[1:9] == self.token and d[9:11] == b"\0\0" and len(d) <= 912
        if self.mode != "rt":
            return
        self.parts[d[11]] = d[12:]
        whole = b"".join(self.parts[k] for k in sorted(self.parts))
        if len(whole) == self.count * self.size:
            self.frame, self.parts = whole, {}

    def led(self, i: int) -> tuple:
        return tuple(self.frame[i * self.size:(i + 1) * self.size])

    def close(self) -> None:
        self.ears.close()
        Udp.close(self)
        self.close_web()


class FakeMagicHome(Udp, Tcp):
    def __init__(self, model: int = 0x33) -> None:
        self.model, self.on, self.rgb, self.stored = model, False, (9, 8, 7), 0
        Tcp.__init__(self)
        Udp.__init__(self)

    def heard(self, d, frm) -> None:
        if d == b"HF-A11ASSISTHREAD":
            self.sock.sendto(f"{ME},ACCF23ABCDEF,AK001-ZJ2148".encode(), frm)

    def serve(self, c) -> None:
        box = b""
        while part := c.recv(1024):
            box += part
            while (n := self._one(box, c)) > 0:
                box = box[n:]

    def _one(self, b: bytes, c) -> int:
        """Handle the message at the start of b; returns its length (0 = not complete)."""
        old = self.model == 1
        if not b:
            return 0
        if b[0] == 0xB0:                                          # the envelope
            if len(b) < 10 or len(b) < 11 + (b[8] << 8 | b[9]):
                return 0
            size = b[8] << 8 | b[9]
            assert b[:7] == bytes((0xB0, 0xB1, 0xB2, 0xB3, 0, 1, 1)) and sum(b[:10 + size]) & 255 == b[10 + size]
            assert self.model in (0xA3, 0xA4, 0xA6, 0xA7)
            self._one(b[10:10 + size], c)
            return 11 + size
        size = {0x81: 4, 0xEF: 3, 0xCC: 3, 0x56: 5, 0x71: 4, 0x31: 8, 0x41: 8}[b[0]]
        if b[0] in (0x31, 0x41):
            size = 13 if self.model in (0xA2, 0xA3) else 9 if self.model in (0x25, 0x35, 0x07) else 8
        if len(b) < size:
            return 0
        m = b[:size]
        if old and b[0] == 0x81:                                  # the first generation doesn't know this question
            return size
        if b[0] in (0x81, 0x71, 0x31, 0x41):
            assert sum(m[:-1]) & 255 == m[-1] and not old, m.hex()
        if b[0] == 0x81:
            answer = bytes((0x81, self.model, 0x23 if self.on else 0x24, 0x61, 0, 0, *self.rgb, 0, 9, 0, 0xF0))
            c.sendall(answer + bytes([sum(answer) & 255]))
        elif b[0] == 0xEF and old:
            c.sendall(bytes((0x66, 1, 0x23 if self.on else 0x24, 0x41, 0, 0, *self.rgb, 0, 0x99)))
        elif b[0] in (0x71, 0xCC):
            self.on = m[1] == 0x23
        elif b[0] == 0x56:
            self.rgb = tuple(m[1:4])
        elif b[0] in (0x31, 0x41):
            self.stored += b[0] == 0x31
            self.rgb = tuple(m[2:5]) if size == 13 else tuple(m[1:4])
        return size

    def close(self) -> None:
        self.close_tcp()
        Udp.close(self)


class FakeElgato(Web):
    def __init__(self, strip: bool = False) -> None:
        super().__init__()
        self.light = {"on": 1, "brightness": 20, **({"hue": 1.0, "saturation": 2.0} if strip else {"temperature": 213})}

    def asked(self, method, path, headers, body, handler):
        if path == "/elgato/accessory-info":
            return 200, {"productName": "Elgato Key Light", "displayName": "Left", "serialNumber": "CN1"}
        if method == "PUT":
            assert body["numberOfLights"] == 1
            self.light.update(body["lights"][0])
        return 200, {"numberOfLights": 1, "lights": [self.light]}

    def close(self) -> None:
        self.close_web()
