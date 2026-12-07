"""A strict mock of the Hepta board, for developing clients without one.

    uv run mockboard.py                   http://127.0.0.1:8080/, UDP/OSC on 9000
    uv run mockboard.py --port 8000 --udp-port 9001 --api-password secret
    uv run mockboard.py --check           exit with status 1 if any warning was given

It answers the board's client API (docs/protocol.md) with the board's limits, shows the
seven levels live in the terminal, and warns, loudly, whenever a client does something
that would hurt or annoy the real board:

- more than 2 connections open at once from one client (the board holds 8 in all,
  shared with any open web UI tab);
- HTTP control faster than about once a second (use a UDP/OSC stream for that);
- polling /api/status faster than once a second;
- sending control before checking GET /api says product "Hepta";
- levels in one update adding up to more than the coil limit (they get scaled down);
- a long hold_ms (a client that dies leaves the coil on that long);
- stream frames from an address that wasn't armed, or faster than ~60 frames/s;
- requests that break the board's limits (too big, too slow, malformed).

It is stricter than the board where the board would quietly cope, and it can't see
everything: a reply left unread is buffered by your own computer on localhost, so test
on the real board too before leaving a client running. Python standard library only.
"""

import argparse
import asyncio
import json
import math
import secrets
import struct
import sys
import time

API_VERSION = "0.2"  # the board firmware whose API this follows
N = 7

# ---- the board's limits (docs/protocol.md) -------------------------------------------------
MAX_CONNS = 8  # open connections in all; a newcomer beyond this is closed at once
MAX_KEEPALIVE = 4  # connections beyond this get "Connection: close"
REQUEST_TIMEOUT_S = 5  # first byte to last byte of a request
IDLE_TIMEOUT_S = 15  # a kept-alive connection with no new request is closed
WRITE_TIMEOUT_S = 10  # to take a whole reply
MAX_HEAD = 4096
MAX_BODY = 8192
HOLD_DEFAULT_MS = 10000
HOLD_MIN_MS, HOLD_MAX_MS = 100, 600000
LIMIT = 2  # coils fully on at the same instant; more is time-shared (scaled down)
MAX_ON_S = 600  # thermal backstop: this long at full power ...
COOL_CAP = 0.25  # ... limits a coil to this until it has cooled
STREAM_TIMEOUT_MS = 2000  # stream watchdog
ARM_IDLE_MS = 60000  # an armed address with no packets for this long is forgotten
LOGIN_FAIL_DELAY_S = 1.0

# ---- what a gentle client does (CLAUDE.md): beyond this the mock warns -------------------
CLIENT_MAX_CONNS = 2
CONTROL_PER_S = 1.5  # sustained POST /api/magnets rate that earns a warning
STATUS_MIN_GAP_S = 1.0
HOLD_WARN_MS = 60000
STREAM_MAX_FPS = 60

ENDPOINTS = [
    "GET  /api                   product, version and this list           public",
    "GET  /api/auth              which passwords are required             public",
    "POST /api/login             {username, password} -> {token, role}    public",
    "POST /api/logout                                                     any",
    "GET  /api/status            product, engine + network state          api",
    "GET  /api/magnets           coil levels (requested, effective, hot)  api",
    "POST /api/magnets           {levels: {\"3\": 0.5}} by magnet, or {positions: {\"0\": 0.5}}; hold_ms?   api",
    "POST /api/stop              everything off                           api",
    "GET  /api/stream            streaming counters                       api",
    "POST /api/stream            {ip?, timeout_ms?} arm UDP/OSC from ip   api",
    "POST /api/stream/stop       stop streaming, forget armed addresses   api",
]
IDENTITY = {"product": "Hepta", "maker": "Tactam", "url": "https://tactam.com", "version": API_VERSION, "mock": True}

REASONS = {200: "OK", 204: "No Content", 400: "Bad Request", 401: "Unauthorized", 404: "Not Found",
           405: "Method Not Allowed", 413: "Payload Too Large", 501: "Not Implemented"}
