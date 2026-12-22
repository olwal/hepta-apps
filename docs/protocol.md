# The Hepta board's interface

What a client program can send to a Hepta board, and what it gets back. This describes
**firmware 0.2**; `GET /api` tells you which version a board runs. The firmware itself
isn't part of this repository. To develop without a board, use the mock in
[`tools/mockboard`](../tools/mockboard), which follows this document and is stricter
than the board.

The board is an ESP32-C3 with very little memory for networking. Read
[Being gentle](#being-gentle) before writing a client: a careless client can make the
board stop answering until it is reset.

## The magnets

Seven electromagnets behind containers of ferrofluid: six in a flat-top hexagon and one in
the centre. Clients address **positions**, not wired magnet numbers:

```
      0     1
   5     6     2
      4     3
```

0–5 run clockwise from the top-left, 6 is the centre. The board's layout setting maps
positions to the magnets as wired, so position 0 is the top-left magnet on any board.

A **level** is how strongly a coil pulls, from 0 to 1. The fluid barely moves below about
0.3 and comes all the way up at about 0.5.

## Rules the board enforces

The board applies these whatever a client sends:

- **At most 2 coils fully on at once.** More coils share each 10 ms frame by
  time-division. If the levels add up to more than 2, all of them are scaled down
  (`tdm_scale` in the status), and each coil may then fall below what the fluid needs.
  Keep the sum at 2 or less; one or two positions at a time looks best.
- **Manual levels expire.** Levels set over HTTP switch off after `hold_ms` (default
  10 s, at most 600 000) unless they are sent again.
- **The stream watchdog.** If no stream frame arrives for 2000 ms, all levels go to zero.
- **Thermal cap.** A coil held at full power for 600 s is limited to 25 % until it has
  cooled. Normal use never reaches it.
- **Errors switch everything off.**

## Finding the board

- `http://hepta.local/` where mDNS works; otherwise the IP address shown on the board's
  screen.
- Without a Wi-Fi network the board runs its own hotspot, `Tactam-Hepta`, and is at
  `http://192.168.4.1/`.
- **Check what you found** with `GET /api` before sending anything: `product` must be
  `"Hepta"`. Otherwise a client could drive some other device that happens to have that
  address.

Plain HTTP only. A page served over https can't call the board (mixed content), so serve
browser apps over http, or from `localhost`. CORS is open
(`Access-Control-Allow-Origin: *`), so a page from anywhere else can call the API.

## HTTP API

JSON in, JSON out. Errors come back as `{"error": "..."}` with status 400, 401, 404,
405 or 413.

| Request | Body | Returns | Access |
|---|---|---|---|
| `GET /api` | | `product`, `maker`, `url`, `version`, `endpoints` | public |
| `GET /api/auth` | | `api_required`, `admin_required`, `api_user`, `role` | public |
| `POST /api/login` | `{username, password}` | `{token, role, idle_timeout_s}` | public |
| `POST /api/logout` | | `{ok: true}` | any |
| `GET /api/status` | | engine, network and server state (below) | api |
| `GET /api/magnets` | | per magnet: `requested`, `effective`, `manual`, `hot`, `heat_s`; `layout` | api |
| `POST /api/magnets` | `{positions: {"0": 0.8}, hold_ms?}` | the engine state | api |
| `POST /api/stop` | | the engine state, everything off | api |
| `GET /api/stream` | | stream counters | api |
| `POST /api/stream` | `{ip?, timeout_ms?}` | stream counters; arms an address | api |
| `POST /api/stream/stop` | | stream counters; ends the stream, forgets armed addresses | api |

The board also has endpoints for its built-in patterns, settings and Wi-Fi, which a
client app doesn't need. `GET /api` lists them all.

### Passwords

An API password is optional and usually not set. `GET /api/auth` says whether it is
(`api_required`). If so, `POST /api/login` with `{"username": <api_user>, "password": ...}`
returns a token. Send it as `Authorization: Bearer <token>` on every call. Tokens expire
after an hour idle. A wrong password costs 1 s. On plain HTTP the password and token cross
the network unencrypted.

### Setting levels: `POST /api/magnets`

```json
{"positions": {"0": 0.8, "6": 0.5}, "hold_ms": 2000}
```

- Each request sets only the positions it names; send `0` to turn one off.
- Levels are 0–1. A value above 1 is read as percent (`80` = 0.8). Out-of-range levels
  are clamped; an unknown position is an error (400).
- `hold_ms` (100–600 000, default 10 000) is how long these levels stay on. Pick it
  longer than the gap to your next update, or the levels drop out in between, and as
  short as that allows, so a client that dies doesn't leave a coil on.
- A manual update stops any running pattern or stream. The next stream frame, or a
  pattern started from the board's own UI, takes over again.
- `{"levels": {"3": 0.5}}` addresses magnets by wired number instead of position. Clients
  should use `positions`.

### `GET /api/status`

Among other fields:

| Field | Meaning |
|---|---|
| `product`, `maker`, `version` | as in `GET /api` |
| `running` | `"stream"`, `"manual"`, a pattern name, or `null` |
| `requested`, `effective` | levels by magnet, before and after the limits |
| `tdm_scale` | below 1 when the levels added up to more than the coil limit |
| `limit` | coils on at once (2) |
| `layout` | position → magnet |
| `idf_free` | free network memory in bytes: about 40 000 is normal, Wi-Fi fails below about 10 000 |
| `http` | `conns` (open connections), `requests`, `refused`, `write_timeouts` |

### Connection limits

- At most **8** connections in total, shared with any open web UI tab (which uses
  several). A newcomer beyond that is closed straight away and counted in `refused`.
- A request must arrive whole within **5 s** of its first byte.
- A kept-alive connection with no new request for **15 s** is closed.
- A client has **10 s** to read a whole reply; after that the board drops it and counts a
  `write_timeout`.
- Request headers are at most 4 KB; bodies at most 8 KB (413 beyond).

## Streams: UDP, OSC and USB

Use a stream for updates several times a second or smooth motion. A stream frame carries
all 7 levels, by position, and gets no reply.

- **The newest frame wins.** The engine picks up the latest frame at the start of each
  coil frame (every 10–20 ms). About **50 frames/s** is the most the coils can show;
  faster only costs the board CPU.
- **Keep sending.** The watchdog ends the stream 2 s after the last frame (`timeout_ms`,
  50–5000, set when arming). A sender of slowly changing data must still resend the
  current frame, 10–50 times a second.
- **Ending a stream:** OSC `/hepta/stop`, `POST /api/stop` or `POST /api/stream/stop`.
- **Streaming is off on a new board.** Turn it on in the web UI's *Settings → Streaming*,
  then reboot. While it's off, the stream endpoints answer 400 saying so (the mock's
  `--no-stream` does the same).

