# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

`README.md` covers the layout, conventions and how to run apps. This file is about **talking to the board** without hurting it. The board's API and limits are in `docs/protocol.md` (firmware 0.2); read it before adding a new kind of traffic.

## The board is small: treat it gently

Hepta runs on an ESP32-C3 with roughly 40 KB of memory for Wi-Fi and networking. Every open connection uses some of it, and on this chip memory the firmware has grown into is **never given back** until a reset. A client from this repo once left connections open with unread replies. Free network memory fell from 43 KB to 6 KB, and the board stopped answering on Wi-Fi (the USB console still worked; a reset fixed it). Firmware 0.2 now caps and times out connections, but a client that trips those limits gets refused, and the board still has to do the work. So:

- **Pick the transport by update rate.**
  - **About once a second or slower: HTTP is fine, often better.** `POST /api/magnets {"positions": {...}, "hold_ms": N}` with `hold_ms` longer than the gap to your next update (otherwise the levels expire in between). No arming, no keep-alive traffic (a stream must resend within 2 s or the watchdog turns everything off), and every update is confirmed by its reply.
  - **Several times a second, or smooth motion: use a stream.** Send frames (7 levels) as UDP or OSC to port 9000, or as USB lines (`docs/protocol.md`). Each HTTP request costs the board about one engine frame plus ~0.25 s round trip, so at 20–50 updates/s HTTP can't keep up and visibly weakens the coils.
- **Don't poll `/api/status` faster than once a second**, and only while something needs it.
- **One connection, reused.** Use one keep-alive session per app (`requests.Session`, `httpx.Client`, `http.client.HTTPConnection`), never a new connection per request, and never more than 2 at once. The board holds at most 8 connections in total, shared with any open web UI tab (which uses several).
- **Always read the whole reply**, even when you don't need it, and close the connection when you're done (use a `with` block or close it in `finally`). An unread reply pins memory until the board's 10 s write timeout drops it.
- **Always set timeouts**: about 3 s to connect and 5 s to read. Never retry in a tight loop. On a refused or reset connection, or a timeout, back off (1 s, 2 s, 4 s… up to 30 s) and log it.
- **Stop cleanly.** On exit (Ctrl-C included) send OSC `/hepta/stop` or `POST /api/stop`, then close sockets. The stream watchdog turns the coils off 2 s after the last frame anyway, but don't rely on it.

## Board limits that affect what you send

- **Frames:** 7 levels by position (0–5 clockwise from top-left, 6 centre). OSC floats are 0.0–1.0, integers 0–255. About **50 frames/s** is the useful maximum; more only costs CPU. Arm UDP/OSC first: `POST /api/stream` from the sending machine, or `stream allow any` on the board's console.
- **Watchdog:** if no frame arrives for 2000 ms, all levels go to zero. Senders of slow data must keep sending the current frame (e.g. 10–50/s) rather than only on change.
- **Coil limit 2:** at most two coils are on at the same instant. Levels in one frame adding up to more than 2.0 (200 %) are scaled down, and each coil then falls below the ~30–50 % the fluid needs. Keep the frame's sum at 200 % or less; one or two positions per frame looks best.
- **Thermal cap:** a coil held on for long (default `max_on_s` 600 s) is limited until it cools. Normal patterns never reach it.
- **Manual levels** (`POST /api/magnets`) expire after `hold_ms` (default 10 s) unless refreshed. Each request sets the positions it names and leaves the others as they are; send 0 to turn one off. `hold_ms` is capped at 600000 (10 min). A manual update stops any running pattern or stream; starting a pattern, or the next stream frame, takes over again.

## Finding and checking the board

- Address: `http://hepta.local/` where mDNS works, otherwise the IP shown on the board's OLED. Without a Wi-Fi network it runs its own hotspot `Tactam-Hepta` at `http://192.168.4.1/`.
- `GET /api` returns `product` ("Hepta"), `maker`, `version` and the endpoint list. Check `product` before sending anything, so an app never drives some other device on that address.
- **Health:** `GET /api/status` → `idf_free` (network memory; ~40 KB is normal, Wi-Fi fails below ~10 KB) and `http` (`conns`, `refused`, `write_timeouts`). If `refused` or `write_timeouts` rise while your app runs, or `idf_free` keeps falling, your app is leaking connections: stop it and fix that first.
- If the board stops answering on Wi-Fi, don't hammer it. Its USB console still works, and unplugging it and plugging it back in recovers it. The serial port is exclusive: only one program can use it at a time.

## Testing against the board

- Develop against the mock board: `cd tools\mockboard; uv run mockboard.py` serves the board's API at `http://127.0.0.1:8080/` (UDP/OSC on 9000), shows the levels live, and prints a WARNING whenever a client breaks one of the rules above.
- Before pointing a new app at the real board, run it against the mock for a few minutes: no warnings, and `GET /api/status` → `http.conns` stays at 0–2 and `refused`/`write_timeouts` stay at 0. The mock can't see everything (on localhost an unread reply is buffered by your own computer), so watch the real board's counters too.
- Don't leave apps running against the board unattended while someone else is testing it (the board's own selftest shares the same server).