CORS = ("Access-Control-Allow-Origin: *\r\nAccess-Control-Allow-Headers: Authorization, Content-Type\r\n"
        "Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n")


def now_ms():
    return time.monotonic() * 1000


class HTTPError(Exception):
    def __init__(self, status, message=None):
        super().__init__(message or REASONS.get(status, ""))
        self.status, self.message = status, message or REASONS.get(status, "")


# ---- output --------------------------------------------------------------------------------


class Console:
    """Log lines, warnings (each kind at most once per 10 s per client, with a count),
    and a live line of the seven levels when writing to a terminal."""

    def __init__(self, live=True, quiet=False):
        self.live = live and sys.stdout.isatty() and not quiet
        self.quiet = quiet
        self.warnings = {}  # (peer, kind) -> [count, last printed]
        self.total_warnings = 0
        if self.live and sys.platform == "win32":
            import os

            os.system("")  # turn on ANSI escapes in the Windows console

    def _print(self, text):
        if self.quiet:
            return
        if self.live:
            sys.stdout.write("\r\x1b[2K")
        print(text, flush=True)

    def log(self, text):
        self._print(f"{time.strftime('%H:%M:%S')}  {text}")

    def warn(self, peer, kind, text):
        self.total_warnings += 1
        w = self.warnings.setdefault((peer, kind), [0, -1e9])
        w[0] += 1
        t = time.monotonic()
        if t - w[1] >= 10:
            more = f" (x{w[0]})" if w[0] > 1 else ""
            self._print(f"{time.strftime('%H:%M:%S')}  WARNING {peer}: {text}{more}")
            w[1] = t

    def levels(self, eff, running):
        if not self.live:
            return
        bars = "  ".join(f"{i}:{' ▁▂▃▄▅▆▇█'[min(8, math.ceil(v * 8))]}{round(v * 100):3d}%" for i, v in enumerate(eff))
        sys.stdout.write(f"\r\x1b[2K  {bars}   {running or 'idle'}")
        sys.stdout.flush()


# ---- engine: levels, holds, stream, coil limit, thermal ------------------------------------


class Stream:
    def __init__(self):
        self.timeout_ms = STREAM_TIMEOUT_MS
        self.allow = "armed"
        self.armed = {}  # ip -> ms of arming or last packet
        self.levels = [0.0] * N
        self.t_last = None
        self.seq = None
        self.source = None
        self.reset()

    def reset(self):
        self.rx = self.applied = self.stale = self.lost = self.bad = self.rejected = self.timeouts = self.pings = 0
        self.rate = 0.0
        self._rate_n, self._rate_t = 0, now_ms()

    def active(self, t):
        return self.t_last is not None and t - self.t_last < self.timeout_ms

    def allowed(self, ip, t):
        if self.allow == "any":
            return True
        a = self.armed.get(ip)
        if a is None or t - a > ARM_IDLE_MS:
            self.armed.pop(ip, None)
            return False
        return True

    def feed(self, levels, seq, source, t):
        self.rx += 1
        live = self.active(t)
        if seq is not None and self.seq is not None and live and source == self.source:
            d = (seq - self.seq) & 0xFFFF
            if d == 0 or d >= 0x8000:
                self.stale += 1
                return False
            self.lost += d - 1
        self.levels, self.seq, self.source, self.t_last = levels, seq, source, t
        self.applied += 1
        self._rate_n += 1
        if t - self._rate_t >= 1000:
            self.rate = self._rate_n * 1000 / (t - self._rate_t)
            self._rate_n, self._rate_t = 0, t
        return True

    def clear(self):
        self.levels, self.t_last, self.seq = [0.0] * N, None, None

    def stop(self):
        self.clear()
        self.armed = {}
        self.reset()

    def status(self, t):
        live = self.active(t)
        return {"active": live, "source": self.source if live else None,
                "age_ms": round(t - self.t_last) if self.t_last is not None else None, "rate": round(self.rate, 1),
                "rx": self.rx, "applied": self.applied, "stale": self.stale, "lost": self.lost, "bad": self.bad,
                "rejected": self.rejected, "timeouts": self.timeouts, "pings": self.pings,
                "timeout_ms": self.timeout_ms, "allow": self.allow, "armed": list(self.armed)}


