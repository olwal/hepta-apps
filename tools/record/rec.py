"""Record takes: the page (Playwright video) next to the board (camera, via ffmpeg).

    uv run rec.py                    all takes: q_light q_dark hello hello_csv
    uv run rec.py hello --board 192.168.1.42 --camera "HD USB Camera"

Each take writes takes/<name>/{page.webm, cam.mkv, log.json}. The camera frames carry
wall-clock timestamps and log.json the wall-clock time of every action, so media.py can
line the two up. Starts both apps' servers on spare ports (8790, 8791) and stops them.

The board: checked to be a Hepta first, then only driven by the page between Connect and
Stop (the pages keep to one request at a time, at most one a second), and it gets a
POST /api/stop after every take whatever happens. Its health is printed at the end: if
"refused" or "write_timeouts" are above 0, something is wrong (see ../../CLAUDE.md).
"""

import argparse
import json
import math
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
REPO = HERE.parents[1]
APPS = {"quakes": ("quakes-web", 8790), "hello": ("hello-web", 8791)}
SAMPLE = REPO / "apps/hello/src/hello/static/sample.csv"
STRENGTH = "60,100"  # quakes' Strength setting for the recordings: M4.5 days show on camera

args = None  # set in main()


# ---- board, camera, servers ------------------------------------------------------------


def board(method, path):
    req = urllib.request.Request(f"http://{args.board}{path}", data=b"{}" if method == "POST" else None, method=method)
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read() or b"{}")


def board_stop():
    try:
        board("POST", "/api/stop")
    except Exception as e:
        print("  stop failed:", e)


def start_camera(path):
    p = subprocess.Popen(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "dshow", "-rtbufsize", "1G",
         "-vcodec", "mjpeg", "-video_size", "1920x1080", "-framerate", "30",
         "-use_wallclock_as_timestamps", "1", "-i", f"video={args.camera}",
         "-c", "copy", "-copyts", "-y", str(path)],
        stdin=subprocess.PIPE,
    )
    for _ in range(200):  # wait for the first frames
        if path.exists() and path.stat().st_size > 200_000:
            return p
        if p.poll() is not None:
            raise SystemExit(f"camera {args.camera!r} didn't start (list cameras: ffmpeg -list_devices true -f dshow -i dummy)")
        time.sleep(0.05)
    return p


def stop_camera(p):
    try:
        p.communicate(b"q", timeout=10)
    except subprocess.TimeoutExpired:
        p.kill()


def start_servers():
    procs = []
    for app, (cmd, port) in APPS.items():
        d = REPO / "apps" / app
        sync = ["--no-sync"] if (d / ".venv").exists() else []  # a running app can lock its venv
        procs.append(subprocess.Popen(["uv", "run", *sync, cmd, "--no-browser", "--port", str(port)], cwd=d,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    for _, port in APPS.values():
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=1).read()
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise SystemExit(f"server on port {port} didn't come up")
    return procs


def stop_servers(procs):
    for p in procs:  # uv run starts the server as a child: take the whole tree down
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)


# ---- takes -----------------------------------------------------------------------------


class Log:
    def __init__(self):
        self.events = []

    def mark(self, name, **kw):
        self.events.append({"name": name, "t": time.time(), **kw})
        print(f"  {name}")


def flash(page, log):
    """Sync mark: the whole page turns magenta for 0.3 s (before the part that's kept)."""
    log.mark("flash")
    page.evaluate("""() => {
      const d = document.createElement("div");
      d.style.cssText = "position:fixed;inset:0;background:#f0f;z-index:2147483647";
      document.body.append(d);
      setTimeout(() => d.remove(), 300);
    }""")
    page.wait_for_timeout(600)


def quakes_take(page, log, replay_s, canvas, wide=False):
    page.wait_for_timeout(4000)  # data loads; the replay starts in preview
    page.click("#connect")
    page.wait_for_selector("#board-dot.ok", timeout=20000)
    log.mark("connected")
    if wide:  # Connect lives in the sidebar: hide it afterwards for the full-width layout
        page.click("#toggle-magnets")
    page.wait_for_timeout(1000)
    flash(page, log)
    box = page.locator(canvas).bounding_box()
    page.keyboard.press("6")  # calibration: test pulse on the centre magnet
    log.mark("cal", pos=6, box=box)
    page.wait_for_timeout(3000)
    page.dispatch_event("#restart", "click")  # without scrolling the page to the button
    log.mark("start")
    page.wait_for_timeout(replay_s * 1000 + 4000)
    log.mark("end")
    page.dispatch_event("#stop", "click")  # works with the sidebar hidden


def hello_xy(pos):  # magnetXY() in hello.js, in a 1x1 square
    if pos == 6:
        return 0.5, 0.5
    a = math.radians(240 + 60 * pos)
    return 0.5 + 0.33 * math.cos(a), 0.5 + 0.33 * math.sin(a)


