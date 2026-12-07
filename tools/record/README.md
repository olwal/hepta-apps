# record: README videos of the apps with the board

Records each app's page in a headless browser next to a camera pointed at the board,
then lines the two up and makes the media in `apps/*/docs/media/`.

```powershell
cd tools\record
uv run playwright install chromium   # once: the browser Playwright drives
uv run rec.py                        # record all takes (about 4 min of board time)
uv run rec.py hello                  # or some: q_dark q_light hello hello_csv
uv run media.py                      # sync, compose, GIF + still, copy into the apps
uv run media.py --no-copy            # look at out/ first
```

Needs ffmpeg on the PATH, a camera (DirectShow name `--camera`, default "HD USB Camera":
list them with `ffmpeg -list_devices true -f dshow -i dummy`), and the board (`--board`,
default `hepta.local`). Windows only as written (DirectShow, `taskkill`).

## Takes

| Take | What | Output |
|---|---|---|
| `q_dark` | quakes, dark, sidebar hidden, magnets under the timeline: the past day's M4.5+ in 30 s | `quakes-dark.{mp4,gif,jpg}` |
| `q_light` | the same in light mode | `quakes-light.{mp4,jpg}` |
| `hello` | clicks each magnet, then 14 s of random pulses | `hello.{mp4,gif,jpg}` |
| `hello_csv` | loads `sample.csv` and plays it in 20 s | `hello-csv.{mp4,gif,jpg}` |

The quakes takes set the page's Strength to 60–100 % (`STRENGTH` in rec.py), so a day of
M4.5–4.8 quakes shows clearly on camera.

## How it works

- **rec.py:**
  - Checks that the board is a Hepta, then starts both apps' servers on ports 8790 and 8791.
  - For each take, starts the camera (ffmpeg copies the camera's MJPEG with wall-clock
    timestamps) and a Playwright browser that records the page.
  - The browser clicks Connect, flashes the page magenta for 0.3 s (the sync mark), fires
    one calibration pulse on magnet 6, runs the demo, then presses Stop. The flash and the
    calibration pulse come before the part that's kept.
  - Every action's wall-clock time goes to `takes/<take>/log.json`.
  - The board gets `POST /api/stop` after every take, even if the take fails. At the end
    rec.py prints the board's request counters: `refused` and `write_timeouts` should be 0.
- **media.py:**
  - **Camera timing:** the camera's timestamps place it on the same clock as the log.
  - **Page timing:** the page video's start is found from the first magenta frame,
    against the logged time of the flash. This is accurate to a frame. Playwright's own
    start varies by about 0.3 s from run to run, so it can't be assumed.
  - **Fluid delay:** it also reports how long the fluid took to move after the calibration
    click (0.3–0.5 s). The videos keep that real delay.
  - **Light:** the camera adjusts its exposure automatically. In dim or warm room light the
    bottle comes out dark and yellow, so record in daylight or with a lamp on the board.
  - **Camera crop:** `CAM` straightens the board, which leans about 2.65° in the current
    set-up, and crops it to the disc. After moving the camera, check `out/*.jpg` and adjust
    `CAM` and `CAM_CENTRE`.

`takes/` (raw video, about 450 MB a minute) and `out/` are git-ignored.