### Arming (UDP and OSC)

UDP has no login, so the board accepts frames only from **armed** addresses:

- `POST /api/stream` from the sending computer arms its own address. Pass
  `{"ip": "192.168.4.3"}` to arm another device, and `{"timeout_ms": 2000}` to set the
  watchdog.
- Or, in the board's web UI, **Settings → Streaming → allow any address**. This is the
  easy way for OSC tools that can't make HTTP calls. Anyone who can reach the board can
  then drive the coils.

An armed address is forgotten after 60 s without packets, and by any stop.

### UDP frames, port 9000

One datagram per frame, 11 bytes:

```
"HP" | sequence (uint16, big-endian) | 7 levels (bytes 0-255, positions 0..6)
```

Wrap the sequence at 65535. A frame older than the last one applied (reordered on the
network) is dropped. After a watchdog timeout any sequence is accepted.

```python
import json, socket, struct, time, urllib.request
BOARD = "hepta.local"
with urllib.request.urlopen(urllib.request.Request(f"http://{BOARD}/api/stream", b"{}", method="POST"), timeout=5) as r:
    r.read()
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    for i in range(500):                      # 10 s at 50 frames/s
        levels = bytes(200 if (i // 25) % 6 == p else 0 for p in range(7))
        s.sendto(b"HP" + struct.pack(">H", i & 0xFFFF) + levels, (BOARD, 9000))
        time.sleep(0.02)
finally:
    with urllib.request.urlopen(urllib.request.Request(f"http://{BOARD}/api/stop", b"{}", method="POST"), timeout=5) as r:
        r.read()
```

**Ping:** a datagram `"HQ" + payload` is answered with `"HR" + payload`, from anyone, to
measure the round trip.

### OSC, port 9000

| Address | Arguments | Effect |
|---|---|---|
| `/hepta/levels` | 7 numbers | the whole frame, positions 0..6 |
| `/hepta/level` | position (int 0–6), level | one position; the others keep their values |
| `/hepta/stop` | none | all off, and the stream ends |

**Floats are 0.0–1.0; integers are 0–255.** In Max, `1` is an integer (almost nothing)
and `1.` a float (full). Supported argument types are `f`, `i`, `d`, `s`, `T`, `F`.
Bundles are accepted; their time tags are ignored, and frames apply as they arrive. OSC
has no sequence numbers.

- Max: `[udpsend hepta.local 9000]` fed `/hepta/levels 1. 0. 0. 0. 0. 0. 0.25`
- Python (python-osc): `SimpleUDPClient(board, 9000).send_message("/hepta/levels", [1.0, 0, 0, 0, 0, 0, 0.25])`

### USB lines

Over the board's USB serial console (115200 baud), one line per frame, ended by CR or LF:

```
!SSSSLLLLLLLLLLLLLL
 |   + 7 levels, 2 hex digits each (00-ff), positions 0..6
 + optional 4-hex-digit sequence number
```

For example `!00a1ff800000000040`. USB needs no arming. Open the port with DTR and RTS
off (`s.dtr = s.rts = False` before `open()` in pyserial), or opening it resets the board.
Only one program can hold the serial port at a time.

## Being gentle

The board has about 40 KB of memory for Wi-Fi and networking, and every open connection
uses some. On this chip, memory the firmware grows into is not given back until a reset.
A client that leaves connections open with unread replies can starve Wi-Fi until the board
stops answering. So:

- **Pick the transport by update rate.** About once a second or slower: `POST /api/magnets`
  with a `hold_ms` longer than the gap to the next update. Faster: a stream. Each HTTP
  request costs the board about one coil frame, so at 20–50 updates/s it visibly weakens
  the coils.
- **One connection, reused.** One keep-alive session per app (`requests.Session`,
  `httpx.Client`, `http.client.HTTPConnection`; a browser's `fetch` does this itself),
  never a new connection per request, never more than 2 at once.
- **Read every reply in full**, and close the connection when you're done.
- **Timeouts:** about 3 s to connect and 5 s to read. Never retry in a tight loop: back
  off 1, 2, 4 … 30 s.
- **Don't poll `/api/status` faster than once a second**, and only while something needs
  it.
- **Stop cleanly:** on exit, Ctrl-C included, send `POST /api/stop` or OSC `/hepta/stop`.
- **Watch the health.** If `http.refused` or `http.write_timeouts` rise while your app
  runs, or `idf_free` keeps falling, the app is leaking connections: stop it and fix that
  first.
