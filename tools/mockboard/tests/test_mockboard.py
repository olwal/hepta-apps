"""The mock against real sockets: HTTP on a spare port, UDP/OSC on another."""

import asyncio
import http.client
import json
import socket
import struct
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import mockboard as mb  # noqa: E402


@pytest.fixture
def mock():
    con = mb.Console(quiet=True)
    board = mb.Board(con)
    ports = {}
    ready = threading.Event()

    def go():
        asyncio.run(mb.run(board, "127.0.0.1", 0, 0, ready=lambda p, u: (ports.update(http=p, udp=u), ready.set())))

    t = threading.Thread(target=go, daemon=True)
    t.start()
    assert ready.wait(5)
    board.ports = ports
    yield board
    board.stopping = True
    t.join(2)


def conn(board):
    return http.client.HTTPConnection("127.0.0.1", board.ports["http"], timeout=5)


def call(c, method, path, body=None):
    c.request(method, path, json.dumps(body) if body is not None else None,
              {"Content-Type": "application/json"} if body is not None else {})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"null"), dict(r.getheaders())


def warned(board, kind):
    return any(k == kind for (_peer, k) in board.con.warnings)


def osc(address, *args):
    def pad(b):
        return b + b"\0" * (4 - len(b) % 4)
    tags = "," + "".join("f" if isinstance(a, float) else "i" for a in args)
    data = b"".join(struct.pack(">f" if isinstance(a, float) else ">i", a) for a in args)
    return pad(address.encode()) + pad(tags.encode()) + data


def test_identity_and_cors(mock):
    c = conn(mock)
    s, body, headers = call(c, "GET", "/api")
    assert s == 200 and body["product"] == "Hepta" and body["version"] == "0.2" and body["mock"] is True
    assert headers["Access-Control-Allow-Origin"] == "*"
    s, body, _ = call(c, "OPTIONS", "/api/magnets")
    assert s == 204
    c.close()
    assert not mock.con.warnings


def test_magnets_hold_and_expiry(mock):
    c = conn(mock)
    call(c, "GET", "/api")
    s, body, _ = call(c, "POST", "/api/magnets", {"positions": {"0": 0.8, "6": 60}, "hold_ms": 300})
    assert s == 200 and body["manual"][0] == 0.8 and body["manual"][6] == 0.6
    assert body["running"] == "manual"
    time.sleep(0.5)
    s, body, _ = call(c, "GET", "/api/magnets")
    assert body["manual"] == [0.0] * 7  # the hold ended
    c.close()
    assert not mock.con.warnings


def test_coil_limit_scales_and_warns(mock):
    c = conn(mock)
    call(c, "GET", "/api")
    s, body, _ = call(c, "POST", "/api/magnets", {"positions": {str(p): 1.0 for p in range(4)}, "hold_ms": 2000})
    assert body["tdm_scale"] == 0.5 and body["effective"][0] == 0.5
    assert warned(mock, "sum")
    c.close()


def test_errors(mock):
    c = conn(mock)
    call(c, "GET", "/api")
    assert call(c, "POST", "/api/magnets", {"positions": {"7": 1}})[0] == 400
    assert call(c, "POST", "/api/magnets", {"nothing": 1})[0] == 400
    assert call(c, "GET", "/api/nope")[0] == 404
    assert call(c, "GET", "/api/stop")[0] == 405
    assert call(c, "GET", "/api/patterns")[0] == 501
    c.close()


def test_control_without_product_check_warns(mock):
    c = conn(mock)
    call(c, "POST", "/api/stop", {})
    assert warned(mock, "product")
    c.close()


def test_http_rate_warns(mock):
    c = conn(mock)
    call(c, "GET", "/api")
    for _ in range(6):
        call(c, "POST", "/api/magnets", {"positions": {"0": 0.5}, "hold_ms": 1000})
    assert warned(mock, "rate")
    c.close()


def test_status_polling_warns(mock):
    c = conn(mock)
    s, body, _ = call(c, "GET", "/api/status")
    assert body["http"]["conns"] == 1 and body["product"] == "Hepta"
    call(c, "GET", "/api/status")
    assert warned(mock, "status")
    c.close()


def test_too_many_connections_warn_and_cap(mock):
    cs = []
    for _ in range(mb.MAX_CONNS + 1):
        s = socket.create_connection(("127.0.0.1", mock.ports["http"]), timeout=2)
        cs.append(s)
    time.sleep(0.3)
    assert warned(mock, "conns")
    assert mock.refused == 1
    for s in cs:
        s.close()
    time.sleep(0.3)
    assert mock.conns == 0


def test_stream_needs_arming_then_watchdog(mock):
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = ("127.0.0.1", mock.ports["udp"])
    frame = b"HP" + struct.pack(">H", 1) + bytes([255, 0, 0, 0, 0, 0, 128])
    u.sendto(frame, dest)
    time.sleep(0.1)
    assert mock.engine.stream.rejected == 1 and warned(mock, "unarmed")

    c = conn(mock)
    call(c, "GET", "/api")
    s, body, _ = call(c, "POST", "/api/stream", {"timeout_ms": 300})
    assert s == 200 and "127.0.0.1" in body["armed"]
    u.sendto(frame, dest)
    time.sleep(0.1)
    assert mock.engine.running == "stream" and mock.engine.effective[0] == 1.0
    u.sendto(osc("/hepta/levels", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.5), dest)
    time.sleep(0.1)
    assert mock.engine.effective[6] == 0.5 and mock.engine.effective[0] == 0.0
    time.sleep(0.5)  # past the 300 ms watchdog
    assert mock.engine.running is None and mock.engine.stream.timeouts == 1
    u.sendto(osc("/hepta/stop"), dest)
    time.sleep(0.1)
    assert mock.engine.stream.armed == {}
    c.close()
    u.close()


def test_bad_datagrams_counted(mock):
    mock.engine.stream.allow = "any"
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = ("127.0.0.1", mock.ports["udp"])
    u.sendto(b"HP\0\1\2", dest)
    u.sendto(b"garbage", dest)
    u.sendto(b"HQping", dest)
    u.settimeout(2)
    assert u.recvfrom(64)[0] == b"HRping"
    assert mock.engine.stream.bad == 2 and warned(mock, "badframe") and warned(mock, "badosc")
    u.close()


def test_password(mock):
    mock.api_password = "secret"
    c = conn(mock)
    assert call(c, "GET", "/api/status")[0] == 401
    assert call(c, "GET", "/api/auth")[1]["api_required"] is True
    s, body, _ = call(c, "POST", "/api/login", {"username": "api", "password": "secret"})
    c.request("GET", "/api/status", headers={"Authorization": "Bearer " + body["token"]})
    r = c.getresponse()
    r.read()
    assert r.status == 200
    c.close()
