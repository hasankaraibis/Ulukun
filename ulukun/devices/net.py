"""Finding and reaching lights in the home network. Nothing here goes to the internet."""
from __future__ import annotations

import http.client
import json
import logging
import select
import socket
import ssl
import struct
import time
from dataclasses import dataclass, field
from typing import NamedTuple

log = logging.getLogger("ulukun.net")

MDNS = ("224.0.0.251", 5353)
EVERYONE = "255.255.255.255"
WEB_PORT = 80
MAX_ANSWER = 4 * 1024 * 1024


class Probe(NamedTuple):
    """A message that makes lights of one kind answer."""
    data: bytes
    address: str
    port: int
    bind: int = 0              # lights of this kind answer to a fixed port of ours


@dataclass
class Service:
    """A light that announces itself in the network (mDNS)."""
    type: str                  # "_wled._tcp.local"
    name: str                  # its own name, without the type
    ip: str
    port: int = 0
    txt: dict = field(default_factory=dict)


def my_addresses() -> list[str]:
    """This PC's addresses in its networks."""
    out: list[str] = []
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            a = info[4][0]
            if a not in out and not a.startswith("127."):
                out.append(a)
    except OSError:
        pass
    return out


def udp(address: str = "", port: int = 0) -> socket.socket:
    """A socket that can also send to everyone in the network of `address`."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 4)
        if address:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
        s.bind((address, port))
    except OSError:
        s.close()
        raise
    return s


def ask(ip: str, port: int, data: bytes, ok=None, timeout: float = 0.6, tries: int = 3) -> bytes:
    """Send a UDP question and return the answer. Wi-Fi loses packets, so it is asked up to `tries` times."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((ip, port))                                    # answers from anyone else are ignored
        for _ in range(tries):
            s.send(data)
            end = time.monotonic() + timeout
            while (left := end - time.monotonic()) > 0:
                s.settimeout(left)
                try:
                    answer = s.recv(65535)
                except TimeoutError:
                    break
                except ConnectionError:                          # "nobody listens on that port"
                    time.sleep(min(0.2, max(0.0, end - time.monotonic())))
                    continue
                if ok is None or ok(answer):
                    return answer
    raise OSError("It doesn't answer. Is it switched on and in the same network as this PC?")


# ---- names in the network (mDNS) ------------------------------------------------------------------------
def question(service: str) -> bytes:
    name = b"".join(bytes([len(p)]) + p.encode() for p in service.split(".")) + b"\0"
    return struct.pack(">6H", 0, 0, 1, 0, 0, 0) + name + struct.pack(">2H", 12, 0x8001)


def _name(d: bytes, i: int) -> tuple[str, int]:
    parts, end, jumps = [], None, 0
    while d[i]:
        if d[i] & 0xC0 == 0xC0:
            end = i + 2 if end is None else end
            i, jumps = ((d[i] & 0x3F) << 8) | d[i + 1], jumps + 1
            if jumps > 20:
                raise ValueError("names point at each other")
            continue
        parts.append(d[i + 1:i + 1 + d[i]].decode("utf-8", "replace"))
        i += d[i] + 1
    return ".".join(parts), i + 1 if end is None else end


def read_services(d: bytes, ip: str) -> list[Service]:
    """The services in an mDNS answer. Anything malformed is ignored."""
    ptr, srv, txt, a = [], {}, {}, {}
    try:
        counts = struct.unpack_from(">6H", d)
        i = 12
        for _ in range(counts[2]):
            i = _name(d, i)[1] + 4
        for _ in range(counts[3] + counts[4] + counts[5]):
            name, i = _name(d, i)
            kind, _cls, _ttl, size = struct.unpack_from(">HHIH", d, i)
            i += 10
            if kind == 12:
                ptr.append((name, _name(d, i)[0]))
            elif kind == 33:
                srv[name.casefold()] = (struct.unpack_from(">3H", d, i)[2], _name(d, i + 6)[0].casefold())
            elif kind == 16:
                j, rows = i, {}
                while j < i + size:
                    k, _eq, v = d[j + 1:j + 1 + d[j]].decode("utf-8", "replace").partition("=")
                    rows[k.casefold()] = v
                    j += d[j] + 1
                txt[name.casefold()] = rows
            elif kind == 1:
                a[name.casefold()] = socket.inet_ntoa(d[i:i + 4])
            i += size
    except (IndexError, ValueError, struct.error, OSError):
        pass                                                     # keep what was readable
    out = []
    for kind, full in ptr:
        port, host = srv.get(full.casefold(), (0, ""))
        short = full[:-len(kind) - 1] if full.casefold().endswith("." + kind.casefold()) else full
        out.append(Service(kind.casefold(), short, a.get(host, ip), port, txt.get(full.casefold(), {})))
    return out