class Engine:
    def __init__(self, con, stream_on=True, hold_ms=HOLD_DEFAULT_MS):
        self.con = con
        self.hold_ms = hold_ms
        self.layout = list(range(N))  # position -> magnet (identity on the mock)
        self.manual = [0.0] * N  # by magnet
        self.until = [0.0] * N
        self.hold = [0] * N
        self.heat = [0.0] * N
        self.hot = [False] * N
        self.requested = [0.0] * N
        self.effective = [0.0] * N
        self.scale = 1.0
        self.stream = Stream() if stream_on else None
        self._last = now_ms()

    @property
    def running(self):
        if self.stream is not None and self.stream.t_last is not None:
            return "stream"
        return "manual" if any(self.manual) else None

    def set_levels(self, levels, hold_ms):
        """levels: {magnet: level}; levels above 1 are read as percent, as on the board."""
        hold = self.hold_ms if hold_ms is None else int(hold_ms)
        hold = max(HOLD_MIN_MS, min(hold, HOLD_MAX_MS))
        clean = {}
        for k, v in levels.items():
            i = int(k)
            if not 0 <= i < N:
                raise ValueError(f"magnet {k} out of range 0..{N - 1}")
            v = float(v)
            clean[i] = max(0.0, min(1.0, v / 100 if v > 1 else v))
        if self.stream is not None and self.stream.t_last is not None:
            self.stream.clear()  # manual levels end a stream, as on the board
        t = now_ms()
        for i, v in clean.items():
            self.manual[i], self.until[i], self.hold[i] = v, t + hold, hold
        return hold

    def set_positions(self, levels, hold_ms):
        mags = {}
        for k, v in levels.items():
            p = int(k)
            if not 0 <= p < N:
                raise ValueError(f"position {k} out of range 0..{N - 1}")
            mags[self.layout[p]] = v
        return self.set_levels(mags, hold_ms)

    def stop(self):
        self.manual = [0.0] * N
        if self.stream is not None:
            self.stream.stop()

    def tick(self):
        t = now_ms()
        dt = min(250, max(0, t - self._last)) / 1000
        self._last = t
        for i in range(N):
            if self.manual[i] and t >= self.until[i]:
                if self.hold[i] >= 5000:  # short holds are pulses: ending is the point
                    self.con.log(f"magnet {i} off: its {self.hold[i] / 1000:.1f} s hold ended")
                self.manual[i] = 0.0
        req = list(self.manual)
        s = self.stream
        if s is not None and s.t_last is not None:
            if s.active(t):
                req = [0.0] * N
                for p, v in enumerate(s.levels):
                    req[self.layout[p]] = v
            else:
                s.timeouts += 1
                s.clear()
                self.con.log(f"stream: no frame for {s.timeout_ms} ms: stream ended, coils off (watchdog)")
        eff = list(req)
        for i in range(N):  # thermal backstop, approximately as on the board
            self.heat[i] = self.heat[i] + eff[i] * dt if eff[i] > 0 else max(0.0, self.heat[i] - dt)
            if not self.hot[i] and self.heat[i] >= MAX_ON_S:
                self.hot[i] = True
                self.con.log(f"magnet {i} too hot ({MAX_ON_S} s at full power): limited to {COOL_CAP:.0%}")
            elif self.hot[i] and self.heat[i] < MAX_ON_S / 2:
                self.hot[i] = False
                self.con.log(f"magnet {i} cooled")
            if self.hot[i]:
                eff[i] = min(eff[i], COOL_CAP)
        total = sum(eff)
        self.scale = LIMIT / total if total > LIMIT else 1.0
        self.requested = req
        self.effective = [v * self.scale for v in eff]

    def status(self):
        t = now_ms()
        r3 = lambda xs: [round(x, 3) for x in xs]  # noqa: E731
        return {"running": self.running, "pattern": None, "params": None, "manual": r3(self.manual),
                "requested": r3(self.requested), "effective": r3(self.effective), "tdm_scale": round(self.scale, 3),
                "hot": [i for i in range(N) if self.hot[i]], "heat_s": [round(h, 1) for h in self.heat],
                "limit": LIMIT, "frame_hz": 100, "fps": 100.0, "layout": self.layout, "error": None,
                "stream": self.stream.status(t) if self.stream is not None else None}


