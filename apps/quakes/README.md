# quakes

Live earthquakes from the USGS, one magnet per major tectonic plate, magnitude as strength.
Three front ends: a browser page that also drives the board, a pygame window, and the console.

[![The past day's quakes replayed in 30 s, with the board alongside](docs/media/quakes-dark.gif)](docs/media/quakes-dark.mp4)

The browser page with the board, recorded together: the past day's M4.5+ quakes replayed
in 30 s, sidebar hidden ([full video](docs/media/quakes-dark.mp4); [in light mode](docs/media/quakes-light.mp4)).
The recordings use Strength 60–100 % so that the M4.5–4.8 quakes of that day show clearly on camera.

```powershell
uv run quakes-web                               # browser: http://127.0.0.1:8765/, drives the board over HTTP
uv run quakes-web --board 192.168.1.42          # connect to a given board
uv run quakes-screen                            # window: replay the past day in 60 s, then live
uv run quakes-screen --min-mag 4.5 --replay week --replay-seconds 180
uv run quakes                                   # console, same options
uv run quakes --replay none --poll 60           # live only
uv run pytest                                   # Python, plus the page's JS logic in V8 (mini-racer)
```

In the window, keys 0-6 fire a test pulse at that position and Esc quits. The blobs
show the frames the board would get (`hepta_common.Player`), smoothed a little to look
like fluid. The map is Pacific-centred, to match the hexagon, and coloured by plate
group.

| File | Does |
|---|---|
| `usgs.py` | fetch and parse the feed |
| `plates.py` | point to plate (PB2002 polygons) |
| `mapping.py` | plate to position, magnitude to level and duration |
| `source.py` | timing: compressed replay, then live polling (shared by both front ends) |
| `cli.py`, `screen.py` | console and pygame front ends |
| `web.py`, `static/` | browser front end (see below) |

## Browser version and the board

`quakes-web` serves the page on localhost; the page fetches USGS itself and sends
pulses to the board as `POST /api/magnets` with all 7 positions and `hold_ms` = the
pulse's length, so the board switches the coil off on its own. Quakes are slow data, so
HTTP fits (see `../../CLAUDE.md`), within these limits (`static/board.js`):

- the page never contacts the board until *Connect* is pressed (not on load or reload);
- Connect first checks that `GET /api` reports product `Hepta`;
- at most one request at a time and one per second; during fast playback the newest
  quake replaces a waiting one, so the board shows the latest quake rather than a backlog;
- every reply is read in full, requests time out after 5 s, and after a failure the
  next try waits 1, 2, 4 … 30 s (five failures in a row: it gives up until Connect);
- Disconnect, Stop and closing the tab send `POST /api/stop`.

Before pointing it at the real board, run it against the mock board for a few minutes
(`cd ..\..\tools\mockboard; uv run mockboard.py`, then connect to `127.0.0.1:8080`):
it should print no warnings, and its `GET /api/status` should show `http.conns` at 0–2
and `refused`/`write_timeouts` at 0.

- **Board address**: type `hepta.local` (the default) or an IP in the box above the hexagon (or pass `--board`,
  or `?board=` in the URL); the page remembers it. After connecting, requests go to
  the IP the board reports in `/api/status`, so slow `.local` lookups (common on
  Windows) can't delay a pulse. If that IP stops answering, it falls back to the name.
- **Password**: if the board has an API password, a password box appears; the login
  token is kept for the browser session.
- **Preflight**: pulses are sent as `text/plain` (the board parses JSON regardless), so
  without a password each pulse is a single request. With a password, the browser adds
  a CORS preflight (OPTIONS) request too.
- **Why localhost**: browsers block modules and `fetch` on `file://` pages, and block
  `http://` LAN requests from `https://` sites. A page on `http://127.0.0.1` can reach
  the board.
- **Without a board** the page is a preview. *Disconnect* stops sending; the pink *Stop*
  switches all coils off at once (`POST /api/stop`); the next quake drives them again.
- **View**: the sidebar icon (top left) hides the magnet column so the map and timeline
  get the full window width; the half-circle icon (top right) switches dark mode, which
  has its own colours (`static/theme.js`) and starts from the system setting. The plate
  colours can be switched in the footer between four palettes (Pastel, and Sorbet,
  Earth and Vivid, spaced evenly in OKLCH), each with a light and a dark set. The
  timeline's height is set by dragging the grip under it. With the sidebar hidden the
  header spans the window, and on a window 1400 px or wider the map and the timeline sit
  side by side; drag the line between them to give the map more or less room
  (double-click resets it). Stacked, the grip under the map sets its width (dragged
  back to full width, or double-clicked, it follows the window again). The ⇄ button
  next to the heading swaps the map and the timeline, in both layouts. **Text size**
  (sidebar, under Display) scales all text, the timeline's and the map's included, up to
  200 % for reading from a distance. **Magnets → Strength** sets how hard the magnets
  pull, from the weakest quake shown (min) to M7 and above (max), 10–100 %; 30–100 % by
  default, the same as the console and pygame versions. It applies to quakes already loaded too. All of these are remembered; `?palette=vivid` and
  `?text=1.5` set them from the URL.
- **Look**: styled after hybridsurface.com (`static/style.css`): white, `#111`/`#555`,
  Inter, uppercase tracked labels, square buttons; magnets drawn as plain bezels around
  a mirror tinted like the group's idle lane on the timeline. Inter loads from Google Fonts
  like on the site, falling back to system fonts offline.

**Playback and timeline.** The page keeps one playhead. On start it sits at the
beginning of the chosen past window and runs at the chosen speed (a day in 60 s is
1,440× real time) until it reaches now, then follows the clock live. The hour feed is
polled the whole time, so quakes reported during playback are played when the playhead
gets there. Behind real time each quake stays on until the next one (at least 0.5 s, at
most 8 s, under the board's 10 s thermal cap); live quakes pulse for 0.8 to 3 s by
magnitude, and a quake reported late plays as soon as it arrives.

The buttons under the timeline go back to the start, pause and play, and skip to live
(the (i) button shows a short how-to);
a click on the timeline moves the playhead there, and playback continues from that
point. The map shows the quakes up to the playhead, so rewinding clears it.

Keyboard (`static/keys.js`):

| Key | Action |
|---|---|
| Space | play / pause |
| End | skip to live |
| Home | back to the start |
| ← / → | step 10 s of playback back / forward: 4 h at 1,440×, 10 s at live (clamped to the start and to live; → at live does nothing) |
| 0–6 | test that magnet |

They work anywhere on the page: buttons don't take focus when clicked and a select
lets go once changed. They are ignored only while typing in a field (Escape leaves
it), Space keeps its usual meaning on a button reached with Tab, and Ctrl/Alt/Meta
combinations are left to the browser. Stepping back
from live leaves live mode.

**Magnets under the timeline.** With the sidebar hidden, the hexagon button by the
transport buttons shows the magnet map under the timeline: the same
drawing and levels as the sidebar's (the frame at the playhead), centred and sized
with the grip under it (double-click for the default), with the fluid in its
group's lit colour (as its lane and plate when on), and without the connection controls
or text. Click a magnet or its label to test it, as in the sidebar. Lanes and plates
ramp between dim and lit over a fraction of a second rather than blinking. Off by default and remembered; with the sidebar shown it stays hidden.
It only draws local frames and sends nothing to the board.

The timeline has one lane per magnet, its name written large and faint inside the lane
(the lane lights up with its level while its magnet is on). Every quake is a spike in
its lane, height = magnitude, labelled with magnitude and country code ("5.1 JP"; bigger
quakes get the label when they crowd; quakes out at sea have no code). Spikes ahead of
the playhead are pale. It scrolls with the playhead; scroll to zoom, drag to pan,
*Follow* to scroll with it again. The polling interval in the heading is editable (Enter
or leaving the field applies it).

The country codes come from `static/countries.json` (place name to ISO code), generated
with `uv run --no-project --with pycountry python scripts/make_countries.py`.

The JavaScript (`static/model.js`) mirrors `plates.py`, `source.py` and
`hepta_common.player`; the plate groups and scales come from Python via `/groups.json`.
Tested against the board's firmware running in simulation (text/plain bodies, CORS,
`hold_ms` expiry, password login) and against the mock board in
[`tools/mockboard`](../../tools/mockboard).

```
2026-12-05 20:28:38Z (48 min ago)  M4.6 mb     74 km deep  103 km NNE of Tatsugō, Japan  [29.31, 129.99]
        63    .    .    .    .    .    .    pos 0 EU Eurasian  <- ON Okinawa plate
```

The second line is the frame: 7 levels in %, positions 0..6.

## Mapping

**Position**: the 7 major plates, arranged as a Pacific-centred world map:

```
         Eurasian (0)      North American (1)
  African (5)      PACIFIC (6)      South American (2)
         Indo-Austr. (4)   Antarctic (3)
```

The plate under each epicentre comes from Peter Bird's PB2002 model (52 plates). Each of
the 45 minor plates joins the major plate next to it on that map (`mapping.py`): Japan's
Okhotsk, Okinawa and Philippine Sea plates light Eurasian; Tonga, Kermadec and Timor light
Indo-Australian; Nazca, Scotia and Sandwich light South American; Caribbean, Cocos and Juan
de Fuca light North American. The mapping follows real plate boundaries, so Hawaii and
coastal Southern California (west of the San Andreas fault) light the Pacific centre.

**Level**: `30 + 70 * (M - floor) / (7.0 - floor)`, clamped to 30–100. The floor is the
feed's own minimum (M2.5 for the default feed), so the weakest quake shown still moves
the fluid and M7+ is full force. Magnitude is already logarithmic, so a linear map of it
spaces energy by orders of magnitude.

**Duration**: 0.8 s at the floor up to 3 s at M7+. Each pulse rises in 80 ms, holds,
then fades over 0.35 s. Pulses play one at a time, and when several are waiting (a
compressed replay, an aftershock burst) each one is shortened so playback keeps up.

**Which feed**: the M2.5 feed leans heavily towards North America, because US networks
catalogue small quakes there (Alaska, Puerto Rico, Oklahoma) that would go unlisted
elsewhere. `--min-mag 4.5` is evenly covered worldwide.

## Data

- Quakes: [USGS real-time GeoJSON feeds](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php),
  public domain, regenerated about once a minute. Live mode polls `<mag>_hour.geojson`;
  events are de-duplicated by every id USGS lists for them.
- Plates: `src/quakes/data/pb2002_plates.json` from
  [fraxen/tectonicplates](https://github.com/fraxen/tectonicplates), ODC-By 1.0.
  Credit: Hugo Ahlenius, Nordpil and Peter Bird (Bird, *G³* 4(3), 1027, 2003).