def hello_connect(page, log):
    page.wait_for_timeout(1500)
    page.click("#connect")
    page.wait_for_selector("#state.ok", timeout=20000)
    log.mark("connected")
    page.wait_for_timeout(1000)
    flash(page, log)


def hello_click(page, pos):
    box = page.locator("#magnets").bounding_box()
    x, y = hello_xy(pos)
    page.mouse.click(box["x"] + x * box["width"], box["y"] + y * box["height"])


def hello_take(page, log):
    """Clicking each magnet, then random pulses."""
    hello_connect(page, log)
    log.mark("start")
    for i, pos in enumerate([6, 0, 1, 2, 3, 4, 5]):  # the first click is the calibration
        hello_click(page, pos)
        log.mark("cal" if i == 0 else "click", pos=pos)
        page.wait_for_timeout(1400)
    page.wait_for_timeout(800)
    page.check("input[value=random]")
    page.click("#play")
    log.mark("random")
    page.wait_for_timeout(14000)
    log.mark("end")
    page.click("#stop")


def hello_csv_take(page, log):
    """Loading sample.csv and playing it."""
    hello_connect(page, log)
    hello_click(page, 6)  # calibration, before the part that's kept
    log.mark("cal", pos=6)
    page.wait_for_timeout(2500)
    log.mark("start")
    page.wait_for_timeout(500)
    page.check("input[value=csv]")
    page.set_input_files("#file", str(SAMPLE))
    page.fill("#play-s", "20")
    page.dispatch_event("#play-s", "change")
    page.wait_for_timeout(1200)
    page.click("#play")
    log.mark("csv")
    page.wait_for_timeout(21000)
    log.mark("end")
    page.click("#stop")


def quakes_store(sidebar, theme):
    return {"hepta.ui.magnets": "1" if sidebar else "0", "hepta.ui.mini": "1", "hepta.ui.theme": theme,
            "hepta.ui.palette": "pastel", "hepta.board.host": args.board, "hepta.ui.levels": STRENGTH}


def takes():
    q = f"http://127.0.0.1:{APPS['quakes'][1]}/"
    return {
        "q_light": dict(url=q + "?mag=4.5&replay=day&replay_s=30", viewport=(1440, 1080),
                        store=quakes_store(True, "light"), run=lambda p, log: quakes_take(p, log, 30, "#hex-mini", wide=True)),
        "q_dark": dict(url=q + "?mag=4.5&replay=day&replay_s=30", viewport=(1440, 1080),
                       store=quakes_store(True, "dark"), run=lambda p, log: quakes_take(p, log, 30, "#hex-mini", wide=True)),
        "hello": dict(url=f"http://127.0.0.1:{APPS['hello'][1]}/", viewport=(1200, 720),
                      store={"hello.host": args.board}, run=hello_take),
        "hello_csv": dict(url=f"http://127.0.0.1:{APPS['hello'][1]}/", viewport=(1200, 720),
                          store={"hello.host": args.board}, run=hello_csv_take),
    }


def record(name, spec):
    out = HERE / "takes" / name
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    log = Log()
    print(name)
    cam = start_camera(out / "cam.mkv")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            w, h = spec["viewport"]
            ctx = browser.new_context(viewport={"width": w, "height": h}, record_video_dir=str(out),
                                      record_video_size={"width": w, "height": h}, record_video_fps=30)
            store = "".join(f"localStorage.setItem({k!r}, {v!r});" for k, v in spec["store"].items())
            ctx.add_init_script(store)
            page = ctx.new_page()
            log.mark("page")  # the page video starts about here (media.py measures the rest)
            page.goto(spec["url"])
            try:
                spec["run"](page, log)
            finally:
                page.wait_for_timeout(1500)
                video = page.video.path()
                ctx.close()
                browser.close()
            Path(video).replace(out / "page.webm")
    finally:
        board_stop()
        stop_camera(cam)
    (out / "log.json").write_text(json.dumps({"take": name, "events": log.events}, indent=1))


def main():
    global args
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("takes", nargs="*", default=["q_light", "q_dark", "hello", "hello_csv"])
    ap.add_argument("--board", default="hepta.local")
    ap.add_argument("--camera", default="HD USB Camera", help="DirectShow name of the camera")
    args = ap.parse_args()
    all_takes = takes()
    unknown = set(args.takes) - set(all_takes)
    if unknown:
        raise SystemExit(f"unknown takes: {', '.join(sorted(unknown))} (have: {', '.join(all_takes)})")
    if board("GET", "/api").get("product") != "Hepta":
        raise SystemExit(f"{args.board} is not a Hepta board")
    servers = start_servers()
    try:
        for name in args.takes:
            record(name, all_takes[name])
            time.sleep(3)
    finally:
        stop_servers(servers)
        try:
            http = board("GET", "/api/status").get("http", {})
            print(f"board: {http.get('requests')} requests, refused {http.get('refused')}, write_timeouts {http.get('write_timeouts')}")
        except Exception as e:
            print("board status failed:", e, file=sys.stderr)


if __name__ == "__main__":
    main()