# ---- searching -----------------------------------------------------------------------------------------
def search(families, found, seconds: float = 6.0, stop=None) -> None:
    """Ask the whole network once for all these families; found(Found) for every light, as soon as it answers."""
    plans = []                                                   # (socket, [(data, address, port)])
    services = [m.SERVICE for m in families if getattr(m, "SERVICE", "")]
    probes = [p for m in families for p in (m.probes() if hasattr(m, "probes") else [])]
    mine = my_addresses()
    if not [a for a in mine if not a.startswith("169.254.")]:           # 169.254: Windows' "no network" address
        raise OSError("This PC isn't connected to a network (Wi-Fi or cable), so Wi-Fi lights can't be found.")
    for own in mine:
        todo = [(question(s), *MDNS) for s in services] + [(p.data, p.address, p.port) for p in probes if not p.bind]
        try:
            plans.append((udp(own), todo))
        except OSError as e:
            log.info("can't search from %s: %s", own, e)
        for p in probes:
            if p.bind:
                try:
                    plans.append((udp(own, p.bind), [(p.data, p.address, p.port)]))
                except OSError as e:                             # another program uses that port
                    log.info("port %d is taken: %s", p.bind, e)
    seen = set()
    start = time.monotonic()
    rounds = [0.0, 1.0, 2.5]                                     # Wi-Fi loses packets: ask more than once
    try:
        while time.monotonic() - start < seconds and plans and not (stop and stop.is_set()):
            if rounds and time.monotonic() - start >= rounds[0]:
                rounds.pop(0)
                for s, todo in plans:
                    for data, address, port in todo:
                        try:
                            s.sendto(data, (address, port))
                        except OSError:
                            pass
            ready, _w, _x = select.select([s for s, _t in plans], [], [], 0.1)
            for s in ready:
                try:
                    data, (ip, port) = s.recvfrom(65535)
                except OSError:
                    continue
                for f in _understand(families, data, ip, port):
                    if f.id not in seen:
                        seen.add(f.id)
                        found(f)
    finally:
        for s, _t in plans:
            s.close()


def _understand(families, data: bytes, ip: str, port: int) -> list:
    out = []
    services = read_services(data, ip) if port == MDNS[1] else []
    for m in families:
        try:
            hits = [m.announced(s) for s in services if s.type == getattr(m, "SERVICE", "")]
            if not services and hasattr(m, "reply"):
                hits.append(m.reply(data, ip))
            out += [f for f in hits if f]
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, struct.error):
            continue                                             # not a message of this kind
    return out


# ---- web requests ----------------------------------------------------------------------------------------
class HttpError(OSError):
    def __init__(self, status: int, text: str) -> None:
        super().__init__(text)
        self.status = status


class Http:
    """A connection to the small web server in a light. Stays open between requests."""

    def __init__(self, ip: str, port: int = 0, headers: dict | None = None, timeout: float = 3.0,
                 context: ssl.SSLContext | None = None, check=None) -> None:
        self.ip, self.port, self.headers, self.timeout, self.context = ip, port or WEB_PORT, headers or {}, timeout, context
        self.check = check                                       # called with the certificate of a new connection
        self._c: http.client.HTTPConnection | None = None

    def _connect(self) -> http.client.HTTPConnection:
        if self.context is None:
            c = http.client.HTTPConnection(self.ip, self.port, timeout=self.timeout)
        else:
            c = http.client.HTTPSConnection(self.ip, self.port, timeout=self.timeout, context=self.context)
        c.connect()
        if self.check:
            try:
                self.check(c.sock.getpeercert(binary_form=True))
            except Exception:
                c.close()
                raise
        return c

    def close(self) -> None:
        c, self._c = self._c, None
        if c:
            c.close()

    def raw(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        """(status, headers, body). A connection the light has closed meanwhile is opened again once."""
        for attempt in (0, 1):
            fresh = self._c is None
            try:
                if fresh:
                    self._c = self._connect()
                self._c.request(method, path, body, {**self.headers, **(headers or {})})
                r = self._c.getresponse()
                return r.status, r.headers, r.read(MAX_ANSWER)
            except (http.client.HTTPException, OSError) as e:
                self.close()
                if fresh or attempt or isinstance(e, TimeoutError):
                    if isinstance(e, TimeoutError):
                        raise OSError("It doesn't answer. Is it switched on and in the same network as this PC?") from e
                    raise OSError(f"No connection to {self.ip}: {e or type(e).__name__}") from e
        raise AssertionError

    def json(self, method: str, path: str, body=None, ok=(200, 201, 202, 204, 207)):
        data = None if body is None else json.dumps(body).encode()
        status, _h, text = self.raw(method, path, data, {"Content-Type": "application/json"} if data else None)
        if status not in ok:
            raise HttpError(status, f"The light answered with error {status}.")
        try:
            return json.loads(text) if text.strip() else {}
        except ValueError:
            return {}
