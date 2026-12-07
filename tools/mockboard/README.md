# mockboard: a strict stand-in for the board

Develop and test a client without a Hepta board. The mock answers the board's client API
([docs/protocol.md](../../docs/protocol.md)) with the board's limits, shows the seven
levels live in the terminal, and prints a **WARNING** whenever a client does something
that would hurt or annoy the real board.

```powershell
cd tools\mockboard
uv run mockboard.py                       # http://127.0.0.1:8080/, UDP/OSC on 9000
uv run mockboard.py --api-password secret # require a login, as some boards do
uv run mockboard.py --no-stream           # a board with streaming switched off
uv run mockboard.py --check               # exit status 1 if any warning was given (for CI)
uv run pytest                             # its own tests
```

Then point your app at `127.0.0.1:8080` (both apps here accept `host:port`). Standard
library only, Python 3.11+.

## What it imitates

| | |
|---|---|
| `GET /api`, `/api/auth`, `POST /api/login`, `/api/logout` | identity (`product: "Hepta"`, `version: "0.2"`, plus `mock: true`) and optional password |
| `GET /api/status`, `GET /api/magnets` | the engine state, `http` counters |
| `POST /api/magnets` | `positions` or `levels`, percent above 1, `hold_ms` 100–600000 then expiry |
| `POST /api/stop` | everything off, stream ended, armed addresses forgotten |
| `GET`/`POST /api/stream`, `POST /api/stream/stop` | arming, `timeout_ms` 50–5000, counters |
| UDP port 9000 | `"HP"` frames with sequence numbers, `"HQ"` ping, OSC `/hepta/levels`, `/hepta/level`, `/hepta/stop`, bundles |
| limits | 2 coils' worth (higher sums scaled down, `tdm_scale`), 2 s stream watchdog, thermal cap, 8 connections, 5 s request / 15 s idle / 10 s reply timeouts, 4 KB headers, 8 KB bodies |
| CORS | open, as on the board |

The patterns, settings and Wi-Fi endpoints answer 501: client apps shouldn't need them.

## What it warns about

- more than 2 connections open at once from one client, and connections refused at 8;
- `POST /api/magnets` faster than about once a second (stream instead);
- `GET /api/status` faster than once a second;
- control sent before `GET /api` was checked;
- levels in one update or frame adding up to more than 2;
- `hold_ms` above 60 s (a client that dies leaves the coil on that long);
- stream packets from an address that wasn't armed, malformed frames or OSC, and
  streams faster than about 60 frames/s;
- requests that are malformed, too big, too slow to arrive, or replies not taken within
  10 s.

Each kind of warning is printed at most once every 10 s per client, with a count.

## What it can't catch

On localhost your own computer buffers a reply the client never reads, so the mock can't
see an unread reply the way the board does. Its timing isn't the board's either: the
board takes about a coil frame per request and ~0.25 s round trip on Wi-Fi. After the mock
prints no warnings, run the app against the real board for a few minutes and check its
`GET /api/status`: `http.refused` and `http.write_timeouts` should stay at 0 and
`idf_free` steady.