# ---- per-client behaviour checks -------------------------------------------------------------


class Client:
    def __init__(self):
        self.conns = 0
        self.checked = False  # has asked GET /api
        self.control = []  # times of recent control requests
        self.last_status = None


class Checks:
    def __init__(self, con):
        self.con = con
        self.clients = {}

    def client(self, peer):
        return self.clients.setdefault(peer, Client())

    def connected(self, peer):
        c = self.client(peer)
        c.conns += 1
        if c.conns > CLIENT_MAX_CONNS:
            self.con.warn(peer, "conns", f"{c.conns} connections open at once (use one keep-alive connection, "
                                         f"never more than {CLIENT_MAX_CONNS})")

    def closed(self, peer):
        self.client(peer).conns -= 1

    def request(self, peer, method, path):
        c = self.client(peer)
        t = time.monotonic()
        if method == "GET" and path == "/api":
            c.checked = True
        if method == "POST" and path in ("/api/magnets", "/api/stream", "/api/stop") and not c.checked:
            self.con.warn(peer, "product", "control sent without checking GET /api says product \"Hepta\" first")
        if method == "POST" and path == "/api/magnets":
            c.control = [x for x in c.control if t - x < 3] + [t]
            if len(c.control) / 3 > CONTROL_PER_S:
                self.con.warn(peer, "rate", f"{len(c.control)} POST /api/magnets in 3 s: HTTP is for about one "
                                            "update a second; stream (UDP/OSC) for anything faster")
        if method == "GET" and path == "/api/status":
            if c.last_status is not None and t - c.last_status < STATUS_MIN_GAP_S:
                self.con.warn(peer, "status", "GET /api/status polled faster than once a second")
            c.last_status = t

    def levels(self, peer, levels, hold_ms):
        vals = [float(v) / 100 if float(v) > 1 else float(v) for v in levels.values()]
        if sum(vals) > LIMIT + 1e-9:
            self.con.warn(peer, "sum", f"levels add up to {sum(vals):.2f}, more than the coil limit {LIMIT}: "
                                       "the board scales them all down (keep one or two magnets on)")
        if hold_ms is not None and int(hold_ms) > HOLD_WARN_MS:
            self.con.warn(peer, "hold", f"hold_ms {int(hold_ms)}: if this client dies, the coil stays on that long")


# ---- HTTP --------------------------------------------------------------------------------------


class Request:
    def __init__(self, method, path, headers, body, peer):
        self.method, self.path, self.headers, self.body, self.peer = method, path, headers, body, peer

    def json(self):
        if not self.body:
            return {}
        try:
            data = json.loads(self.body)
        except ValueError:
            raise HTTPError(400, "body is not valid JSON")
        if not isinstance(data, dict):
            raise HTTPError(400, "JSON body must be an object")
        return data

    def token(self):
        h = self.headers.get("authorization", "")
        return h[7:].strip() if h[:7].lower() == "bearer " else None


