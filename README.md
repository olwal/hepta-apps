# hepta-apps

Apps that drive **Hepta**: seven electromagnets (a hexagon and its
centre) behind ferrofluid containers. Each app turns data into levels for the seven
magnets and sends them to the board over Wi-Fi.

- **[docs/protocol.md](docs/protocol.md):** the board's HTTP API and the more advanced UDP, OSC and USB
  streams, with the limits it enforces.
- **[tools/mockboard](tools/mockboard):** a strict stand-in for the board, to develop
  without one.
- **Firmware:** these apps are written for board firmware **0.2** (`GET /api` reports the
  version). 

**[quakes](apps/quakes):** live earthquakes, one magnet per each of the 7 tectonic plates. Here, the past
day replayed in 30 s ([video](apps/quakes/docs/media/quakes-dark.mp4)).

[![quakes: the page and the board](apps/quakes/docs/media/quakes-dark.gif)](apps/quakes/docs/media/quakes-dark.mp4)

**[hello](apps/hello):** the smallest demo to start from. Click a magnet, play random
pulses ([video](apps/hello/docs/media/hello.mp4)), or play a CSV file
([video](apps/hello/docs/media/hello-csv.mp4)).

| Random pulses | A CSV file |
|---|---|
| [![hello: random pulses](apps/hello/docs/media/hello.gif)](apps/hello/docs/media/hello.mp4) | [![hello: sample.csv](apps/hello/docs/media/hello-csv.gif)](apps/hello/docs/media/hello-csv.mp4) |

```
hepta-apps/
├── packages/
│   └── hepta-common/    shared: positions, Frame (7 levels in %), Player (pulses -> continuous
│                        frames), console rendering; OSC sender to come
├── apps/
│   ├── hello/           the smallest demo: one page, click magnets, random pulses or a CSV (start here)
│   └── quakes/          live USGS earthquakes, one tectonic plate group per magnet (browser, window, console)
├── docs/
│   └── protocol.md      the board's API, streams and limits
└── tools/
    ├── mockboard/       a strict mock of the board: develop without one, catch rude clients
    └── record/          README videos: each page recorded next to a camera on the board
```

Each app is its own [uv](https://docs.astral.sh/uv/) project with its own `.venv` and
`uv.lock`, so apps can't break each other's dependencies. Shared code lives in
`packages/` and is pulled in as an editable path dependency, so edits show up in every
app without reinstalling.

```powershell
cd apps\quakes
uv run quakes            # first run creates .venv
uv run pytest
```

## Conventions

- **Positions and mappings.** 0–5 clockwise from the top-left of the flat-top hexagon,
  6 = centre. The board's layout setting maps them to wired magnets.

  ```
        0     1
     5     6     2
        4     3
  ```
- **Levels in whole percent (0–100) inside apps.** The fluid barely moves below ~30 %, and
  becomes expressive at ~50 %. Senders convert to the wire format (OSC floats 0.0–1.0).
- **Events in, frames out.** Apps turn their data into `Pulse`s (position, peak level,
  duration) and hand them to `hepta_common.Player`, which produces a frame for any moment.
  A screen preview and the board sender read the same frames, so the preview shows what
  the magnets will do.
- **Two coils at a time.** The board time-shares the coils (its `limit` is 2), and levels in
  one frame that add up to more than 200 % get scaled down. Activate one or two positions per
  frame.
- **Be gentle with the board.** Updates about once a second or slower can use HTTP; faster
  or smooth motion goes over UDP/OSC/USB streams. HTTP clients reuse one connection, read
  every reply and set timeouts. The rules and why are in `CLAUDE.md` and
  [docs/protocol.md](docs/protocol.md#being-gentle). Run a new app against
  [the mock](tools/mockboard) until it prints no warnings.

## Adding an app

```powershell
mkdir apps\<name>\src\<name>
# pyproject.toml: copy apps\quakes\pyproject.toml, rename, keep the hepta-common source
```

## Credits
Design and engineering by [Alex Olwal](https://hybridsurface.com) and [Tactam](https://tactam.com).
Mechanical design and fabrication by Tony Cacace. 

## Licence

[MIT](LICENSE). Bundled data keeps its own licence: the PB2002 plate boundaries in
`apps/quakes` are ODC-By 1.0 (credits in [its README](apps/quakes/README.md)).
