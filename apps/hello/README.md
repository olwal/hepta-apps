# hello: the smallest hepta demo

One page that shows how to drive the magnets. Start here when writing your own client.

[![Random pulses on the page and on the board](docs/media/hello.gif)](docs/media/hello.mp4)

Clicking each magnet, then random pulses ([full video](docs/media/hello.mp4)).

[![sample.csv played on the board](docs/media/hello-csv.gif)](docs/media/hello-csv.mp4)

`sample.csv` loaded and played in 20 s ([full video](docs/media/hello-csv.mp4)).

```powershell
cd apps\hello
uv run hello-web          # serves the page at http://127.0.0.1:8766/ and opens it
uv run pytest             # the page's logic, run in V8
```

The page is `src/hello/static/index.html` plus one plain script, `hello.js` (no build
step, no modules). Opened straight from disk it usually works too. If the browser blocks
requests to the board from a file page, use `hello-web`.

## What it does

- **Board:** type the board's name or IP (`hepta.local`, or the IP on its display), then
  press Connect. Nothing is sent before that. Stop turns everything off. Disconnect and
  closing the tab do too.
- **Magnets:** the hexagon, numbered by position (0–5 clockwise from the top-left, 6 the
  centre). Click one to pulse it at 70 %.
- **Random pulses:** one random magnet at a time, 1 to 2.5 s apart, at 30–100 %.
- **CSV file:** one spike per row.
  - Pick the **time** column (dates or numbers; or none, which means row order), the
    **value** column, and optionally a **magnet** column (0–6; without one, the spikes
    take magnets 0 to 6 in turn). The page guesses all three from the header names and
    the content.
  - Values map linearly from a range (the file's min and max to start with) to a
    strength range (30–100 % to start with), clamped at both ends.
  - The whole file plays in a set time (5 s to 1 h), optionally looping. Click the
    timeline to jump. `sample.csv` is an example.

## Safety limits (`LIMITS` in hello.js)

Everything sent to the board goes through two classes. Keep them when you build on this
page.

- **Pulser:** at most one pulse per second. A pulse asked for sooner waits, and a newer
  one replaces it. Only one magnet is on at a time, far under the board's two-coil
  limit. Levels are clamped to whole 0–100 %, and positions outside 0–6 are dropped.
- **Board:**
  - **Before sending:** checks that `GET /api` says product "Hepta", and logs in if the
    board has an API password.
  - **What it sends:** `POST /api/magnets` with `hold_ms` 800, so the board turns each
    pulse off by itself, even if the page dies. `hold_ms` is capped at 2 s.
  - **How it sends:** one request at a time, at most one per second, every reply read in
    full, and a 5 s timeout. After a failure it waits 1, 2, 4 … 30 s, and it gives up
    after 5 failures in a row.
- **CSV:** at most 5 MB and 100,000 rows. Rows without a usable time, value or magnet
  are skipped and counted.

HTTP at one update a second is what the board handles best. For smooth or fast motion,
use a UDP/OSC stream instead: see [`docs/protocol.md`](../../docs/protocol.md) and
[`CLAUDE.md`](../../CLAUDE.md). To try changes without a board, run the mock in
[`tools/mockboard`](../../tools/mockboard) and connect to `127.0.0.1:8080`.