class Board:
    def __init__(self, con, api_password=None, api_user="api", stream_on=True):
        self.con = con
        self.engine = Engine(con, stream_on)
        self.checks = Checks(con)
        self.api_password = api_password
        self.api_user = api_user
        self.tokens = set()
        self.conns = self.inflight = self.requests = self.refused = self.write_timeouts = 0
        self.udp = None
        self.stopping = False  # set to end run()
        self.t0 = time.monotonic()

    # -- routes
    def authorized(self, req, need):
        return need is None or not self.api_password or req.token() in self.tokens

    async def dispatch(self, req):
        if req.method == "OPTIONS":
            return 204, None
        routes = {
            ("GET", "/api"): (None, lambda r: {**IDENTITY, "endpoints": ENDPOINTS}),
            ("GET", "/api/auth"): (None, lambda r: {"api_required": bool(self.api_password), "admin_required": False,
                                                    "api_user": self.api_user,
                                                    "role": "api" if r.token() in self.tokens else None}),
            ("POST", "/api/login"): (None, self.login),
            ("POST", "/api/logout"): (None, self.logout),
            ("GET", "/api/status"): ("api", lambda r: self.status()),
            ("GET", "/api/magnets"): ("api", lambda r: self.magnets()),
            ("POST", "/api/magnets"): ("api", self.post_magnets),
            ("POST", "/api/stop"): ("api", self.stop),
            ("GET", "/api/stream"): ("api", lambda r: self.stream_or_error().status(now_ms())),
            ("POST", "/api/stream"): ("api", self.arm),
            ("POST", "/api/stream/stop"): ("api", self.stream_stop),
        }
        entry = routes.get((req.method, req.path))
        if entry is None:
            if req.path in ("/", "/api/patterns", "/api/pattern", "/api/params", "/api/config", "/api/wifi/scan",
                            "/api/reboot"):
                raise HTTPError(501, f"{req.path} is on the board but not simulated by the mock")
            if any(p == req.path for (_m, p) in routes):
                raise HTTPError(405, f"{req.method} not allowed on {req.path}")
            raise HTTPError(404, f"no route {req.path}")
        need, fn = entry
        if not self.authorized(req, need):
            raise HTTPError(401, "login required")
        result = fn(req)
        if asyncio.iscoroutine(result):
            result = await result
        return result if isinstance(result, tuple) else (200, result)

    async def login(self, req):
        b = req.json()
        if b.get("username") != self.api_user or not self.api_password or str(b.get("password", "")) != self.api_password:
            await asyncio.sleep(LOGIN_FAIL_DELAY_S)
            raise HTTPError(401, "wrong username or password")
        token = secrets.token_hex(16)
        self.tokens.add(token)
        return {"token": token, "role": "api", "idle_timeout_s": 3600}

    def logout(self, req):
        self.tokens.discard(req.token())
        return {"ok": True}

    def status(self):
        s = self.engine.status()
        s.update(IDENTITY)
        s["uptime_s"] = int(time.monotonic() - self.t0)
        s["net"] = {"mode": "mock", "ip": "127.0.0.1", "hostname": "hepta-mock"}
        s["http"] = {"conns": self.conns, "inflight": self.inflight, "requests": self.requests,
                     "refused": self.refused, "write_timeouts": self.write_timeouts}
        s["warnings"] = self.con.total_warnings
        return s

    def magnets(self):
        s = self.engine.status()
        return {k: s[k] for k in ("requested", "effective", "manual", "hot", "heat_s", "layout")}

    def post_magnets(self, req):
        b = req.json()
        hold = b.get("hold_ms")
        if isinstance(b.get("positions"), dict):
            self.checks.levels(req.peer, b["positions"], hold)
            self.engine.set_positions(b["positions"], hold)
        elif isinstance(b.get("levels"), dict):
            self.checks.levels(req.peer, b["levels"], hold)
            self.engine.set_levels(b["levels"], hold)
        else:
            raise HTTPError(400, "expected {\"levels\": {\"<magnet>\": level}} or {\"positions\": {\"<0-6>\": level}}")
        self.engine.tick()
        return self.engine.status()

    def stop(self, req):
        self.engine.stop()
        self.engine.tick()
        self.con.log(f"stop ({req.peer})")
        return self.engine.status()

    def stream_or_error(self):
        if self.engine.stream is None:
            raise HTTPError(400, "streaming is off on this board (the mock was started with --no-stream)")
        return self.engine.stream

    def arm(self, req):
        s = self.stream_or_error()
        b = req.json() if req.body else {}
        ip = b.get("ip") or req.peer
        if b.get("timeout_ms") is not None:
            t = int(b["timeout_ms"])
            if not 50 <= t <= 5000:
                raise ValueError("timeout_ms must be 50-5000")
            s.timeout_ms = t
        s.armed[str(ip)] = now_ms()
        s.reset()
        self.con.log(f"stream: armed for {ip} (watchdog {s.timeout_ms} ms)")
        return s.status(now_ms())

    def stream_stop(self, req):
        s = self.stream_or_error()
        s.stop()
        return s.status(now_ms())

    # -- connections
    async def read_request(self, reader, peer, buf):
        while b"\r\n\r\n" not in buf:
            if len(buf) > MAX_HEAD:
                raise HTTPError(400, "headers too large")
            chunk = await reader.read(1024)
            if not chunk:
                raise HTTPError(400, "incomplete request")
            buf += chunk
        head, _, rest = buf.partition(b"\r\n\r\n")
        lines = head.split(b"\r\n")
        try:
            method, target, version = lines[0].decode().split(" ", 2)
        except (ValueError, UnicodeError):
            raise HTTPError(400, "malformed request line")
        headers = {}
        for h in lines[1:]:
            k, _, v = h.decode(errors="replace").partition(":")
            headers[k.strip().lower()] = v.strip()
        try:
            n = int(headers.get("content-length", "0"))
        except ValueError:
            raise HTTPError(400, "bad Content-Length")
        if n > MAX_BODY:
            raise HTTPError(413, f"body larger than {MAX_BODY} bytes")
        body, rest = rest[:n], rest[n:]
        if len(body) < n:
            body += await reader.readexactly(n - len(body))
        req = Request(method.upper(), target.partition("?")[0], headers, body, peer)
        req.version = version.strip()
        return req, rest

    def keep(self, req):
        conn = req.headers.get("connection", "").lower()
        if req.version == "HTTP/1.0":
            return conn == "keep-alive" and self.conns <= MAX_KEEPALIVE
        return conn != "close" and self.conns <= MAX_KEEPALIVE

    async def send(self, writer, status, obj, keep):
        body = b"" if status == 204 else json.dumps(obj).encode()
        ctype = "text/plain" if status == 204 else "application/json"
        head = (f"HTTP/1.1 {status} {REASONS.get(status, '')}\r\n{CORS}Content-Type: {ctype}\r\n"
                f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\n"
                f"Connection: {'keep-alive' if keep else 'close'}\r\n\r\n").encode()
        writer.write(head + body)
        await writer.drain()

    async def handle(self, reader, writer):
        peer = (writer.get_extra_info("peername") or ("?",))[0]
        self.conns += 1
        if self.conns > MAX_CONNS:
            self.conns -= 1
            self.refused += 1
            self.con.warn(peer, "refused", f"connection refused: {MAX_CONNS} already open (the board does the same)")
            writer.close()
            return
        self.checks.connected(peer)
        buf = b""
        try:
            while True:
                if not buf:
                    try:
                        buf = await asyncio.wait_for(reader.read(1024), IDLE_TIMEOUT_S)
                    except asyncio.TimeoutError:
                        return  # idle: closed, as on the board
                    if not buf:
                        return
                self.inflight += 1
                reading = True
                try:
                    req, buf = await asyncio.wait_for(self.read_request(reader, peer, buf), REQUEST_TIMEOUT_S)
                    self.requests += 1
                    reading = False
                    self.checks.request(peer, req.method, req.path)
                    keep = self.keep(req)
                    try:
                        status, obj = await self.dispatch(req)
                    except HTTPError as e:
                        status, obj = e.status, {"error": e.message}
                    except (ValueError, TypeError) as e:
                        status, obj = 400, {"error": str(e)}
                    if status >= 400:
                        self.con.log(f"{peer} {req.method} {req.path} -> {status} {obj.get('error', '')}")
                    await asyncio.wait_for(self.send(writer, status, obj, keep), WRITE_TIMEOUT_S)
                    if not keep:
                        return
                except HTTPError as e:  # malformed: answer, then close
                    self.con.warn(peer, "malformed", f"bad request: {e.message}")
                    await asyncio.wait_for(self.send(writer, e.status, {"error": e.message}, False), WRITE_TIMEOUT_S)
                    return
                except asyncio.TimeoutError:
                    if reading:
                        self.con.warn(peer, "slow", f"request not complete within {REQUEST_TIMEOUT_S} s: closed")
                    else:
                        self.write_timeouts += 1
                        self.con.warn(peer, "unread", f"reply not taken within {WRITE_TIMEOUT_S} s: closed "
                                                      "(always read the whole reply)")
                    return
                finally:
                    self.inflight -= 1
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self.conns -= 1
            self.checks.closed(peer)
            try:
                writer.close()
            except Exception:
                pass

    # -- UDP / OSC
    def datagram(self, data, addr):
        s = self.engine.stream
        ip = addr[0]
        t = now_ms()
        if data[:2] == b"HQ":  # ping
            s.pings += 1
            self.udp.sendto(b"HR" + data[2:], addr)
            return
        if not s.allowed(ip, t):
            s.rejected += 1
            self.con.warn(ip, "unarmed", "stream packet from an address that isn't armed: POST /api/stream first "
                                         "(from the sending machine)")
            return
        s.armed[ip] = t
        if s.rate > STREAM_MAX_FPS:
            self.con.warn(ip, "fps", f"stream at {s.rate:.0f} frames/s: about 50 is the most the coils can show")
        if data[:2] == b"HP":
            if len(data) != 4 + N:
                s.bad += 1
                self.con.warn(ip, "badframe", f"UDP frame of {len(data)} bytes: expected 11 (\"HP\", u16 seq, 7 levels)")
                return
            seq = (data[2] << 8) | data[3]
            self.check_sum(ip, [b / 255 for b in data[4:]])
            s.feed([b / 255 for b in data[4:]], seq, "udp", t)
            return
        try:
            msgs = osc_messages(data)
        except (ValueError, IndexError, struct.error, UnicodeError):
            s.bad += 1
            self.con.warn(ip, "badosc", "a datagram that is neither a UDP frame nor OSC")
            return
        for address, args in msgs:
            if address == "/hepta/levels" and len(args) == N:
                lv = [osc_level(v) for v in args]
                self.check_sum(ip, lv)
                s.feed(lv, None, "osc", t)
            elif address == "/hepta/level" and len(args) == 2 and 0 <= int(args[0]) < N:
                lv = list(s.levels) if s.active(t) else [0.0] * N
                lv[int(args[0])] = osc_level(args[1])
                s.feed(lv, None, "osc", t)
            elif address == "/hepta/stop":
                self.engine.stop()
                self.con.log(f"stop (OSC from {ip})")
            else:
                s.bad += 1
                self.con.warn(ip, "badosc", f"OSC {address} with {len(args)} arguments isn't understood")

    def check_sum(self, ip, levels):
        if sum(levels) > LIMIT + 1e-9:
            self.con.warn(ip, "sum", f"frame levels add up to {sum(levels):.2f}, more than the coil limit {LIMIT}: "
                                     "scaled down")


def osc_string(b, i):
    end = b.index(b"\0", i)
    return b[i:end].decode(), (end + 4) & ~3


def osc_messages(b, depth=0):
    """An OSC packet (message or bundle) -> [(address, [args])]."""
    if b[:8] == b"#bundle\0":
        if depth > 4:
            raise ValueError("bundles nested too deep")
        out, i = [], 16
        while i + 4 <= len(b):
            n = struct.unpack(">i", b[i:i + 4])[0]
            if n < 0 or i + 4 + n > len(b):
                raise ValueError("bundle element out of range")
            out += osc_messages(b[i + 4:i + 4 + n], depth + 1)
            i += 4 + n
        return out
    if b[:1] != b"/":
        raise ValueError("not OSC")
    address, i = osc_string(b, 0)
    tags, args = ",", []
    if i < len(b):
        tags, i = osc_string(b, i)
    for tag in tags[1:]:
        if tag in "fi":
            args.append(struct.unpack(">" + tag, b[i:i + 4])[0])
            i += 4
        elif tag == "d":
            args.append(struct.unpack(">d", b[i:i + 8])[0])
            i += 8
        elif tag == "s":
            s, i = osc_string(b, i)
            args.append(s)
        elif tag in "TF":
            args.append(tag == "T")
        else:
            raise ValueError(f"OSC type {tag!r} not supported")
    return [(address, args)]


def osc_level(v):
    """OSC argument -> 0..1: floats as given, integers as 0..255."""
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if isinstance(v, int):
        v = v / 255
    return max(0.0, min(1.0, float(v)))


class UDP(asyncio.DatagramProtocol):
    def __init__(self, board):
        self.board = board

    def connection_made(self, transport):
        self.board.udp = transport

    def datagram_received(self, data, addr):
        try:
            self.board.datagram(data, addr)
        except Exception as e:  # never let a packet stop the mock
            self.board.engine.stream.bad += 1
            self.board.con.log(f"bad datagram from {addr[0]}: {e}")


async def run(board, host, port, udp_port, ready=None):
    server = await asyncio.start_server(board.handle, host, port)
    port = server.sockets[0].getsockname()[1]
    udp = None
    if board.engine.stream is not None:
        loop = asyncio.get_running_loop()
        udp, _ = await loop.create_datagram_endpoint(lambda: UDP(board), local_addr=(host, udp_port))
        udp_port = udp.get_extra_info("sockname")[1]
    board.con.log(f"mock Hepta board at http://{host}:{port}/" +
                  (f", UDP/OSC on {udp_port}" if udp else ", streaming off") +
                  (", API password set" if board.api_password else "") + "  (Ctrl-C to stop)")
    if ready:
        ready(port, udp_port)
    try:
        n = 0
        while not board.stopping:
            board.engine.tick()
            n += 1
            if n % 5 == 0:
                board.con.levels(board.engine.effective, board.engine.running)
            await asyncio.sleep(0.02)
    finally:
        server.close()
        if udp:
            udp.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mockboard", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--udp-port", type=int, default=9000)
    ap.add_argument("--no-stream", action="store_true", help="streaming off, as on a board with stream.enabled off")
    ap.add_argument("--api-password", help="require a login, as on a board with an API password")
    ap.add_argument("--check", action="store_true", help="exit with status 1 if any warning was given")
    ap.add_argument("--quiet", action="store_true", help="no live levels line")
    a = ap.parse_args(argv)
    con = Console(live=not a.quiet)
    board = Board(con, a.api_password, stream_on=not a.no_stream)
    try:
        asyncio.run(run(board, a.host, a.port, a.udp_port))
    except KeyboardInterrupt:
        pass
    con._print("")
    s = board.status()["http"]
    con._print(f"requests {s['requests']}, refused {s['refused']}, write timeouts {s['write_timeouts']}, "
               f"warnings {con.total_warnings}")
    if a.check and con.total_warnings:
        sys.exit(1)


if __name__ == "__main__":
    main()
